"""Reuse independent GUI callbacks and definitions after the complete reference check."""
from hashlib import sha256
from types import SimpleNamespace
from itertools import islice
import marshal
import zlib


def _changes(old, new, neutral):
    """Only executable nodes can change. Reject registration, layout and symbol edits."""
    from .trigger_node_index import index
    changes = set()
    for path, doc in new.items():
        prior = old[path]
        if prior.sha256 == doc.sha256:
            if hasattr(prior, 'index'):
                doc._coverage_index = prior.index
            continue
        if hasattr(prior, 'index'):
            previous = prior.index
        else:
            index(prior)
            previous = prior._coverage_index
        if hasattr(doc, '_local_change'):
            digest, item = doc._local_change
            if digest != prior.sha256:
                return None
            changes.add((path, item))
            neutral.add((path, item))
            continue
        delta = index(doc, previous, path, neutral)
        if delta is None:
            return None
        changes.update(delta)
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
    def __init__(self, target, sources, capability, previous=None, restored=None):
        self.packed = None
        self.portable = b''
        self.published = False
        self.disk_reuse = False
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
        if restored and (not previous or previous.scope != self.scope):
            from .sc2_compiler_cache import _hash
            scope, docs, payload = restored
            if scope == _hash(self.scope).hex() and list(docs) == list(self.docs):
                old = {p: SimpleNamespace(sha256=h, index=i) for p, (h, i, _) in docs.items()}
                self.changed = _changes(old, self.docs, self.neutral)
                if self.changed is not None:
                    from .trigger_node_index import unpack_fragments
                    self.old, self.prior_calls, self.previous_globals = unpack_fragments(
                        payload, defer_calls=self.changed == self.neutral)
                    self.disk_reuse = self.previous_globals is not None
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
            if isinstance(self.calls, tuple):
                self.call_stats['reused'] = self.calls[0]
                self.call_stats['deferred'] = True
            else:
                self.call_stats['reused'] = len(self.calls)
            return dict(errors=list(target.problems)), 'incremental'
        if isinstance(self.prior_calls, tuple):
            from .trigger_node_index import _call_table
            try:
                self.prior_calls = _call_table(self.prior_calls)
            except (KeyError, TypeError, ValueError, RecursionError, zlib.error):
                self.prior_calls = {}
        return full(target, node_limit=0, _call_cache=self), 'fresh'

    def release_xml(self, *, persist=False):
        """Keep the old comparison input without retaining millions of ET objects."""
        from .errors import SC2Error
        from .trigger_node_index import index
        from .trigger_projection import snapshot
        compact = {}
        for path, doc in self.docs.items():
            raw = doc.path.read_bytes()
            if sha256(raw).hexdigest() != doc.sha256:
                raise SC2Error('trigger_inputs_changed', 'GUI document changed during snapshot')
            if not hasattr(doc, '_coverage_index'):
                index(doc)
            compact[path] = SimpleNamespace(sha256=doc.sha256, index=doc._coverage_index, image=snapshot(doc, raw))
        self.docs = compact
        values = (self.items, self.calls, self.globals)
        if persist:
            from .trigger_node_index import pack_fragments
            self.portable = pack_fragments(values)
        self.packed = zlib.compress(marshal.dumps(values), 1)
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
            added = list(islice(reversed(local.items()), len(local)-local_count))[::-1] if len(local) > local_count else []
            self.locals.update(repr(added).encode())
            self.items[identity] = dict(
                state=state, reads=reads, lines=gen.lines[start:],
                maps=[dict(row, start=row['start']-start, end=row['end']-start)
                      for row in gen.source_map[mark:]],
                schedule=schedule[init:], used=used[calls:], functions=requested,
                locals=added, helpers=gen.expression_helpers.copy(),
                banks=gen.bank_preloads[len(state[2]):],
                lengths=(gen.body_decl_lens[identity], gen.body_init_lens[identity]))
