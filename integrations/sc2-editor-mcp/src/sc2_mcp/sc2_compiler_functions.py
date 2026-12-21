"""Function record reuse for the pinned core in the isolated compiler process."""
import base64
import json
import zlib
from array import array
import hashlib
import pickle
import struct
from unittest.mock import patch


# Same framing marker as the host. This module also runs standalone in
# the isolated core process, with no package imports.
_FRAME = b'\x00SC2\xab\xda\x07\x00'


class _Templates(dict):
    """Inline expansion reads earlier bodies even when the caller text is identical."""
    reads = None

    def get(self, key, default=None):
        value = super().get(key, default)
        if self.reads is not None:
            self.reads[key] = value
        return value


_COLUMNS = ('kind', 'op', 'flag', '_linked', 'prev', 'next', 'refs', 'target', 'pc', 'arg', 'source')


class Block:
    """Freeze pre-optimization columns. Every function owns its labels and jumps."""
    def __init__(self, emitter, first, key):
        s = emitter.s
        self.first = first
        self.last = s.prev[0]
        self.columns = {name: getattr(s, name)[first:] for name in _COLUMNS}
        self.metadata = {name: {i: mapping[i] for i in range(first, len(s.kind)) if i in mapping}
                         for name in ('keywords', 'keyword_sources', 'global_names')
                         for mapping in (getattr(s, name),)}
        self.domains = emitter.domains.copy()
        self.reads = emitter.templates.reads
        self.template = dict.get(emitter.templates, key)
        self.return_label = emitter.return_label
        self.context = s.context

    def emit(self, emitter, sym, key, origin):
        s = emitter.s
        first = len(s.kind)
        shift = first - self.first
        if s.max_records is not None and first + len(self.columns['kind']) - 1 > s.max_records:
            return False
        if any(dict.get(emitter.templates, k) != v for k, v in self.reads.items()):
            return False
        tail = s.prev[0]
        for name, values in self.columns.items():
            if shift and name in ('prev', 'next', 'target'):
                values = (i + shift if i >= self.first else 0 for i in values)
            getattr(s, name).extend(values)
        s.prev[first], s.next[tail], s.prev[0] = tail, first, self.last + shift
        for name, entries in self.metadata.items():
            getattr(s, name).update((i + shift, v) for i, v in entries.items())
        emitter.domains.update(self.domains)
        if self.template is not None:
            emitter.templates[key] = self.template
        emitter.return_label = self.return_label + shift if self.return_label else 0
        emitter.origin, emitter.return_type, s.context = origin, sym.gtype.inner, self.context
        return True


class FunctionTrees:
    """Compact postorder grammar trees, with terminals and production numbers.

    Positive actions are terminal shifts. For a negative action the pinned yyr2
    table gives the number of child nodes. No symbol or type escapes its unit.
    """
    node = struct.Struct('<Hhh')

    def __init__(self, trees):
        self.previous = trees
        self.current = {}
        self.hits = self.reductions = 0

    @staticmethod
    def verify(actions):
        # Re-derive every distinct persisted transition from the pinned grammar.
        from galaxy_script_compiler.compiler import load_tables
        b = load_tables()['bison']
        for state, token, action in actions:
            if state >= len(b['yypact']):
                raise ValueError('invalid parser state')
            base = b['yypact'][state]
            expected = -b['yydefact'][state]
            if base == b['YYPACT_NINF']:
                if token != -1:
                    raise ValueError('unexpected lookahead')
            else:
                if token < 0:
                    raise ValueError('missing lookahead')
                terminal = b['yytranslate'][token] if token <= 0x160 else 2
                slot = base + terminal
                if 0 <= slot <= b['YYLAST'] and b['yycheck'][slot] == terminal:
                    expected = b['yytable'][slot]
                    if expected == b['YYTABLE_NINF']:
                        expected = 0
            if not action or action != expected:
                raise ValueError('invalid grammar transition')

    def begin(self, unit):
        sym = unit.current_func_sym
        self.key = (sym.defined_file, sym.name, sym.gtype.mangled)
        self.buffer = buf = unit.lexer.current
        self.start = buf.pos
        old = self.previous.get(self.key)
        if old:
            length, digest, data = old
            end = self.start + length
            if end <= buf.physical_end and hashlib.sha256(buf.text[self.start:end].encode()).digest() == digest:
                return None, self.node.iter_unpack(data)
        return [], None

    def finish(self, unit, nodes, replay):
        buf = self.buffer
        if buf is not unit.lexer.current or buf.pos > buf.physical_end:
            return
        if replay is not None and next(replay, None) is None:
            old = self.previous[self.key]
            self.current[self.key] = old
            self.hits += 1
            self.reductions += len(old[2]) // self.node.size
        elif nodes and buf.pos >= self.start:
            text = buf.text[self.start:buf.pos]
            data = b''.join(self.node.pack(*node) for node in nodes)
            self.current[self.key] = len(text), hashlib.sha256(text.encode()).digest(), data
        self.buffer = None


