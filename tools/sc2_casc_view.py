"""Temporary local SC2 CASC view for hosts where CascLib cannot open the installation.

Only Python opens installation files (rb). Keep archive offsets intact so the
pinned native library still resolves paths, decompresses and verifies payloads.
"""
import ctypes as C
import hashlib
from pathlib import Path
import re
import shutil


def locate(index, key):
    # SC2 local v7: 9-byte EKey prefix, big-endian archive/offset, LE length.
    if len(key) != 16 or len(index) < 40 or index[8:10] != b'\x07\0' or index[12:16] != bytes((4, 5, 9, 30)):
        raise ValueError('Unsupported SC2 CASC index layout')
    end = 40 + int.from_bytes(index[32:36], 'little')
    if end > len(index) or (end - 40) % 18:
        raise ValueError('Invalid SC2 CASC index length')
    start = 40
    while True:
        i = index.find(key[:9], start, end)
        if i < 0:
            return None
        if (i - 40) % 18 == 0:
            location = int.from_bytes(index[i+9:i+14], 'big')
            return (*divmod(location, 1 << 30), int.from_bytes(index[i+14:i+18], 'little'))
        start = i + 1


def sparse(stream):
    import msvcrt
    handle = C.c_void_p(msvcrt.get_osfhandle(stream.fileno()))
    if not C.windll.kernel32.DeviceIoControl(handle, 0x900C4, None, 0, None, 0,
                                             C.byref(C.c_uint32()), None):
        raise C.WinError()


class LocalView:
    def __init__(self, install, folder, dll, decode):
        from sc2_official import identity
        install = Path(install)
        self.source = install / 'SC2Data' / 'data'
        self.data = folder / 'SC2Data' / 'data'
        self.data.mkdir(parents=True)
        self.staged = set()
        shutil.copyfile(install / '.build.info', folder / '.build.info')
        build = identity(install)['build_key']
        config = folder / 'SC2Data' / 'config'
        for src in (install / 'SC2Data' / 'config').glob('*/*/*'):
            if re.fullmatch(r'[a-fA-F0-9]{32}', src.name) and src.is_file():
                dest = config / src.name[:2] / src.name[2:4] / src.name
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dest)
        self.indices = []
        for src in sorted(self.source.glob('*.idx'), reverse=True):
            if re.fullmatch(r'[a-fA-F0-9]{10}\.idx', src.name):
                raw = src.read_bytes()
                (self.data / src.name).write_bytes(raw)
                self.indices.append(raw)
        raw = (config / build[:2] / build[2:4] / build).read_text('ascii')
        keys = dict(re.findall(r'^([a-z]+) = ([a-f0-9 ]+)$', raw, re.M))
        for field in ('download', 'install'):
            if field in keys and len(keys[field].split()) == 2:
                self.stage(bytes.fromhex(keys[field].split()[1]), optional=True)
        ckey, ekey = map(bytes.fromhex, keys['encoding'].split())
        encoded = self.stage(ekey)
        # CascOpenLocalFile takes BLTE without the archive record header.
        file = folder / 'encoding.blte'
        file.write_bytes(encoded[30:])
        handle = C.c_void_p()
        opener = dll.CascOpenLocalFile
        opener.argtypes = [C.c_char_p, C.c_uint32, C.POINTER(C.c_void_p)]
        opener.restype = C.c_bool
        if not opener(str(file).encode('mbcs'), 0, C.byref(handle)):
            raise C.WinError(C.get_last_error())
        table = decode(handle, 'ENCODING')
        file.unlink()
        if not table or hashlib.md5(table).digest() != ckey:
            raise ValueError('Invalid SC2 encoding table')
        root = bytes.fromhex(keys['root'].split()[0])
        pos = table.find(root)
        if len(root) != 16 or pos < 0 or pos + 32 > len(table):
            raise ValueError('Missing SC2 root key')
        self.stage(table[pos+16:pos+32])
        if (folder / '.build.info').read_bytes() != (install / '.build.info').read_bytes():
            raise ValueError('SC2 installation changed while opening')

    def stage(self, key, optional=False):
        if key in self.staged:
            return
        for index in self.indices:
            record = locate(index, key)
            if record is None:
                continue
            number, offset, length = record
            name = f'data.{number:03d}'
            if not 34 <= length <= 128 * 1024 * 1024:
                raise ValueError('Invalid SC2 archive record size')
            with (self.source / name).open('rb') as source:
                source.seek(offset)
                data = source.read(length)
            if len(data) != length or data[30:34] != b'BLTE' or data[7:16][::-1] != key[:9]:
                raise ValueError('Invalid SC2 archive record')
            target = self.data / name
            exists = target.exists()
            with target.open('r+b' if exists else 'x+b') as stream:
                if not exists:
                    sparse(stream)
                stream.seek(offset)
                stream.write(data)
            self.staged.add(key)
            return data
        if not optional:
            raise ValueError('SC2 archive key unavailable: ' + key.hex())
