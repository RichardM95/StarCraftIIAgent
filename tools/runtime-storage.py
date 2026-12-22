#!/usr/bin/env python3
"""Manage disposable SC2 tasks. Historical directories are inventory-only."""
import json
import zipfile
from pathlib import Path

from sc2_i18n import UIArgumentParser, run_cli
from sc2_integration_runtime import WORKSPACE
from runtime_inventory import inventory
from runtime_storage import PURPOSES, Store


def main():
    parser = UIArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    usage = sub.add_parser('usage', help='Scan historical and managed trees without deleting anything')
    usage.add_argument('--inventory', action='store_true', help='Include per-directory sizes and sources')
    sub.add_parser('list')
    audit_parser = sub.add_parser('audit', help='Review historical sizes and old bytecode')
    audit_parser.add_argument('--compare', action='store_true')
    start = sub.add_parser('start')
    start.add_argument('name')
    start.add_argument('--purpose', choices=PURPOSES, required=True)
    start.add_argument('--source', type=Path, help='Defaults to the configured primary project')
    for name in ('pin', 'unpin', 'finish'):
        action = sub.add_parser(name)
        action.add_argument('id')
        if name == 'finish':
            action.add_argument('--failed', action='store_true')
    sub.add_parser('pin-review')
    for name in ('archive-pin', 'archive-unpin'):
        action = sub.add_parser(name)
        action.add_argument('key')
    for name in ('pin', 'archive-pin'):
        action = sub.choices[name]
        action.add_argument('--reason')
        action.add_argument('--reference', action='append', default=[])
    sub.add_parser('heartbeat').add_argument('id')
    release = sub.add_parser('release', help='Allow verified retirement after inactivity')
    release.add_argument('id')
    release.add_argument('--confirm-inactive', action='store_true', required=True)
    for name in ('archive', 'retire'):
        action = sub.add_parser(name)
        action.add_argument('id')
        action.add_argument('--apply', action='store_true')
        if name == 'retire':
            action.add_argument('--confirm-inactive', action='store_true')
    archives = sub.add_parser('archives')
    archives.add_argument('--verify', action='store_true')
    archives.add_argument('--library', type=Path)
    sub.add_parser('archive-compact').add_argument('destination', type=Path)
    for action in ('restore', 'archive-export'):
        transfer = sub.add_parser(action)
        transfer.add_argument('key')
        transfer.add_argument('destination', type=Path)
        if action == 'restore':
            transfer.add_argument('--backup', type=Path)
            transfer.add_argument('--library', type=Path)
    purge = sub.add_parser('archive-cleanup')
    purge.add_argument('key')
    purge.add_argument('--backup', type=Path)
    purge.add_argument('--confirm-unused', action='store_true')
    mode = purge.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true')
    mode.add_argument('--dry-run', action='store_true')
    cleanup = sub.add_parser('cleanup')
    cleanup.add_argument('--manifest', type=Path)
    mode = cleanup.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true')
    mode.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    try:
        store = Store()
        if args.command in ('pin-review', 'archive-pin', 'archive-unpin', 'archives', 'restore', 'archive-export', 'archive-cleanup', 'archive-compact'):
            import runtime_archives as catalog
            from sc2_paths import project_identity_path, load_project_config
            project = project_identity_path(WORKSPACE, load_project_config(WORKSPACE))
            if not project:
                raise ValueError('Select a project')
            if args.command == 'pin-review':
                from runtime_pins import review_locked
                with store.lock():
                    result = review_locked(store, project, store.records())
            elif args.command in ('archive-pin', 'archive-unpin'):
                from runtime_pins import archive_pin
                result = archive_pin(store, project, args.key, args.command == 'archive-pin',
                                     getattr(args, 'reason', None), getattr(args, 'reference', []))
            elif args.command == 'archives':
                result = catalog.inventory(store, project, verify=args.verify, library=args.library)
            elif args.command == 'archive-compact':
                from runtime_file_store import compact
                result = compact(store, project, args.destination)
            elif args.command == 'restore':
                result = catalog.restore(store, project, args.key, args.destination, args.backup, args.library)
            elif args.command == 'archive-export':
                result = catalog.export(store, project, args.key, args.destination)
            else:
                result = catalog.cleanup(store, project, args.key, args.backup, args.apply, args.confirm_unused)
        elif args.command == 'usage':
            records = store.records()
            result = inventory(WORKSPACE, {Path(r['path']) for r in records.values()})
            result['managed'] = store.usage(records, result['rows'])
            if not args.inventory:
                del result['rows']
        elif args.command == 'start':
            if args.source and (not args.source.is_dir() or args.source.suffix.lower() not in ('.sc2mod', '.sc2map')):
                raise ValueError('Expected a Components .SC2Mod or .SC2Map directory')
            result = store.start(args.name, args.purpose, args.source)
        elif args.command == 'release':
            from runtime_idle import release
            result = release(store, args.id)
        elif args.command == 'heartbeat':
            from runtime_idle import heartbeat
            result = heartbeat(store, args.id)
        elif args.command in ('archive', 'retire'):
            from runtime_idle import archive_task
            if args.command == 'retire' and args.apply and not args.confirm_inactive:
                parser.error('retire --apply requires --confirm-inactive')
            result = archive_task(store, args.id, retire=args.command == 'retire', apply=args.apply)
        elif args.command == 'finish':
            result = store.finish(args.id, args.failed)
        elif args.command in ('pin', 'unpin'):
            result = store.pin(args.id, args.command == 'pin', getattr(args, 'reason', None),
                               getattr(args, 'reference', []))
        elif args.command == 'audit':
            from runtime_audit import audit
            result = audit(WORKSPACE, store, args.compare)
        elif args.command == 'cleanup' and args.manifest:
            from runtime_audit import cleanup as clean_manifest
            result = clean_manifest(WORKSPACE, args.manifest, args.apply)
        elif args.command == 'cleanup' and args.apply:
            result = store.cleanup()
        else:
            result = store.review()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return int(args.command in ('archives', 'pin-review') and bool(result['errors']))
    except (KeyError, OSError, ValueError, zipfile.BadZipFile) as exc:
        print(json.dumps({'error': str(exc)}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(run_cli(main))
