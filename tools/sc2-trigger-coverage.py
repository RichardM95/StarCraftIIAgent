#!/usr/bin/env python3
"""Read-only offline Galaxy coverage for explicitly selected component targets."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from sc2_i18n import UIArgumentParser, run_cli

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
    args = parser.parse_args()
    from sc2_mcp.errors import SC2Error
    from sc2_mcp.trigger_pipeline import target_for
    from sc2_mcp.trigger_coverage import analyze, classify_error
    context = {key: str(getattr(args, key).resolve()) for key in
               ('mods_dir', 'campaigns_dir', 'official_cache', 'installation') if getattr(args, key) is not None}
    reports = []
    for path in args.target:
        try:
            report = analyze(target_for(path.resolve(), generation_context=context), check_static=args.check_static)
        except (SC2Error, OSError, ValueError) as exc:
            error = exc.as_dict() if isinstance(exc, SC2Error) else {
                'code': 'invalid_target' if isinstance(exc, ValueError) else 'input_unreadable',
                'message': str(exc)}
            report = {'complete': False, 'input_errors': [error],
                      'diagnostics': [{'category': classify_error(error), 'error': error}]}
        reports.append({'target': str(path.resolve()), 'report': report})
    result = {'schema': 1, 'read_only': True, 'targets': reports,
              'complete': all(item['report']['complete'] for item in reports)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result['complete'] else 1


if __name__ == '__main__':
    raise SystemExit(run_cli(main))