class SemanticProofs:
    """Reuse positive, shape-dependent typing decisions. Rebind operands on replay.

    The parser still resolves names, scopes, declared types, call targets, constants
    and control flow. Never import type objects from a previous compiler instance.
    """
    checks = ('check_assign_convert', 'check_bool_cond', 'check_arith_op', 'check_shift_op',
              'check_bitwise_op', 'check_rel_op', 'check_eq_op', 'check_logical_op')

    def __init__(self, previous, trees):
        self.syntax = FunctionTrees(trees)
        self.previous = previous
        self.current = {}
        self.reused = set()
        self.callers = set()
        self.call_hits = self.structured_calls = 0
        self.hits = self.misses = self.local_hits = self.composite_hits = 0
        self.local = {}
        self.owner = None

    @staticmethod
    def _shape(t, depth=0):
        """Represent only fully known types used by pure conversion predicates."""
        if t.kind == 'prim':
            return t.kind, t.mangled, t.size
        if depth >= 12 or t.inner is None or t.kind not in (
                'const', 'array', 'arrayref', 'func', 'native', 'funcref'):
            return None
        if t.kind == 'array' and t.array_len is None:
            return None
        inner = SemanticProofs._shape(t.inner, depth + 1)
        if inner is None:
            return None
        params = None
        if t.kind in ('func', 'native', 'funcref'):
            if t.params is None:
                return None
            params = tuple(SemanticProofs._shape(p, depth + 1) for p in t.params)
            if None in params:
                return None
        return t.kind, t.mangled, t.size, t.array_len, inner, params

    def attach(self, unit):
        unit._function_syntax = self.syntax
        unit._call_proof = self._call_proof
        ts = unit.ts
        for name in self.checks:
            original = getattr(ts, name)
            setattr(ts, name, self._check(unit, original, name))

    def _call_proof(self, sym, fn, args):
        """Reuse a verified argument vector within its caller. The parser has
        rebound the callee and checked arity. Layout and flow always run.
        Only publish candidates if the entire translation unit succeeds.
        """
        if sym is None or sym.gtype is None:
            return False
        owner = self._bind(sym)
        types = []
        structured = False
        for arg, param in zip(args, fn.params):
            src = arg.gtype
            if src.kind == param.kind == 'prim':
                types.append((src.mangled, src.size, param.mangled, param.size))
                continue
            # Recheck the complete conversion shape for constants, arrays
            # and references. Unknown dimensions and structures never match.
            actual, formal = self._shape(src), self._shape(param)
            if actual is None or formal is None:
                return False
            types.append((actual, formal))
            structured = True
        key = ('call', fn.kind, fn.mangled, *types)
        self.decisions[key] = 'ok'
        if self.prior.get(key) == 'ok':
            self.structured_calls += structured
            self.call_hits += 1
            self.callers.add(owner)
            return True
        return False

    def _bind(self, sym):
        owner = (sym.defined_file, sym.name, sym.gtype.mangled)
        if owner != self.owner:
            self.owner = owner
            self.prior = self.previous.get(owner, {})
            self.decisions = self.current.setdefault(owner, {})
        return self.owner

    def _check(self, unit, original, name):
        def check(*args, **kwargs):
            sym = unit.current_func_sym
            if sym is None or sym.gtype is None:
                return original(*args, **kwargs)
            operands = args[1:] if name == 'check_arith_op' else args
            owner = self._bind(sym)
            operation = args[0] if name == 'check_arith_op' else kwargs.get('do_while', False)
            composite = False
            shapes = []
            for t in operands:
                if t.kind == 'prim':
                    shapes.append((t.kind, t.mangled, t.size))
                else:
                    shape = self._shape(t)
                    if shape is None:
                        return original(*args, **kwargs)
                    composite |= t.strip_const().kind != 'prim'
                    shapes.append(shape)
            key = (name, operation, *shapes)
            now = self.decisions
            outcome = self.prior.get(key)
            if outcome is not None:
                self.hits += 1
                self.reused.add(owner)
            else:
                # Only within this compiler unit, share the result of a pure
                # type predicate across call sites. No lookup or layout reuse.
                outcome = self.local.get(key)
                if outcome is not None:
                    self.local_hits += 1
            if outcome is not None:
                self.composite_hits += composite
                now[key] = outcome
                if outcome == 'ok':
                    return True, None
                if outcome == 'left':
                    return operands[0], None
                if outcome == 'right':
                    return operands[1].strip_const(), None
                return unit.ts.prim('?'), None
            self.misses += 1
            result, error = original(*args, **kwargs)
            if error is None:
                if result is True:
                    now[key] = 'ok'
                elif result is operands[0]:
                    now[key] = 'left'
                elif len(operands) == 2 and result is operands[1].strip_const():
                    now[key] = 'right'
                elif result is unit.ts.prim('?'):
                    now[key] = 'bool'
                if key in now:
                    self.local[key] = now[key]
            return result, error
        return check


