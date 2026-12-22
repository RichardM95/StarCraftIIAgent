"""Resolve the installed game and its validated snapshot for project scripts."""
import sys
from pathlib import Path

from sc2_official import OfficialCache, default_cache
from sc2_paths import load_project_config, resolve_configured_path


def project_cache() -> tuple[Path, Path]:
    """Follow the workspace configuration and active build, never a historical fallback."""
    workspace = Path(__file__).resolve().parents[1]
    config = load_project_config(workspace)
    paths = config.get('paths')
    location = paths.get('sc2_install_dir') if isinstance(paths, dict) else None
    if not isinstance(location, str) or not location.strip():
        raise ValueError('Set paths.sc2_install_dir in agent-config.json before resolving the official cache')
    install = resolve_configured_path(workspace, location)
    # External scripts restore their import path immediately after importing us.
    # Keep lazy imports available for the full duration of snapshot validation.
    tools = str(workspace / 'tools')
    sys.path.insert(0, tools)
    try:
        cache = OfficialCache(default_cache(install), install)
        return install, cache.root
    finally:
        sys.path.remove(tools)
