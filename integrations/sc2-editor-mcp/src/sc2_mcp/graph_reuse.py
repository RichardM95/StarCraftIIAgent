"""Disposable parse results for SC2Graph. Never authorize edits or builds."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
from xml.parsers.expat import EXPAT_VERSION

import sc2_official
from .storage import atomic_write, guard_absolute_path
from .errors import SC2Error


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), default=str).encode()


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _load(path):
    try:
        checksum, raw = guard_absolute_path(path).read_bytes().split(b'\n', 1)
        if checksum == _digest(raw).encode():
            value = json.loads(raw)
            if isinstance(value, dict):
                return value
    except (OSError, ValueError, SC2Error, RecursionError):
        pass
    return {}


def _save(path, value):
    raw = _encode(value)
    try:
        atomic_write(path, _digest(raw).encode() + b'\n' + raw)
    except (OSError, SC2Error):
        pass  # Read-only storage must not prevent a validated query.


@contextmanager
def official_summaries(state):
    """Persist only verified Catalog/trigger root and count, never dependency decisions."""
    path = state / 'sc2graph' / 'official-xml.cache'
    identity = [1, EXPAT_VERSION, _digest(Path(sc2_official.__file__).read_bytes())]
    saved = _load(path)
    previous = saved.get('entries') if saved.get('identity') == identity else None
    entries = dict(previous) if isinstance(previous, dict) else {}
    token = sc2_official.graph_summaries.set(entries)
    try:
        yield
    finally:
        sc2_official.graph_summaries.reset(token)
    if entries and previous != entries:
        # Limit stale builds without retaining XML payloads.
        _save(path, dict(identity=identity, entries=dict(list(entries.items())[-4096:])))


def _native_key(target, missing):
    if target.problems:
        return None
    paths = [p.as_posix() for p in target.native_inputs]
    if any(p not in target.inputs for p in paths):
        return None
    from . import trigger_pipeline
    import sc2_triggers
    return _digest(_encode([1, EXPAT_VERSION, target.context_fingerprint, target.graph,
                            paths, target.inputs, sorted(missing),
                            *[_digest(Path(m.__file__).read_bytes())
                              for m in (trigger_pipeline, sc2_triggers)]]))


def _valid_lines(lines, missing):
    if not isinstance(lines, list) or not lines:
        return False
    for line in lines:
        if not isinstance(line, str):
            return False
        match = re.fullmatch(r'native [a-z]+ ([A-Za-z0-9_]+)\((?:[a-z]+ (?:p\d+|t)(?:, [a-z]+ p\d+)*)?\);', line)
        if not match or match[1] not in missing:
            return False
    return True


def native_declarations(service, project_id, root, files):
    from .trigger_pipeline import missing_natives, native_supplement, target_for
    record = service.record(project_id)[0]
    path = service.state / 'sc2graph' / ('native-' + project_id + '.cache')
    missing = missing_natives(files)
    saved = _load(path)
    with official_summaries(service.state):
        if saved.get('key') and _valid_lines(saved.get('lines'), missing):
            # Re-resolve actual providers, registration order and every input
            # digest before trusting the derived signatures.
            probe = target_for(root, record=record, _native_only=True, _native_inputs_only=True)
            if saved['key'] == _native_key(probe, missing):
                return '\n'.join(saved['lines']) + '\n'
        target = target_for(root, record=record, _native_only=True)
        try:
            supplement, evidence = native_supplement(target, files, missing=missing)
        except ValueError:
            # Cross-library references require the full provider table.
            target = target_for(root, record=record)
            supplement, evidence = native_supplement(target, files, missing=missing)
            return supplement if evidence else ''
        if evidence:
            key = _native_key(target, missing)
            if key and _valid_lines(supplement.splitlines(), missing):
                _save(path, dict(key=key, lines=supplement.splitlines()))
            return supplement
        return ''
