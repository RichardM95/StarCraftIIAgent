"""Private, single-request-at-a-time state for resident coverage."""
from collections import defaultdict, deque
from hashlib import sha256
import re

from .script import _strip_comments_strings
from .trigger_bindings import _SIGNATURE


def _digest(text):
    return sha256(text.encode()).digest()


def _functions(source):
    """Conservative lexical call hints only. Never authorize a compiler hit."""
    masked, errors = _strip_comments_strings(source)
    if errors:
        return
    braces = re.compile('[{}]')
    end = 0
    for match in _SIGNATURE.finditer(masked):
        if match.start() < end or masked[match.end()-1] != '{':
            continue
        depth = 1
        for brace in braces.finditer(masked, match.end()):
            depth += 1 if brace[0] == '{' else -1
            if not depth:
                end = brace.end()
                yield match[2], source[match.start():end], masked[match.end():end]
                break
        else:
            break


class FunctionIndex:
    """Retain edges by exact function bytes, including across shifted source lines."""
    def __init__(self):
        self.files = {}

    def export(self):
        return [[path, digest.hex(), [[name, body.hex(), sorted(calls)]
                                     for (name, body), calls in rows.items()]]
                for path, (digest, rows) in self.files.items()]

    @classmethod
    def restore(cls, data):
        index = cls()
        index.files = {path: (bytes.fromhex(digest),
                              {(name, bytes.fromhex(body)): frozenset(calls)
                               for name, body, calls in rows})
                       for path, digest, rows in data}
        return index

    def update(self, files):
        current, reverse, changed = {}, defaultdict(set), set()
        reused = scanned = 0
        for path, source in files.items():
            digest = _digest(source)
            previous, records = self.files.get(path, (None, {}))
            if previous == digest:
                current[path] = self.files[path]
                reused += len(records)
                continue
            rows = {}
            for name, text, body in _functions(source):
                key = name, _digest(text)
                if key in records:
                    calls = records[key]
                    reused += 1
                else:
                    calls = frozenset(re.findall(r'\b(\w+)\s*\(', body)) - {'if', 'while', 'for', 'switch', 'return'}
                    scanned += 1
                rows[key] = calls
            current[path] = digest, rows
        for path in self.files.keys() | current.keys():
            old = self.files.get(path, (None, {}))[1]
            new = current.get(path, (None, {}))[1]
            if old is new:
                continue
            changed.update(name for name, _ in old.keys() ^ new.keys())
        affected = set(changed)
        if affected:
            for snapshot in (self.files, current):
                for _, rows in snapshot.values():
                    for (name, _), calls in rows.items():
                        for callee in calls:
                            reverse[callee].add(name)
            pending = deque(changed)
            while pending:
                for caller in reverse[pending.popleft()] - affected:
                    affected.add(caller)
                    pending.append(caller)
        self.files = current
        return dict(scanned=scanned, reused=reused, changed=len(changed),
                    affected=len(affected), sample=sorted(affected)[:20])


class CoverageSession:
    """One successful GUI snapshot. Diagnostic reports never serve as verdicts."""
    def __init__(self):
        self.key = self.snapshot = None
        self.fragments = None
        self.assembly = None
        self.documents = {}
        self.functions = FunctionIndex()
        self.stats = {}

    def begin(self, target, report):
        self.stats = dict(documents_reused=sum(
            str(d.path) in self.documents and d.root is self.documents[str(d.path)].root for d in target.documents),
                          gui_check='fresh', gui_generation='fresh')
        self.documents = {str(d.path): d for d in target.documents}
        return self.identity(target, report['capability_fingerprint'], report['input_fingerprint'])

    @staticmethod
    def identity(target, capability, inputs):
        # Include provider order (even where the graph is represented by a dict).
        return (str(target.path), capability, target.context_fingerprint,
                inputs, tuple(map(str, target.registered)),
                tuple(target.graph['nodes']), target.graph)
