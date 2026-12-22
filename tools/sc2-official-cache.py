#!/usr/bin/env python3
"""Probe local CASC or preview/publish an official dependency snapshot."""
import argparse
from contextlib import nullcontext
import hashlib
import json
import os
import sys
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from sc2_casc import CascProcess, native_dll
from sc2_official import identity, default_cache, probe, publish_snapshot
from sc2_cache_sync import collect
from sc2_integration_runtime import process_lock
from sc2_paths import load_project_config, resolve_configured_path, find_project_mods
from sc2_dependencies import resolve_dependency_root

from sc2_i18n import UIArgumentParser, run_cli

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None):
    p = UIArgumentParser(description=__doc__)
    p.add_argument('command', choices=('probe', 'sync', 'extract'))
    p.add_argument('--asset', help='Exact CASC virtual path (extract only)')
    p.add_argument('--output', type=Path, help='New local file outside the installation (extract only)')
    p.add_argument('--sc2-install-dir', type=Path)
    p.add_argument('--casc-dll', type=Path, help='Override the bundled native x64 CascLib.dll')
    p.add_argument('--target', type=Path, action='append')
    p.add_argument('--mods-dir')
    p.add_argument('--official-cache', type=Path)
    p.add_argument('--timeout', type=int, default=60)
    p.add_argument('--apply', action='store_true')
    p.add_argument('--allow-partial', action='store_true', help='Extract/publish an explicitly incomplete research cache; never certifies loading')
    args = p.parse_args(argv)
    try:
        config = load_project_config(ROOT)
        install = args.sc2_install_dir
        if install is None:
            value = config.get('paths', {}).get('sc2_install_dir')
            if not value:
                raise ValueError('Pass --sc2-install-dir or configure an installation')
            install = resolve_configured_path(ROOT, value)
        install = install.resolve()
        if (args.apply or args.allow_partial) and args.command != 'sync':
            raise ValueError('--apply and --allow-partial are only supported by sync')
        if args.command == 'extract':
            if not args.asset or not args.output or args.official_cache or args.target or args.mods_dir:
                raise ValueError('extract requires --asset and --output, without cache or target options')
            asset = args.asset.replace('\\', '/')
            if not asset.isascii() or ':' in asset or '\x00' in asset or any(
                    part in ('', '.', '..') for part in asset.split('/')):
                raise ValueError('Expected a relative CASC path')
            destination = args.output.resolve()
            if destination.is_relative_to(install) or args.output.is_symlink() or destination.exists():
                raise ValueError('Use a new output file outside the game installation')
        elif args.asset is not None or args.output is not None:
            raise ValueError('--asset and --output require extract')
        args.casc_dll = native_dll(args.casc_dll)
        result = probe(install, args.casc_dll, args.timeout)
        if result['status'] != 'read_verified' or args.command == 'probe':
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return int(result['status'] != 'read_verified')
        if args.command == 'extract':
            with CascProcess(args.casc_dll, install, result['encoding'], args.timeout) as reader:
                data = reader.read(asset)
            if data is None:
                raise ValueError('Asset unavailable in local CASC: ' + asset)
            if identity(install) != result['identity']:
                raise ValueError('Active SC2 build changed during extraction')
            with destination.open('xb') as stream:
                stream.write(data)
            print(json.dumps({'status': 'extracted', 'asset': asset, 'output': str(destination),
                              'identity': result['identity'], 'dll_sha256': result['dll_sha256'],
                              'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}, ensure_ascii=False))
            return 0
        targets = []
        for item in args.target or [None]:
            found = find_project_mods(ROOT, str(item) if item else None, config=config)
            if not found:
                raise ValueError('Missing project target: ' + str(item))
            targets.extend(found)
        targets = list(dict.fromkeys(targets))
        for target in targets:
            local = next((p for p in target.parents if (p / '.build.info').is_file()), None)
            if local and local != install:
                raise ValueError('Target belongs to a different installation: ' + str(target))
        override = args.mods_dir
        if not override and targets[0].is_relative_to(install / 'Maps'):
            override = str(install / 'Mods')
        mods = resolve_dependency_root(ROOT, targets[0], config, override)
        if mods.parent.resolve() != install:
            raise ValueError('Dependency installation differs from --sc2-install-dir')
        destination = args.official_cache or default_cache(install)
        if destination.resolve() != Path(os.path.abspath(destination)):
            raise ValueError('Refusing a redirected official cache')
        destination = destination.resolve()
        if any(destination.is_relative_to(p) or p.is_relative_to(destination) for p in (ROOT, install)):
            raise ValueError('Official cache must be outside the suite and game installation')
        from sc2_publication import confined
        lock = confined(destination.with_name('.' + destination.name + '.sync.lock'), destination.parent)
        with process_lock(lock, timeout=120) if args.apply else nullcontext():
            with CascProcess(args.casc_dll.resolve(), install, result['encoding'], args.timeout) as reader:
                contents, files, sync = collect(reader, targets, mods, destination, result['identity'],
                                               args.casc_dll, allow_partial=args.allow_partial)
            if not args.official_cache and contents['status'] == 'partial' and args.allow_partial:
                destination = destination.with_name(destination.name + '-partial')
            summary = {**contents, 'identity': result['identity'], 'destination': str(destination),
                       'probe': result, 'files': len(files), 'bytes': sum(map(len, files.values())),
                       'applied': False, 'sync': sync}
            if args.apply and contents['problems'] and not args.allow_partial:
                summary['apply_blocked'] = 'Incomplete metadata; previous cache preserved'
            elif args.apply and not sync['unchanged']:
                publish_snapshot(destination, result['identity'], args.casc_dll, contents, files,
                                 allow_partial=args.allow_partial)
                summary['applied'] = True
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return int(bool(contents['problems']))
    except (OSError, ValueError, KeyError, TypeError, ET.ParseError, struct.error, RuntimeError) as exc:
        print(json.dumps({'status': 'failed', 'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    sys.exit(run_cli(main))