class _FrameMap(dict):
    """An authenticated directory is cheap to open. Inflate groups on demand."""
    def __init__(self, kind):
        super().__init__()
        self.kind = kind
        self.groups = {}
        self.frames = {}
        self.verified = set()
        self.loaded = self.failed = 0

    def register(self, names, size, data):
        keys = tuple(bytes.fromhex(k) if self.kind == 0 else tuple(k) for k in names)
        group = keys, size, data
        for key in keys:
            if key in self.groups:
                raise ValueError('duplicate function key')
            self.groups[key] = group

    def get(self, key, default=None):
        group = self.groups.get(key)
        if group is not None:
            keys, size, data = group
            for name in keys:
                del self.groups[name]
            try:
                decoder = zlib.decompressobj()
                raw = decoder.decompress(data, size + 1)
                if len(raw) != size or not decoder.eof or decoder.unused_data:
                    raise ValueError('invalid function frame')
                records = json.loads(raw)
                if len(records) != len(keys):
                    raise ValueError('invalid function count')
                values = FunctionCompiler.decode(self.kind, records, self.verified)
                if tuple(values) != keys:
                    raise ValueError('function directory mismatch')
            except (AttributeError, KeyError, TypeError, ValueError, OverflowError, RecursionError, zlib.error):
                self.failed += 1
            else:
                self.frames[keys] = size, data
                self.update(values)
                self.loaded += 1
        return super().get(key, default)


