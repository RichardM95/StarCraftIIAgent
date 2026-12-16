"""A minimal MPQ v1 packer: turn an exploded map directory into a single `.SC2Map`.

Why v1: real maps come in both flavours - `EditorTest.SC2Map` is v1 (32 byte header),
`Enslavers Redux...SC2Map` is v3 (208 byte header) - and the engine reads both, so the
simple one is written.

Only **uncompressed** (STORED) data is supported. Maps already contain PNG/JPG/TGA
resources, so another compression layer buys almost nothing. `read_entries` can read
back what this module writes; `mpyq` is what provides independent verification.
"""
from __future__ import annotations

import os
from pathlib import Path
import struct

from devkit import DevkitError
from sc2_i18n import tr

SECTOR_SIZE_SHIFT = 3  # 512 byte sectors
FLAG_EXISTS = 0x80000000
FLAG_SINGLE_UNIT = 0x01000000

_U32 = 0xFFFFFFFF


def crypt_table():
    """The MPQ encryption table (0x500 entries), generated the standard way."""
    table = [0] * 0x500
    seed = 0x00100001
    for index in range(0x100):
        for step in range(0, 0x500, 0x100):
            seed = (seed * 125 + 3) % 0x2AAAAB
            high = (seed & 0xFFFF) << 16
            seed = (seed * 125 + 3) % 0x2AAAAB
            low = seed & 0xFFFF
            table[index + step] = high | low
    return table


def hash_string(name, kind, table):
    """The MPQ name hash. `kind` is 0/1/2 (3 for table names)."""
    seed1 = 0x7FED7FED
    seed2 = 0xEEEEEEEE
    # Normalisation: forward slashes become backslashes, and everything is uppercased.
    normalized = name.replace('/', '\\').upper()
    for byte in normalized.encode('utf-8'):
        seed1 = table[(kind << 8) + byte] ^ ((seed1 + seed2) & _U32)
        seed2 = (byte + seed1 + seed2 + (seed2 << 5) + 3) & _U32
    return seed1


def _next_seed1(seed1):
    """The seed1 advance step shared by both passes."""
    inverted = ((~seed1) & _U32) << 0x15
    return ((inverted & _U32) + 0x11111111) & _U32 | (seed1 >> 0x0B)


def encrypt_table(data, key, table):
    """Encrypt the two MPQ tables.

    Both tables **are stored encrypted** - that is a format requirement, not optional.

    Encryption and decryption are **not** the same operation: the seed must be advanced
    with the **plaintext**, and when encrypting the plaintext is the input.

    The keys are the table names hashed with the TABLE type: `(hash table)` /
    `(block table)`.
    """
    seed1 = key
    seed2 = 0xEEEEEEEE
    out = bytearray(data)
    for offset in range(0, len(out) - len(out) % 4, 4):
        seed2 = (seed2 + table[0x400 + (seed1 & 0xFF)]) & _U32
        # plaintext = input, ciphertext = output. **The seed must be advanced with the
        # plaintext** - when decrypting the "plaintext" happens to be the output, when
        # encrypting it is the input, which is exactly why the two cannot share one pass.
        plain = int.from_bytes(out[offset:offset + 4], 'little')
        cipher = plain ^ ((seed1 + seed2) & _U32)
        out[offset:offset + 4] = cipher.to_bytes(4, 'little')
        seed1 = _next_seed1(seed1)
        seed2 = (plain + seed2 + (seed2 << 5) + 3) & _U32
    return bytes(out)


def decrypt_table(data, key, table):
    """Decrypt a table; only the seed update differs: it uses the **recovered** plaintext."""
    seed1 = key
    seed2 = 0xEEEEEEEE
    out = bytearray(data)
    for offset in range(0, len(out) - len(out) % 4, 4):
        seed2 = (seed2 + table[0x400 + (seed1 & 0xFF)]) & _U32
        cipher = int.from_bytes(out[offset:offset + 4], 'little')
        plain = cipher ^ ((seed1 + seed2) & _U32)
        out[offset:offset + 4] = plain.to_bytes(4, 'little')
        seed1 = _next_seed1(seed1)
        seed2 = (plain + seed2 + (seed2 << 5) + 3) & _U32
    return bytes(out)


def _u32at(buf, offset):
    return int.from_bytes(buf[offset:offset + 4], 'little')


