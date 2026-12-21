"""Function record reuse for the pinned core in the isolated compiler process."""
import base64
import json
import zlib
from array import array
import hashlib
import pickle
from unittest.mock import patch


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


class SemanticProofs:
    """Replay pure primitive typing decisions within the same function signature.

    The parser still resolves names, scopes, declared types, call targets, constants
    and control flow. Never import type objects from a previous compiler instance.
    """
    checks = ('check_assign_convert', 'check_bool_cond', 'check_arith_op', 'check_shift_op',
              'check_bitwise_op', 'check_rel_op', 'check_eq_op', 'check_logical_op')

    def __init__(self, previous):
        self.previous = previous
        self.current = {}
        self.reused = set()
        self.hits = self.misses = 0

    def attach(self, unit):
        ts = unit.ts
        for name in self.checks:
            original = getattr(ts, name)
            setattr(ts, name, self._check(unit, original, name))

    def _check(self, unit, original, name):
        def check(*args, **kwargs):
            sym = unit.current_func_sym
            if sym is None or sym.gtype is None:
                return original(*args, **kwargs)
            operands = args[1:] if name == 'check_arith_op' else args
            shape = []
            for t in operands:
                base = t.strip_const()
                if base.kind != 'prim' or t.kind not in ('prim', 'const'):
                    return original(*args, **kwargs)
                shape.append((t.kind, t.mangled, t.size, base.mangled, base.size))
            owner = (sym.defined_file, sym.name, sym.gtype.mangled)
            operation = args[0] if name == 'check_arith_op' else kwargs.get('do_while', False)
            key = (name, operation, *shape)
            now = self.current.setdefault(owner, {})
            outcome = self.previous.get(owner, {}).get(key)
            if outcome is not None:
                self.hits += 1
                self.reused.add(owner)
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
            return result, error
        return check


class FunctionCompiler:
    """Only retain one verified translation unit. No cache payload is deserialized."""
    def __init__(self):
        self.blocks = {}
        self.proofs = {}

    def export(self):
        """Versioned data-only snapshot. The host authenticates it with user-bound DPAPI."""
        rows = []
        for digest, block in self.blocks.items():
            columns = [base64.b64encode(block.columns[k]).decode() if k not in ('arg', 'source')
                       else block.columns[k] for k in _COLUMNS]
            rows.append([digest.hex(), block.first, block.last, columns, block.metadata,
                         block.domains, list(block.reads.items()), block.template,
                         block.return_label, block.context])
        proofs = [(owner, list(values.items())) for owner, values in self.proofs.items()]
        data = json.dumps([1, rows, proofs], separators=(',', ':')).encode()
        if len(data) <= 96 << 20:
            packed = zlib.compress(data, 1)
            if len(packed) < (12 << 20) - 32:
                return base64.b64encode(packed).decode()

    def restore(self, payload):
        def freeze(value):
            return tuple(map(freeze, value)) if isinstance(value, list) else value

        def chain(items):
            return None if items is None else [freeze(x) for x in items]

        decoder = zlib.decompressobj()
        raw = decoder.decompress(base64.b64decode(payload, validate=True), 96 << 20)
        if not decoder.eof or decoder.unused_data:
            raise ValueError('invalid function record size')
        version, rows, proofs = json.loads(raw)
        if version != 1:
            raise ValueError('unexpected function cache version')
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
        self.blocks, self.proofs = blocks, decisions

    def compile(self, run):
        from galaxy_script_compiler import record_emit
        original = record_emit._Emitter.function
        semantic = SemanticProofs(self.proofs)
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
        if report['verified'] and report['compile_verified'] and report['_closure_complete'] and not report['gaps']:
            self.blocks = pending
            self.proofs = semantic.current
        stats['frontend'] = dict(functions=len(semantic.current), reused_functions=len(semantic.reused),
                                 reused_checks=semantic.hits, evaluated_checks=semantic.misses)
        return report, stats