class FunctionCompiler:
    """Keep a single verified unit. Disk snapshots contain only versioned data."""
    def __init__(self):
        self.blocks = {}
        self.proofs = {}
        self.trees = {}
        self.frames = {}

    @staticmethod
    def _row(kind, key, value):
        if kind == 1:
            return key, list(value.items())
        if kind == 2:
            length, digest, nodes = value
            return key, length, digest.hex(), base64.b64encode(nodes).decode()
        columns = [base64.b64encode(value.columns[k]).decode() if k not in ('arg', 'source')
                   else value.columns[k] for k in _COLUMNS]
        return [key.hex(), value.first, value.last, columns, value.metadata,
                value.domains, list(value.reads.items()), value.template,
                value.return_label, value.context]

    def export(self):
        """Versioned data-only snapshot. The host authenticates it with user-bound DPAPI."""
        directory, frames = [], []
        total = 0
        for kind, table in enumerate((self.blocks, self.proofs, self.trees)):
            keys = tuple(table)
            for pos in range(0, len(keys), 128):
                group = keys[pos:pos+128]
                saved = self.frames.get((kind, group))
                if saved:
                    size, frame = saved
                else:
                    batch = [self._row(kind, k, table[k]) for k in group]
                    data = json.dumps(batch, separators=(',', ':')).encode()
                    size, frame = len(data), zlib.compress(data, 1)
                total += size
                if total > 96 << 20:
                    return
                names = [k.hex() for k in group] if kind == 0 else group
                directory.append((kind, names, size, len(frame)))
                frames.append(_FRAME + frame)
        header = json.dumps(directory, separators=(',', ':')).encode()
        if len(header) > 4 << 20:
            return
        packed = struct.pack('<II', 4, len(header)) + header + b''.join(frames)
        if frames and len(packed) < (12 << 20) - 32:
            return base64.b64encode(packed).decode()

    def restore(self, payload):
        data = base64.b64decode(payload, validate=True)
        if not 8 <= len(data) < 12 << 20:
            raise ValueError('invalid function cache length')
        version, size = struct.unpack_from('<II', data)
        if version != 4 or size > 4 << 20:
            raise ValueError('unexpected function cache version')
        pos = 8 + size
        tables = [_FrameMap(i) for i in range(3)]
        remaining = 96 << 20
        for kind, names, raw, length in json.loads(data[8:pos]):
            if (type(kind) is not int or kind not in (0, 1, 2) or not 0 < len(names) <= 128
                    or type(raw) is not int or type(length) is not int or not 0 < raw <= remaining
                    or length <= 0 or not data.startswith(_FRAME, pos)):
                raise ValueError('invalid function directory')
            remaining -= raw
            pos += len(_FRAME)
            tables[kind].register(names, raw, data[pos:pos+length])
            pos += length
        if pos != len(data):
            raise ValueError('invalid function cache range')
        self.blocks, self.proofs, self.trees = tables
        self.frames = {}

    @staticmethod
    def decode(kind, records, verified):
        def freeze(value):
            return tuple(map(freeze, value)) if isinstance(value, list) else value

        def chain(items):
            return None if items is None else [freeze(x) for x in items]

        rows, proofs, syntax = (records if kind == i else () for i in range(3))
        blocks = {}
        for hexkey, first, last, columns, meta, domains, reads, template, label, context in rows:
            block = Block.__new__(Block)
            block.first, block.last, block.domains = first, last, domains
            block.columns = {}
            for k, values in zip(_COLUMNS, columns, strict=True):
                if k in ('arg', 'source'):
                    col = [freeze(x) for x in values]
                else:
                    data = base64.b64decode(values, validate=True)
                    col = bytearray(data) if k in ('kind', 'op', 'flag', '_linked') else array('q' if k == 'pc' else 'I', data)
                if len(col) != last - first + 1:
                    raise ValueError('invalid record range')
                block.columns[k] = col
            block.metadata = {name: {int(k): freeze(v) for k, v in entries.items()}
                              for name, entries in meta.items()}
            block.reads = {tuple(k): chain(v) for k, v in reads}
            block.template = chain(template)
            block.return_label, block.context = label, tuple(context)
            blocks[bytes.fromhex(hexkey)] = block
        decisions = {tuple(owner): {freeze(k): v for k, v in items} for owner, items in proofs}
        if any(v not in ('ok', 'left', 'right', 'bool') for values in decisions.values() for v in values.values()):
            raise ValueError('invalid semantic result')
        trees = {}
        actions = set()
        for owner, length, digest, payload in syntax:
            nodes = base64.b64decode(payload, validate=True)
            if len(nodes) % FunctionTrees.node.size or not isinstance(length, int) or length < 0:
                raise ValueError('invalid grammar node range')
            actions.update(FunctionTrees.node.iter_unpack(nodes))
            trees[tuple(owner)] = length, bytes.fromhex(digest), nodes
        novel = actions - verified
        if novel:
            FunctionTrees.verify(novel)
            verified.update(novel)
        return (blocks, decisions, trees)[kind]

    def compile(self, run):
        from galaxy_script_compiler import record_emit
        original = record_emit._Emitter.function
        semantic = SemanticProofs(self.proofs, self.trees)
        pending = {}
        stats = dict(emitted=0, reused=0)

        def function(emitter, sym, body, local_bytes, origin, end):
            if emitter.s.actions is not None:
                return original(emitter, sym, body, local_bytes, origin, end)
            if not isinstance(emitter.templates, _Templates):
                emitter.templates = _Templates(emitter.templates)
            first = len(emitter.s.kind)
            key = emitter.key(sym)
            try:
                # Fingerprint trusted, freshly reduced typed operands (including
                # offsets, constants, locations and symbol identity). No loads().
                digest = hashlib.sha256(pickle.dumps(
                    (sym, body, local_bytes, origin, end, emitter.domains), protocol=5)).digest()
            except (TypeError, pickle.PicklingError, RecursionError):
                stats['emitted'] += 1
                return original(emitter, sym, body, local_bytes, origin, end)
            cached = self.blocks.get(digest)
            if cached and cached.emit(emitter, sym, key, origin):
                body.clear()
                pending[digest] = cached
                stats['reused'] += 1
                return
            emitter.templates.reads = {}
            original(emitter, sym, body, local_bytes, origin, end)
            stats['emitted'] += 1
            pending[digest] = Block(emitter, first, key)
            emitter.templates.reads = None

        with patch.object(record_emit._Emitter, 'function', function):
            report = run(semantic)
        if isinstance(self.blocks, _FrameMap):
            tables = (self.blocks, self.proofs, self.trees)
            stats['frames'] = dict(decoded=sum(t.loaded for t in tables),
                                   skipped_keys=sum(len(t.groups) for t in tables),
                                   rejected=sum(t.failed for t in tables))
        if (report['ok'] and report['verified'] and report['compile_verified']
                and report['_closure_complete'] and report['dependencies_complete']
                and report['coverage'].get('input_integrity') and not report['gaps']):
            self.frames = {}
            if isinstance(self.blocks, _FrameMap):
                # Only carry forward fully checked, unchanged groups. Block
                # and syntax replay retain the original immutable objects.
                for kind, new in enumerate((pending, semantic.current, semantic.syntax.current)):
                    old = tables[kind]
                    keys = tuple(new)
                    for pos in range(0, len(keys), 128):
                        group = keys[pos:pos+128]
                        frame = old.frames.get(group)
                        if frame and all(new[k] is old[k] or kind == 1 and new[k] == old[k] for k in group):
                            self.frames[kind, group] = frame
                stats['frames']['copied'] = len(self.frames)
            self.blocks = pending
            self.proofs = semantic.current
            self.trees = semantic.syntax.current
        stats['syntax'] = dict(functions=len(semantic.syntax.current), reused=semantic.syntax.hits,
                               reused_nodes=semantic.syntax.reductions)
        stats['frontend'] = dict(functions=len(semantic.current), reused_functions=len(semantic.reused),
                                 reused_checks=semantic.hits, evaluated_checks=semantic.misses,
                                 reused_calls=semantic.call_hits, structured_calls=semantic.structured_calls, call_functions=len(semantic.callers),
                                 local_hits=semantic.local_hits, composite_hits=semantic.composite_hits)
        return report, stats