def read_entries(path):
    """Read every file back out of a single-file MPQ (`pack`'s product).

    Only the shape this tool writes: v1 header, a `(listfile)`, STORED and unencrypted
    entries. Without it, a packed artefact could only be checked indirectly ("verify the
    directory before packing, then compare sizes").
    """
    path = Path(path)
    try:
        buf = path.read_bytes()
    except OSError as exc:
        raise DevkitError(tr('Cannot read {p0}', p0=path)) from exc
    if len(buf) < 32 or buf[:4] != b'MPQ\x1a':
        raise DevkitError(tr('Not an MPQ file (bad magic)'))
    hash_off, block_off = _u32at(buf, 16), _u32at(buf, 20)
    hash_count, block_count = _u32at(buf, 24), _u32at(buf, 28)
    table = crypt_table()
    if hash_off + hash_count * 16 > len(buf) or block_off + block_count * 16 > len(buf):
        raise DevkitError(tr('Table out of bounds, the file is probably corrupt'))
    hash_table = decrypt_table(buf[hash_off:hash_off + hash_count * 16],
                               hash_string('(hash table)', 3, table), table)
    block_table = decrypt_table(buf[block_off:block_off + block_count * 16],
                                hash_string('(block table)', 3, table), table)

    def find(name):
        hash_a = hash_string(name, 1, table)
        hash_b = hash_string(name, 2, table)
        slot = hash_string(name, 0, table) % hash_count
        for _ in range(hash_count):
            entry = hash_table[slot * 16:slot * 16 + 16]
            index = _u32at(entry, 12)
            if index == _U32:
                return None
            if _u32at(entry, 0) == hash_a and _u32at(entry, 4) == hash_b:
                if index * 16 + 16 > len(block_table):
                    raise DevkitError(tr('Block table index out of range, the file is '
                                         'probably corrupt'))
                block = block_table[index * 16:index * 16 + 16]
                offset = _u32at(block, 0)
                size = _u32at(block, 8)
                return (offset, size) if offset + size <= len(buf) else None
            slot = (slot + 1) % hash_count
        return None

    found = find('(listfile)')
    if found is None:
        raise DevkitError(tr('No (listfile), the contents cannot be listed'))
    offset, size = found
    listing = buf[offset:offset + size].decode('utf-8', errors='replace')
    out = []
    for name in (line.strip() for line in listing.splitlines()):
        if not name:
            continue
        located = find(name)
        if located is None:
            raise DevkitError(tr('(listfile) lists {p0} but the hash table has no such '
                                 'entry', p0=name))
        start, length = located
        out.append((name, buf[start:start + length]))
    return out


def collect(root):
    """Every file under `root`, keyed by a **backslash** relative path (the MPQ spelling)."""
    root = Path(root)
    out = []
    stack = [root]
    while stack:
        directory = stack.pop()
        try:
            entries = list(os.scandir(directory))
        except OSError as exc:
            raise DevkitError(tr('Cannot read {p0}', p0=directory)) from exc
        for entry in entries:
            path = Path(entry.path)
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    stack.append(path)
                else:
                    relative = str(path.relative_to(root)).replace('/', '\\')
                    out.append((relative, path))
            except OSError as exc:
                raise DevkitError(tr('Cannot read {p0}', p0=path)) from exc
    out.sort(key=lambda item: item[0])
    return out


def build(files):
    """Pack into MPQ v1 and return the whole archive."""
    if not files:
        raise DevkitError(tr('Nothing to pack'))
    table = crypt_table()

    # Hash table size is a power of two and at least twice the file count - leave room
    # for holes so linear probing terminates.
    hash_entries = 4
    while hash_entries < len(files) * 2:
        hash_entries *= 2
    block_entries = len(files)

    # File data starts right after the 32 byte header.
    data = bytearray()
    blocks = []
    hash_table = [(0, 0, 0, 0, _U32)] * hash_entries

    for index, (name, body) in enumerate(files):
        offset = 32 + len(data)
        data += body
        blocks.append((offset, len(body), len(body), FLAG_EXISTS | FLAG_SINGLE_UNIT))

        # MPQ type indexes: 0 = slot, 1 = HASH_A, 2 = HASH_B.
        hash_a = hash_string(name, 1, table)
        hash_b = hash_string(name, 2, table)
        slot = hash_string(name, 0, table) % hash_entries
        while True:
            if hash_table[slot][4] == _U32:
                hash_table[slot] = (hash_a, hash_b, 0, 0, index)
                break
            slot = (slot + 1) % hash_entries

    hash_off = 32 + len(data)

    hash_bytes = b''.join(struct.pack('<IIHHI', a, b, locale, platform, index)
                          for a, b, locale, platform, index in hash_table)
    hash_key = hash_string('(hash table)', 3, table)
    data += encrypt_table(hash_bytes, hash_key, table)

    block_off = hash_off + hash_entries * 16
    block_bytes = b''.join(struct.pack('<IIII', offset, csize, size, flags)
                           for offset, csize, size, flags in blocks)
    block_key = hash_string('(block table)', 3, table)
    data += encrypt_table(block_bytes, block_key, table)

    archive_size = 32 + len(data)
    header = b'MPQ\x1a'
    header += struct.pack('<I', 32)
    header += struct.pack('<I', archive_size)
    header += struct.pack('<H', 0)  # format_version 0 = v1
    header += struct.pack('<H', SECTOR_SIZE_SHIFT)
    header += struct.pack('<I', hash_off)
    header += struct.pack('<I', block_off)
    header += struct.pack('<I', hash_entries)
    header += struct.pack('<I', block_entries)
    return header + bytes(data)


def pack_dir(root):
    """Pack a directory. An extra `(listfile)` is written, most readers need it."""
    files = []
    for relative, path in collect(root):
        try:
            files.append((relative, path.read_bytes()))
        except OSError as exc:
            raise DevkitError(tr('Cannot read {p0}', p0=path)) from exc
    listing = '\r\n'.join(name for name, _body in files)
    files.append(('(listfile)', listing.encode('utf-8')))
    return build(files)
