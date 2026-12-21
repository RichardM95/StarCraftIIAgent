"""Ordered XML declaration index and optional protected GUI assemblies."""
import hashlib
import json
import marshal
import os
from pathlib import Path
import struct
import sys
import zlib

from .sc2_compiler_cache import _disk, _hash, _FRAME
from .trigger_incremental import FunctionIndex

ROOT = Path(__file__).resolve().parents[4]
MAX_RAW = 192 << 20


def _shape(node):
    return node.tag, node.attrib, node.text, node.tail, [_shape(n) for n in node]


def _digest(value):
    # Only feed the digest. Never deserialize marshal bytes from disk.
    return hashlib.sha256(marshal.dumps(value, 2)).digest()


def _neutral(kind, shape):
    # Ignore only leaf changes invisible to GUI reference validation.
    if kind == 'Trigger':
        # Deleting a flag can concatenate the indentation on both sides.
        # Keep non-whitespace tails and the original full digest.
        return _digest([(tag, attrs, text, tail if tail and tail.strip() else None, children)
                             for tag, attrs, text, tail, children in shape[-1]
                             if not (tag in ('InitOff', 'FlagInitiallyOff')
                                     and not attrs and not children and not (tail or '').strip())])
    elif kind == 'FunctionCall':
        if any(x[0] == 'ScriptCode' and not x[4] for x in shape[-1]):
            return _digest([(x[0], x[1], None, x[3], []) if x[0] == 'ScriptCode'
                                 and not x[4] else x for x in shape[-1]])
        else:
            return _digest(shape)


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
        if key[1] != 'Param':
            rows.extend(_neutral(key[1], shape))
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
    """Keep the validated reference table opaque across neutral edits."""
    try:
        frames = []
        total = 0
        for i, value in enumerate(values):
            if i == 1 and isinstance(value, tuple):
                count, size, packed = value
            else:
                raw = json.dumps(_encode(value), ensure_ascii=False, separators=(',', ':')).encode()
                size = len(raw)
                packed = zlib.compress(raw, 1)
                if i == 1:
                    count = len(value)
            total += size
            if total > MAX_RAW:
                return b''
            frames.append(struct.pack('<II', count, size) + packed if i == 1 else packed)
        return _FRAME.join(frames)
    except (TypeError, ValueError, RecursionError):
        return b''


def _call_table(frame):
    count, size, data = frame
    decoder = zlib.decompressobj()
    raw = decoder.decompress(data, size + 1)
    if not decoder.eof or decoder.unused_data or len(raw) != size:
        raise ValueError('invalid reference frame')
    calls = json.loads(raw, object_hook=_decode)
    if not isinstance(calls, dict) or len(calls) != count:
        raise ValueError('invalid reference table')
    return calls


def unpack_fragments(data, *, defer_calls=False):
    if data:
        try:
            items, refs, globals_ = data.split(_FRAME)
            if len(refs) <= 8:
                raise ValueError('missing references')
            count, size = struct.unpack_from('<II', refs)
            if not 0 < size <= MAX_RAW or count > size:
                raise ValueError('invalid reference size')
            frame = count, size, refs[8:]
            remaining = MAX_RAW - size
            decoded = []
            for part in (items, globals_):
                decoder = zlib.decompressobj()
                raw = decoder.decompress(part, remaining+1)
                remaining -= len(raw)
                if remaining < 0 or not decoder.eof or decoder.unused_data:
                    raise ValueError('invalid fragment size')
                decoded.append(json.loads(raw, object_hook=_decode))
            items, globals_ = decoded
            if isinstance(items, dict) and isinstance(globals_, tuple):
                return items, frame if defer_calls else _call_table(frame), globals_
        except (TypeError, KeyError, ValueError, RecursionError, zlib.error):
            pass
    return {}, {}, None


class DeferredMappings:
    """A compact response needs the count only. Full responses decode once."""
    def __init__(self, count, data):
        self.count = count
        self.data = data

    def __len__(self):
        return self.count

    def materialize(self):
        records = _unpack(self.data)
        if not isinstance(records, list) or len(records) != self.count:
            raise ValueError('invalid mapping table')
        return records


def materialize(details):
    mappings = details.get('used_mappings')
    if isinstance(mappings, DeferredMappings):
        try:
            details['used_mappings'] = mappings.materialize()
        except (TypeError, ValueError, RecursionError, zlib.error):
            return False
    return True


def prepare(fragments, details, source, evidence, assembled, functions):
    """Compress private sections during compilation. No writes until validation."""
    records = [[p, d.sha256, len(d.index), len(d.image)] for p, d in fragments.docs.items()]
    # Independent compressed sections avoid parsing maps and generated code
    # on an XML edit, or materializing the fragment graph on an exact hit.
    try:
        header = _pack([_hash(fragments.scope).hex(), records])
        nodes = struct.pack('<I', len(header)) + header + b''.join(
            _FRAME + d.index + d.image for d in fragments.docs.values())
        rows = details['used_mappings']
        core = _pack([dict(details, used_mappings=len(rows)), source['source_map'],
                      bool(evidence), assembled, functions.export()])
        assembly = _FRAME + struct.pack('<I', len(core)) + core + _FRAME + _pack(rows)
    except (TypeError, ValueError, RecursionError):
        return
    return nodes, assembly


def save(key, session):
    sources, _, _, _, details = session.snapshot
    fragments = session.fragments
    sections = getattr(fragments, 'sections', None)
    if sections is None:
        sections = prepare(fragments, details, *session.assembly, session.functions)
    if not sections:
        return
    nodes, assembly = sections
    fragments.sections = None
    extra = _FRAME + fragments.portable if fragments.portable else b""
    limit = (48 << 20) - 32
    header = _hash(session.key) + _hash(sources) + struct.pack('<II', len(nodes), len(assembly))
    size = len(header) + len(nodes) + len(assembly)
    if size <= limit:
        data = header + nodes + assembly
        if extra and size + len(extra) <= limit:
            data += extra
        blocks = _disk(ROOT, key, hashlib.sha256(key + data).digest() + data, xml=True)
        if isinstance(blocks, tuple):
            session.stats['xml_blocks_written'], session.stats['xml_blocks_reused'] = blocks


def load(key, identity, sources, *, compact=False):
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
            pos = 104+n+len(_FRAME)
            end = pos + 4 + int.from_bytes(data[pos:pos+4], 'little')
            if end + len(_FRAME) >= 104+n+a or not data.startswith(_FRAME, end):
                return
            details, mapping, evidence, assembled, functions = _unpack(data[pos+4:end])
            count = details['used_mappings']
            if not isinstance(count, int) or not 0 <= count <= MAX_RAW:
                return
            details['used_mappings'] = DeferredMappings(count, data[end+len(_FRAME):104+n+a])
            if not compact and not materialize(details):
                return
            if (not details['complete'] or details['gaps'] or not isinstance(mapping, list)
                    or not isinstance(assembled['agentgenerated.galaxy'], str)):
                return
            return 'exact', (details, (dict(source_map=mapping), evidence, assembled),
                             FunctionIndex.restore(functions))
        end = 108 + int.from_bytes(data[104:108], 'little')
        scope, records = _unpack(data[108:end])
        docs = {}
        for path, digest, size, image in records:
            start = end + len(_FRAME)
            end = start + size + image
            if min(size, image) < 0 or end > 104+n:
                return
            docs[path] = digest, data[start:start+size], data[start+size:end]
        if end == 104+n:
            return 'nodes', (scope, docs, data[104+n+a+len(_FRAME):])
    except (TypeError, ValueError, KeyError, AttributeError, RecursionError, zlib.error):
        return
