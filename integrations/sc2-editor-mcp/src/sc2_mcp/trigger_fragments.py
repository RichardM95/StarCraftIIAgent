"""Reuse independent GUI callbacks and definitions after the complete reference check."""
from hashlib import sha256
from types import SimpleNamespace
import marshal
import zlib


def _same(left, right):
    pending = [(left, right)]
    while pending:
        a, b = pending.pop()
        if (a.tag != b.tag or a.attrib != b.attrib or a.text != b.text or a.tail != b.tail
                or len(a) != len(b)):
            return False
        pending.extend(zip(a, b))
    return True


def _reference_neutral(left, right, kind):
    """Only ignore edits invisible to walk(), validate_call and ownership checks."""
    def children(e):
        return [n for n in e if not (kind == 'Trigger' and n.tag in ('InitOff', 'FlagInitiallyOff')
                                     and not n.attrib and not len(n))]
    a, b = children(left), children(right)
    return (left.attrib == right.attrib and len(a) == len(b)
            and all((x.tag == y.tag and x.attrib == y.attrib and x.text == y.text
                     and len(x) == len(y) and all(_same(u, v) for u, v in zip(x, y)))
                    or (kind == 'FunctionCall' and x.tag == y.tag == 'ScriptCode'
                                   and x.attrib == y.attrib and not len(x) and not len(y))
                    for x, y in zip(a, b)))


def _stream_pairs(data, root):
    """Compare a prior XML image one declaration at a time, in registration order."""
    import io
    from xml.etree import ElementTree as ET

    stack = []
    depth = 0
    ready = None
    stream = ET.iterparse(io.BytesIO(zlib.decompress(data)), events=('start', 'end'))
    for event, element in stream:
        # The following event makes the previous element's tail available even
        # when the closing tag fell exactly at the parser's buffer boundary.
        if ready is not None:
            yield ready
            stack[-1][0].remove(ready[0])
            ready = None
        if event == 'start':
            if depth == 0 or (depth == 1 and element.tag == 'Library'):
                expected = root if not stack else next(stack[-1][2], None)
                if expected is None or element.tag != expected.tag or element.attrib != expected.attrib:
                    yield None, None
                    return
                stack.append((element, expected, iter(expected)))
            depth += 1
        else:
            depth -= 1
            if depth == len(stack):
                ready = (element, next(stack[-1][2], None))
            elif depth < len(stack):
                _, expected, remaining = stack.pop()
                if next(remaining, None) is not None or element.text != expected.text:
                    yield None, None
                    return
                if stack:
                    stack[-1][0].remove(element)


def _changes(old, new, neutral):
    """Only executable nodes can change. Reject registration, layout and symbol edits."""
    changes = set()
    for path, doc in new.items():
        prior = old[path]
        if prior.sha256 == doc.sha256:
            continue
        editable = {node: key for key, node in doc.elements.items()
                    if key[1] in ('Trigger', 'FunctionCall', 'Param')}
        if hasattr(prior, 'compressed'):
            pairs = _stream_pairs(prior.compressed, doc.root)
        else:
            if prior.elements.keys() != doc.elements.keys() or prior.standard != doc.standard:
                return None
            pairs = [(prior.root, doc.root)]
        for pair in pairs:
            pending = [pair]
            while pending:
                left, right = pending.pop()
                if left is None or right is None or left.tag != right.tag or left.attrib != right.attrib:
                    return None
                key = editable.get(right)
                if key is not None:
                    if not _same(left, right):
                        changes.add((path, key))
                        if _reference_neutral(left, right, key[1]):
                            neutral.add((path, key))
                    continue
                if left.text != right.text or left.tail != right.tail or len(left) != len(right):
                    return None
                pending.extend(zip(left, right))
    return changes


def _mapping(row, docs):
    # The call site and the definition may be in different modified documents.
    row = row.copy()
    for field in ('gui_call_sha256', 'sha256'):
        if field in row:
            row[field] = docs[row['path']].sha256
    if 'definition_source' in row:
        ref = row['definition_source']
        row['definition_source'] = dict(ref, sha256=docs[ref['path']].sha256)
    return row


