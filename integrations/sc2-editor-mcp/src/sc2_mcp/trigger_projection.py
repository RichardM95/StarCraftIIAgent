"""Private read-only XML projection for the coverage worker.

Only a single, reference-neutral edit in a previously validated flat library
qualifies. The registration tree retains every declaration in order. Bodies
of calls and parameters are parsed on first use via Document.elements.
"""
import hashlib
import re
import struct
import xml.etree.ElementTree as ET
import zlib

from .trigger_node_index import _digest, _shape, _neutral, _pack, _unpack
from .sc2_compiler_cache import _FRAME

_OPEN = b'<Element '
_CLOSE = b'</Element>'
_LIMIT = 96 << 20


def _image(metadata, raw):
    # Align compression to declaration boundaries so edits do not shift
    # every following compressed block.
    pieces = raw.split(_OPEN)
    sections = [_OPEN.join(pieces[i:i+8192]) for i in range(0, len(pieces), 8192)]
    return struct.pack('<I', len(metadata)) + metadata + _FRAME + _FRAME.join(
        zlib.compress(section, 1) for section in sections)


def _restore(data):
    result = bytearray()
    for frame in data.split(_FRAME):
        if result:
            result.extend(_OPEN)
        if len(result) >= _LIMIT:
            raise ValueError('oversize XML image')
        decoder = zlib.decompressobj()
        result.extend(decoder.decompress(frame, _LIMIT - len(result) + 1))
        if not decoder.eof or decoder.unused_data or len(result) > _LIMIT:
            raise ValueError('invalid XML image')
    return bytes(result)


def snapshot(doc, raw):
    if hasattr(doc, '_projection'):
        return doc._projection
    if (not (1 << 20) <= len(raw) <= _LIMIT or doc.duplicates
            or not raw.startswith(b'<?xml version="1.0" encoding="utf-8"?>')
            or b'<!' in raw or raw.count(b'<?') != 1 or b'xmlns' in raw
            or raw.count(_OPEN) != len(doc.elements) or raw.count(_CLOSE) != len(doc.elements)
            or len(doc.root.findall('Library')) != 1 or doc.root.find('Element') is not None
            or len(doc.root.find('Library').findall('Element')) != len(doc.elements)):
        return b''
    # Repeated child tag lists are interned for the ordered coverage inventory.
    tags = {}
    sequence = []
    for key, node in doc.elements.items():
        if key[1] in ('FunctionCall', 'Param'):
            names = tuple(child.tag for child in node)
            sequence.append(tags.setdefault(names, len(tags)))
    metadata = _pack([list(tags), sequence])
    return _image(metadata, raw)


class _Body:
    """Only used in the worker's element lookup table, never for XML writes."""
    def __init__(self, raw, tags):
        self.raw = raw
        self.tags = tags
        self.node = self.tail = None

    def _load(self):
        if self.node is None:
            self.node = ET.fromstring(self.raw)
            self.node.tail = self.tail
        return self.node

    def __getattr__(self, name):
        return getattr(self._load(), name)

    def __iter__(self):
        return iter(self._load())

    def __len__(self):
        return len(self._load())

    def __getitem__(self, key):
        return self._load()[key]


def features(doc):
    for element in doc.elements.values():
        if isinstance(element, _Body):
            yield from element.tags
        else:
            for child in element:
                yield child.tag


def _parse(doc, raw, previous, index, image):
    size, = struct.unpack_from('<I', image)
    end = 4 + size
    old = _restore(image[end + len(_FRAME):])
    if hashlib.sha256(old).hexdigest() != previous or len(raw) > _LIMIT:
        return
    pos = 0
    while pos < len(old) and old[pos:pos+65536] == raw[pos:pos+65536]:
        pos += 65536
    while pos < min(len(raw), len(old)) and old[pos] == raw[pos]:
        pos += 1
    start = old.rfind(_OPEN, 0, pos)
    stop = old.find(_CLOSE, start)
    new_stop = stop + len(raw) - len(old)
    if (start < 0 or stop < pos or new_stop < start or not raw.endswith(old[stop:])
            or old[:start] != raw[:start]):
        return
    before = old[start:stop+len(_CLOSE)]
    after = raw[start:new_stop+len(_CLOSE)]
    if (b'<!' in after or b'<?' in after or b'xmlns' in after
            or after.count(_OPEN) != 1 or after.count(_CLOSE) != 1):
        return
    left, right = ET.fromstring(before), ET.fromstring(after)
    kind = left.get('Type')
    if (right.tag != 'Element' or left.attrib != right.attrib
            or kind not in ('Trigger', 'FunctionCall') or right.find('.//Element') is not None):
        return
    # Preserve the original trailing text, including XML newline normalization.
    tail = re.match(rb'[ \t\r\n]*', old[stop+len(_CLOSE):]).group()
    left.tail = right.tail = tail.decode().replace('\r\n', '\n').replace('\r', '\n') or None
    prior, current = _shape(left), _shape(right)
    proof = _neutral(kind, current)
    if proof != _neutral(kind, prior):
        return
    token = _digest(prior) + proof
    offset = index.find(token, 32)
    if offset < 32 or offset % 32 or index.find(token, offset+1) >= 0:
        return

    tags, sequence = _unpack(image[4:end])
    pieces = raw.split(_OPEN)
    bodies = []
    changed = None
    for i in range(1, len(pieces)):
        part = pieces[i]
        if not part.startswith((b'Type="FunctionCall"', b'Type="Param"')):
            continue
        close = part.index(_CLOSE) + len(_CLOSE)
        if kind == 'FunctionCall' and _OPEN + part[:close] == after:
            changed = len(bodies)
            if tags[sequence[changed]] != [child.tag for child in right]:
                return
        bodies.append(_Body(_OPEN + part[:close], tags[sequence[len(bodies)]]))
        pieces[i] = part[:part.index(b'>')] + b'/>' + part[close:]
    if len(bodies) != len(sequence) or kind == 'FunctionCall' and changed is None:
        return
    root = ET.fromstring(_OPEN.join(pieces))
    library = root.find('Library')
    lib = library.get('Id', '')
    elements = {}
    deferred = iter(bodies)
    for node in library.findall('Element'):
        key = lib, node.get('Type', ''), node.get('Id', '')
        if key[1] in ('FunctionCall', 'Param'):
            body = next(deferred)
            body.tail = node.tail
            elements[key] = body
        else:
            elements[key] = node
    identity = (lib, kind, left.get('Id', ''))
    if identity not in elements:
        return
    metadata = _pack([tags, sequence])
    doc._projection = _image(metadata, raw)
    doc._local_change = previous, identity
    doc._coverage_index = index[:offset] + _digest(current) + index[offset+32:]
    doc.root, doc.elements = root, elements
    doc.duplicates, doc.libraries = [], {lib} if lib else set()
    standard = root.find('Standard')
    doc.standard = standard.get('Id', '') if standard is not None else ''
    if doc.standard:
        doc.libraries.add(doc.standard)
    return True


def reader(previous, index, image):
    def parse(doc, raw):
        if previous != doc.sha256:
            try:
                return _parse(doc, raw, previous, index, image)
            except (ValueError, TypeError, KeyError, AttributeError, IndexError, StopIteration,
                    RecursionError, ET.ParseError, zlib.error, struct.error):
                return False
    return parse
