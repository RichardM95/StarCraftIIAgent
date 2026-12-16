"""Catalog reference closure starting from one unit.

Why: dependency conflicts can run into tens of thousands, while only the tiny part
**reachable from the target unit** matters to us.

## Which attributes count as references
**No hand-written allow list** (that would be guessing). It is learned from the
data: for every attribute name, count how many of its values are catalog ids that
exist. A high hit rate marks a reference attribute. That way it holds for any mod at
hand, without having to remember SC2's field names.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from devkit import DevkitError
from devkit import catalog

REF_HIT_RATE = 0.6
REF_MIN_SAMPLES = 5

# `char::is_ascii_whitespace` (no vertical tab, matching Rust).
_ASCII_WHITESPACE = ' \t\n\x0c\r'


@dataclass
class Defined:
    """What one mod defines, plus the reference attributes learned from it."""

    #: id -> [kind (joined by '+' when the id lives in several tables), file, refs]
    by_id: dict = field(default_factory=dict)
    #: Attribute names that count as references (sorted where order matters).
    ref_attrs: set = field(default_factory=set)


def bodies(root):
    """(kind, id, file, element body) for every catalog row under `root`."""
    out = []
    for file in catalog.xml_files(root):
        try:
            text = file.read_bytes().decode('utf-8')
        except (OSError, UnicodeDecodeError):
            text = ''
        try:
            entries = catalog.entries_in(file)
        except DevkitError:
            entries = []
        for entry in entries:
            # Cannot just look for `<{kind} id="{id}"`: that requires id to be the
            # **first** attribute, and the kit has 92 rows written as
            # `<CAbilMorph default="1" id="SIBuildingUproot">` - all skipped, so their
            # outgoing references stay invisible to the chain.
            # Instead: find `id="{id}"` first, then scan back for the enclosing `<`.
            # The same id exists in several tables (`ZeratulZealot` is both CUnit and
            # CActorUnit), so **try every candidate** and keep the one whose table name
            # matches - taking only the first would skip both tables.
            needle = f'id="{entry.id}"'
            want = f'<{entry.kind}'
            found = None
            start = 0
            while True:
                hit = text.find(needle, start)
                if hit < 0:
                    break
                open_at = text.rfind('<', 0, hit)
                if open_at >= 0 and text.startswith(want, open_at):
                    found = open_at
                    break
                start = hit + len(needle)
            if found is None:
                continue
            tail = text[found:]
            close = f'</{entry.kind}>'
            end = tail.find(close)
            body = tail[:end] if end >= 0 else tail[:min(4000, len(tail))]
            out.append((entry.kind, entry.id, file, body))
    return out


def attrs_in(body):
    """Only **real attributes**: the name must follow the tag name (after whitespace).

    Learned the hard way: without separating tag names from attribute names,
    `<AbilArray Link="stop"/>` gets recorded as `(AbilArray, "stop")`, so **every tag
    carrying an id** counts as a hit and 328 bogus reference attributes are learned -
    which is as good as learning nothing.
    """
    chars = body
    out = []
    at = 0
    length = len(chars)
    while at < length:
        if (chars[at] not in _ASCII_WHITESPACE or at + 1 >= length
                or not chars[at + 1].isascii() or not chars[at + 1].isalpha()):
            at += 1
            continue
        at += 1
        start = at
        while at < length and ((chars[at].isascii() and chars[at].isalnum()) or chars[at] == '_'):
            at += 1
        name = chars[start:at]
        while at < length and chars[at] != '"':
            at += 1
        if at >= length:
            break
        value_start = at + 1
        end = value_start
        while end < length and chars[end] != '"':
            end += 1
        out.append((name, chars[value_start:end]))
        at = end + 1
    return out


def scan(root):
    """Learn the reference attributes and the per-id reference graph of one tree."""
    rows = bodies(root)
    ids = {row[1] for row in rows}
    hit = {}
    for _kind, _id, _file, body in rows:
        for name, value in attrs_in(body):
            # Rust measures bytes here; keep the same limit for non-ASCII values.
            if not value or len(value.encode('utf-8')) >= 64:
                continue
            hits, total = hit.get(name, (0, 0))
            total += 1
            if value in ids:
                hits += 1
            hit[name] = (hits, total)
    ref_attrs = {name for name, (hits, total) in hit.items()
                 if total >= REF_MIN_SAMPLES and hits / total >= REF_HIT_RATE}

    # **Merge by id, never overwrite**: the same id exists in several tables
    # (`ZeratulZealot` is both `CUnit` and `CActorUnit`). Inserting on the id alone
    # let the later row replace the earlier one, so starting from the unit reached
    # only the unit chain and the **actor chain was lost entirely** - and the model
    # lives in the actor chain.
    by_id = {}
    for kind, ident, file, body in rows:
        refs = set()
        for name, value in attrs_in(body):
            if name not in ref_attrs:
                continue
            token = value.split(',')[0].strip()
            if token in ids and token != ident:
                refs.add(token)
        existing = by_id.get(ident)
        if existing is None:
            by_id[ident] = [kind, file, refs]
        else:
            if kind not in existing[0].split('+'):
                existing[0] = f'{existing[0]}+{kind}'
            existing[2] |= refs
    return Defined(by_id=by_id, ref_attrs=ref_attrs)


def reachable(defined, starts):
    """Ids reachable from `starts` inside `defined`, returned in sorted order."""
    seen = set()
    queue = deque(starts)
    while queue:
        ident = queue.popleft()
        if ident in seen:
            continue
        seen.add(ident)
        node = defined.by_id.get(ident)
        if node is None:
            continue
        for ref in sorted(node[2]):
            if ref in defined.by_id and ref not in seen:
                queue.append(ref)
    return sorted(seen)