class Fragments:
    """Private per-generation transaction. Publish only after input verification."""
    def __init__(self, target, sources, capability, previous=None):
        self.packed = None
        self.docs = {str(d.path): d for d in target.documents}
        paths = {d.path.as_posix() for d in target.documents}
        self.scope = (str(target.path), target.context_fingerprint, capability,
                      tuple(self.docs), tuple(target.graph['nodes']), target.graph,
                      {k: v for k, v in target.inputs.items() if k not in paths},
                      list(sources.items()))
        self.items = {}
        self.old = {}
        self.changed = None
        self.neutral = set()
        self.calls, self.prior_calls = {}, {}
        self.call_stats = dict(validated=0, reused=0)
        self.stats = dict(generated=0, reused=0)
        self.definitions = dict(generated=0, reused=0)
        self.locals = sha256()
        self.globals = None
        self.previous_globals = None
        if previous and previous.scope == self.scope:
            self.changed = _changes(previous.docs, self.docs, self.neutral)
            if self.changed is not None:
                if previous.packed is not None:
                    # Only the private bytes created below. Never accept marshal
                    # data from disk, the project, IPC or another interpreter.
                    self.old, self.prior_calls, self.previous_globals = marshal.loads(zlib.decompress(previous.packed))
                else:
                    self.old = previous.items
                    self.prior_calls = previous.calls
                    self.previous_globals = previous.globals

    def validate(self, validate, element, key, owner, resolve):
        # Only these three node kinds can differ when prior_calls is available.
        # Resolution errors and unsuccessful checks are never memoized.
        identity = str(owner.path), key
        deps = self.prior_calls.get(identity)
        if deps is not None and identity not in self.changed and self.changed.isdisjoint(deps):
            self.calls[identity] = deps
            self.call_stats['reused'] += 1
            return ()
        reads = []
        def track(node, source):
            doc, item = resolve(node, source)
            if node[1] in ('Trigger', 'FunctionCall', 'Param'):
                reads.append((str(doc.path), node))
            return doc, item
        problems = validate(element, key, owner, track)
        self.call_stats['validated'] += 1
        if not problems:
            self.calls[identity] = tuple(reads)
        return problems

    def check(self, target, full):
        # Only published fragments have passed full reference + structure validation.
        if self.changed is not None and self.changed == self.neutral:
            target.refresh()
            self.calls = self.prior_calls
            self.call_stats['reused'] = len(self.calls)
            return dict(errors=list(target.problems)), 'incremental'
        return full(target, node_limit=0, _call_cache=self), 'fresh'

    def release_xml(self):
        """Keep the old comparison input without retaining millions of ET objects."""
        from .errors import SC2Error
        compact = {}
        for path, doc in self.docs.items():
            raw = doc.path.read_bytes()
            if sha256(raw).hexdigest() != doc.sha256:
                raise SC2Error('trigger_inputs_changed', 'GUI document changed during snapshot')
            compact[path] = SimpleNamespace(sha256=doc.sha256, compressed=zlib.compress(raw, 1))
        self.docs = compact
        self.packed = zlib.compress(marshal.dumps((self.items, self.calls, self.globals)), 1)
        self.items = self.calls = self.globals = None

    def finish(self):
        self.old = {}
        self.prior_calls = {}
        return self

    def emit(self, gen, doc, key, fn):
        if self.globals is None:
            # A changed Param may also feed a constant or an array dimension.
            self.globals = ({k: v.copy() for k, v in gen.global_variables.items()},
                            gen.global_constants.copy())
            if self.previous_globals != self.globals:
                self.old = {}
            self.previous_globals = None
        identity = str(doc.path), key
        trigger = key[1] == 'Trigger'
        stats = self.stats if trigger else self.definitions
        schedule = gen.schedule[(identity[0], key[0])] if trigger else []
        used = gen.mapping().used
        local = gen.local_symbols = getattr(gen, 'local_symbols', {})
        # Local variable spellings, pending helpers and initialization state
        # are observable across callbacks. Skip replay on any divergence.
        local_count = len(local)
        state = (self.locals.digest(), tuple(gen.expression_helpers.items()),
                 tuple(gen.bank_preloads), frozenset(gen.campaign_ai))
        old = self.old.get(identity)
        start = len(gen.lines)
        if (old and old['state'] == state and self.changed.isdisjoint(old['reads'])
                and not gen.resource_inputs):
            gen.lines.extend(old['lines'])
            for row in old['maps']:
                gen.source_map.append(dict(row, start=row['start']+start, end=row['end']+start))
            schedule.extend(old['schedule'])
            used.extend(_mapping(row, self.docs) for row in old['used'])
            local.update(old['locals'])
            self.locals.update(repr(old['locals']).encode())
            gen.expression_helpers.update(old['helpers'])
            gen.bank_preloads.extend(old['banks'])
            for path, node in old['functions']:
                current = self.docs[path]
                gen.functions[path, node] = (current, node, current.elements[node])
            gen.body_decl_lens[identity], gen.body_init_lens[identity] = old['lengths']
            self.items[identity] = old
            stats['reused'] += 1
            return
        stats['generated'] += 1
        reads = {identity}
        resolve = gen.target.resolve
        inherited = "resolve" not in vars(gen.target)
        def track(node, source):
            owner, element = resolve(node, source)
            reads.add((str(owner.path), node))
            return owner, element

        mark, init, calls = len(gen.source_map), len(schedule), len(used)
        # Record even assignments to functions that an earlier trigger also requested.
        functions = gen.functions
        gen.functions = {}
        gen.target.resolve = track
        try:
            fn()
        finally:
            if inherited:
                del gen.target.resolve
            else:
                gen.target.resolve = resolve
            requested = tuple(gen.functions)
            functions.update(gen.functions)
            gen.functions = functions
        if not gen.resource_inputs:
            # Generator only appends local names while lowering a body.
            added = list(local.items())[local_count:] if len(local) > local_count else []
            self.locals.update(repr(added).encode())
            self.items[identity] = dict(
                state=state, reads=reads, lines=gen.lines[start:],
                maps=[dict(row, start=row['start']-start, end=row['end']-start)
                      for row in gen.source_map[mark:]],
                schedule=schedule[init:], used=used[calls:], functions=requested,
                locals=added, helpers=gen.expression_helpers.copy(),
                banks=gen.bank_preloads[len(state[2]):],
                lengths=(gen.body_decl_lens[identity], gen.body_init_lens[identity]))
