#!/usr/bin/env python3
"""Read-only offline Galaxy coverage for explicitly selected component targets."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from sc2_i18n import UIArgumentParser, run_cli, tr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'integrations/sc2-editor-mcp/src'))


def main():
    parser = UIArgumentParser(description=__doc__)
    parser.add_argument('--target', type=Path, action='append', required=True,
                        help='Explicit component map/mod; repeat to scan a corpus')
    parser.add_argument('--mods-dir', type=Path, help='Active dependency Mods root')
    parser.add_argument('--campaigns-dir', type=Path, help='Active dependency Campaigns root')
    parser.add_argument('--official-cache', type=Path, help='Verified official dependency cache')
    parser.add_argument('--installation', type=Path, help='Project StarCraft II installation')
    parser.add_argument('--check-static', action='store_true', help='Check complete generated source in memory')
    parser.add_argument('--compact', action='store_true', help='Omit bulk inventories while retaining diagnostics')
    parser.add_argument('--no-service', action='store_true', help='Run without the resident compiler service')
    parser.add_argument('--stats', action='store_true', help='Print reuse statistics to stderr')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--incremental', action='store_true',
                      help='Reuse verified compiler results across runs with Windows DPAPI')
    mode.add_argument('--no-cache', action='store_true', help='Run the compiler without result reuse')
    args = parser.parse_args()
    if not (args.incremental or args.no_cache):
        return collect(args)
    if not args.check_static:
        parser.error('Compiler cache options require --check-static')
    if args.incremental:
        try:
            import win32crypt
        except ImportError:
            print(tr('Persistent compiler cache unavailable. Use the workspace Python environment on Windows.'), file=sys.stderr)
    previous = os.environ.get('SC2_COMPILER_CACHE')
    try:
        os.environ['SC2_COMPILER_CACHE'] = 'disk' if args.incremental else 'off'
        return collect(args)
    finally:
        if previous is None:
            os.environ.pop('SC2_COMPILER_CACHE', None)
        else:
            os.environ['SC2_COMPILER_CACHE'] = previous


def collect(args):
    context = {key: str(getattr(args, key).resolve()) for key in
               ('mods_dir', 'campaigns_dir', 'official_cache', 'installation') if getattr(args, key) is not None}
    reports = []
    for path in args.target:
        if (args.check_static and not args.no_service and not args.no_cache
                and os.environ.get('SC2_COMPILER_CACHE') != 'off'):
            from sc2_compiler_service import request
            reply = request(dict(op='coverage', path=str(path.resolve()), context=context, compact=args.compact,
                                 formatted=len(args.target) == 1 and not args.compact,
                                 binary_output=hasattr(sys.stdout, 'buffer') and not sys.stdout.isatty(),
                                 disk=os.environ.get('SC2_COMPILER_CACHE') == 'disk'))
            if reply is not None:
                if args.stats:
                    print(json.dumps(reply['stats']), file=sys.stderr)
                if 'rendered' in reply:
                    payload = reply['rendered']
                    if isinstance(payload, bytes):
                        sys.stdout.buffer.write(payload)
                        sys.stdout.buffer.write(os.linesep.encode())
                    else:
                        print(payload)
                    return 0
                reports.append({'target': str(path.resolve()), 'report': reply['report']})
                continue
        if args.stats:
            print(json.dumps({'service': False}), file=sys.stderr)
        from sc2_mcp.errors import SC2Error
        from sc2_mcp.trigger_pipeline import target_for
        from sc2_mcp.trigger_coverage import analyze, classify_error, compact
        try:
            report = analyze(target_for(path.resolve(), generation_context=context), check_static=args.check_static)
        except (SC2Error, OSError, ValueError) as exc:
            error = exc.as_dict() if isinstance(exc, SC2Error) else {
                'code': 'invalid_target' if isinstance(exc, ValueError) else 'input_unreadable',
                'message': str(exc)}
            report = {'complete': False, 'input_errors': [error],
                      'diagnostics': [{'category': classify_error(error), 'error': error}]}
        reports.append({'target': str(path.resolve()), 'report': compact(report) if args.compact else report})
    result = {'schema': 1, 'read_only': True, 'targets': reports,
              'complete': all(item['report']['complete'] for item in reports)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(run_cli(main))
