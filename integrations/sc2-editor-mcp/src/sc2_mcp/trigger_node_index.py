"""Ordered XML declaration index and optional protected GUI assemblies."""
import base64
import hashlib
import json
import marshal
import os
from pathlib import Path
import struct
import sys
import zlib

from .sc2_compiler_cache import _disk, _hash
from .trigger_incremental import FunctionIndex

ROOT = Path(__file__).resolve().parents[4]
MAX_RAW = 192 << 20


def _shape(node):
    return node.tag, node.attrib, node.text, node.tail, [_shape(n) for n in node]


def _digest(value):
    # Only feed the digest. Never deserialize marshal bytes from disk.
    return hashlib.sha256(marshal.dumps(value, 2)).digest()


def index(doc, prior=None, path=None, neutral=None):
    """Bind owner, declaration order, static layout and each executable subtree."""
    structure = hashlib.sha256()
    rows = bytearray(32)
    changed = set()
    slots = {e: k for k, e in doc.elements.items() if k[1] in ('Trigger', 'FunctionCall', 'Param')}

    def visit(node, depth):
        key = slots.get(node)
        if key is None:
            if depth == 0 or depth == 1 and node.tag == 'Library':
                structure.update(_digest(('container', node.tag, node.attrib, node.text, node.tail, len(node))))
                for child in node:
                    visit(child, depth + 1)
            else:
                structure.update(_digest(_shape(node)))
            return
        structure.update(_digest((key, node.attrib)))
        shape = _shape(node)
        full = _digest(shape)
        start = len(rows)
        rows.extend(full)
        # Ignore only leaf changes invisible to GUI reference validation.
        if key[1] == 'Trigger':
            # Deleting a flag can concatenate the indentation on both sides.
            # Keep non-whitespace tails and the original full digest.
            rows.extend(_digest([(tag, attrs, text, tail if tail and tail.strip() else None, children)
                                 for tag, attrs, text, tail, children in shape[-1]
                                 if not (tag in ('InitOff', 'FlagInitiallyOff')
                                         and not attrs and not children and not (tail or '').strip())]))
        elif key[1] == 'FunctionCall':
            if any(x[0] == 'ScriptCode' and not x[4] for x in shape[-1]):
                rows.extend(_digest([(x[0], x[1], None, x[3], []) if x[0] == 'ScriptCode'
                                     and not x[4] else x for x in shape[-1]]))
            else:
                rows.extend(full)
        if prior and prior[start:start+32] != full:
            changed.add((path, key))
            if len(rows) > start+32 and prior[start+32:len(rows)] == rows[start+32:]:
                neutral.add((path, key))

    visit(doc.root, 0)
    rows[:32] = structure.digest()
    doc._coverage_index = bytes(rows)
    if prior and prior[:32] == rows[:32] and len(prior) == len(rows):
        return changed


def disk_key(path, capability):
    if os.environ.get('SC2_COMPILER_CACHE') == 'disk':
        return _hash(['xml-v2', str(ROOT), str(path), sys.version, sys.executable, capability])


# The format is private, versioned by the capability digest. Keep the compact
# in-process marshal stream separate from all data crossing the disk boundary.
def _encode(value):
    kind = type(value)
    if kind is dict:
        if all(type(k) is str and k != '$' for k in value):
            return {k: _encode(v) for k, v in value.items()}
        return {'$': 'map', 'v': [[_encode(k), _encode(v)] for k, v in value.items()]}
    if kind is list:
        return [_encode(v) for v in value]
    if kind is bytes:
        return {'$': 'bytes', 'v': value.hex()}
    if kind in (tuple, set, frozenset):
        return {'$': kind.__name__, 'v': [_encode(v) for v in value]}
    if value is None or kind in (str, int, bool, float):
        return value
    raise TypeError('unsupported fragment value')


def _decode(obj):
    if '$' not in obj:
        return obj
    tag, value = obj['$'], obj['v']
    if tag == 'map':
        return dict(value)
    if tag == 'bytes':
        return bytes.fromhex(value)
    return {'tuple': tuple, 'set': set, 'frozenset': frozenset}[tag](value)


def _pack(value):
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()
    if len(raw) > MAX_RAW:
        raise ValueError('oversize XML cache section')
    return zlib.compress(raw, 1)


def _unpack(data, hook=None):
    decoder = zlib.decompressobj()
    raw = decoder.decompress(data, MAX_RAW)
    if not decoder.eof or decoder.unused_data:
        raise ValueError('invalid XML cache section')
    return json.loads(raw, object_hook=hook)


def pack_fragments(values):
    try:
        return _pack(_encode(values))
    except (TypeError, ValueError, RecursionError):
        return b''


def unpack_fragments(data):
    if data:
        try:
            items, calls, globals_ = _unpack(data, _decode)
            if isinstance(items, dict) and isinstance(calls, dict) and isinstance(globals_, tuple):
                return items, calls, globals_
        except (TypeError, KeyError, ValueError, RecursionError, zlib.error):
            pass
    return {}, {}, None


def save(key, session):
    sources, _, _, _, details = session.snapshot
    source, evidence, assembled = session.assembly
    fragments = session.fragments
    records = [[p, d.sha256, base64.b64encode(d.index).decode()] for p, d in fragments.docs.items()]
    # Independent compressed sections avoid parsing maps and generated code
    # on an XML edit, or materializing the fragment graph on an exact hit.
    try:
        nodes = _pack([_hash(fragments.scope).hex(), records])
        assembly = _pack([details, source['source_map'], bool(evidence), assembled, session.functions.export()])
    except (TypeError, ValueError, RecursionError):
        return
    extra = fragments.portable
    limit = (48 << 20) - 32
    header = _hash(session.key) + _hash(sources) + struct.pack('<II', len(nodes), len(assembly))
    size = len(header) + len(nodes) + len(assembly)
    if size <= limit:
        data = header + nodes + assembly
        if extra and size + len(extra) <= limit:
            data += extra
        _disk(ROOT, key, hashlib.sha256(key + data).digest() + data, xml=True)


def load(key, identity, sources):
    if not key:
        return
    data = _disk(ROOT, key, xml=True)
    if not data or len(data) <= 104 or hashlib.sha256(key + data[32:]).digest() != data[:32]:
        return
    if data[64:96] != _hash(list(sources.items())):
        return
    n, a = struct.unpack_from('<II', data, 96)
    if not n or not a or 104 + n + a > len(data):
        return
    try:
        if data[32:64] == _hash(identity):
            details, mapping, evidence, assembled, functions = _unpack(data[104+n:104+n+a])
            if (not details['complete'] or details['gaps'] or not isinstance(mapping, list)
                    or not isinstance(assembled['agentgenerated.galaxy'], str)):
                return
            return 'exact', (details, (dict(source_map=mapping), evidence, assembled),
                             FunctionIndex.restore(functions))
        scope, records = _unpack(data[104:104+n])
        docs = {p: (h, base64.b64decode(i, validate=True)) for p, h, i in records}
        return 'nodes', (scope, docs, data[104+n+a:])
    except (TypeError, ValueError, KeyError, AttributeError, RecursionError, zlib.error):
        return
