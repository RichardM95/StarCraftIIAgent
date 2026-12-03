"""Project-bound dependency locations and reproducible generator identity."""
import hashlib
import json
from pathlib import Path

from .errors import SC2Error
from .storage import guard_absolute_path

FIELDS = {'mods_dir', 'campaigns_dir', 'official_cache', 'installation'}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def normalize_context(value):
    if not isinstance(value, dict) or set(value) - FIELDS:
        raise SC2Error('generation_context_invalid', 'generation_context contains unknown fields', fields=sorted(FIELDS))
    result = {}
    for key, raw in value.items():
        if not isinstance(raw, str) or not raw.strip() or not Path(raw).is_absolute():
            raise SC2Error('generation_context_invalid', 'context paths must be nonempty absolute paths', field=key)
        path = guard_absolute_path(Path(raw)).resolve()
        if not path.is_dir():
            raise SC2Error('generation_context_missing', 'context directory does not exist', field=key, path=str(path))
        result[key] = str(path)
    return result


def resolve_context(root, mods_dir=None, *, record=None, overrides=None, config=None):
    from .agent_bridge import root as workspace
    from sc2_paths import load_project_config, resolve_configured_path
    root = Path(root).resolve()
    record = record or {}
    explicit = dict(overrides or {})
    if mods_dir is not None:
        explicit['mods_dir'] = str(Path(mods_dir).resolve())
    chosen = {**record.get('generation_context', {}), **explicit}
    if chosen.get('installation') and (Path(chosen['installation'])/'Mods').is_dir():
        chosen.setdefault('mods_dir', str(Path(chosen['installation'])/'Mods'))
    origin = Path(record['source']).resolve() if record.get('archive_source') and record.get('source') else root
    if chosen.get('mods_dir') and Path(chosen['mods_dir']).name.casefold() == 'mods':
        chosen.setdefault('installation', str(Path(chosen['mods_dir']).parent))
    # Only standard target layouts establish an installation automatically.
    layout = next((p.parent for p in origin.parents
                   if p.name.casefold() in {'mods', 'maps', 'campaigns'} and (p.parent/'Mods').is_dir()), None)
    if layout:
        chosen.setdefault('mods_dir', str(layout/'Mods'))
        chosen.setdefault('installation', str(layout))
    if config is None:
        try:
            config = load_project_config(workspace)
        except (FileNotFoundError, ValueError):
            config = {}
    paths = config.get('paths', {})
    project = config.get('project', {})
    legacy_mods = resolve_configured_path(workspace, paths['mods_dir']) if paths.get('mods_dir') else None
    source = project.get('source_mod')
    primary = project.get('primary_mod')
    configured_target = (resolve_configured_path(workspace, source) if source else
                         legacy_mods/primary if legacy_mods is not None and primary else None)
    matches = (configured_target is not None and origin == configured_target.resolve()) or (
        legacy_mods is not None and origin.is_relative_to(legacy_mods.resolve()))
    if matches:
        if legacy_mods is not None:
            chosen.setdefault('mods_dir', str(legacy_mods))
        if paths.get('sc2_install_dir'):
            chosen.setdefault('installation', str(resolve_configured_path(workspace, paths['sc2_install_dir'])))
    if 'mods_dir' not in chosen:
        raise SC2Error('generation_context_missing', 'Cannot determine Mods directory for target; supply generation_context.mods_dir',
                       target=str(root), missing=['mods_dir'], search_roots=record.get('search_roots', []))
    # An explicit Mods directory is also sufficient for a standalone copy.
    mods = Path(chosen['mods_dir'])
    if mods.name.casefold() == 'mods':
        chosen.setdefault('installation', str(mods.parent))
    if 'installation' in chosen:
        campaigns = Path(chosen['installation'])/'Campaigns'
        if campaigns.is_dir():
            chosen.setdefault('campaigns_dir', str(campaigns))
    return normalize_context(chosen)


def capability_fingerprint():
    """Hash implementation and frontend inputs, never project-specific source."""
    module = Path(__file__).parent
    workspace = next(p for p in module.parents if (p/'tools/sc2_triggers.py').is_file())
    files = set(module.glob('trigger_*.py'))
    files.update(module/name for name in ('generation_context.py', 'galaxy_frontend.py'))
    files.update(workspace/'tools'/name for name in
                 ('sc2_triggers.py', 'sc2_dependencies.py', 'sc2_official.py', 'sc2_components.py', 'sc2_engine_dependencies.py'))
    frontend = workspace/'integrations/galaxy-frontend'
    files.update(p for p in (frontend/'bridge.ts', frontend/'package-lock.json', frontend/'package.json') if p.is_file())
    identity = {p.relative_to(workspace).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(files)}
    from .galaxy_frontend import workspace as frontend_workspace, REVISION
    bridge = frontend_workspace/'integrations/galaxy-frontend/dist/bridge.mjs'
    identity['frontend_revision'] = REVISION
    identity['frontend_artifact'] = hashlib.sha256(bridge.read_bytes()).hexdigest() if bridge.is_file() else None
    return fingerprint(identity)
