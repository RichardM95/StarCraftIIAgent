"""Install, configure, diagnose and register the shared local/MCP integration."""
from __future__ import annotations
import difflib
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from sc2_integration_runtime import WORKSPACE, user_config_path, user_config, runtime_base, process_lock, runtime_command
from sc2_i18n import UIArgumentParser


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(data)
        temporary = Path(stream.name)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def save_settings(value):
    atomic(user_config_path(), (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8'))


def package_python(name):
    return WORKSPACE / 'integrations' / name / '.venv/Scripts/python.exe'


def configure(args):
    settings = user_config()
    settings.update({'schema_version': 1, 'workspace': str(WORKSPACE),
                     'base_python': str(Path(getattr(sys, '_base_executable', sys.executable)).resolve()),
                     'sc2_python': str(package_python('sc2-editor-mcp'))})

    with process_lock(user_config_path().with_suffix('.lock'), timeout=2):
        save_settings(settings)
    return {'configured': True, 'config': str(user_config_path()), 'credential_contents_read': False}


def install(args):
    if sys.version_info < (3, 12):
        raise ValueError('Python 3.12 or newer is required')
    env = {**os.environ, 'PYTHONUTF8': '1', 'PIP_DISABLE_PIP_VERSION_CHECK': '1'}
    uv = shutil.which('uv')
    for name in ('sc2-editor-mcp',):
        root = WORKSPACE / 'integrations' / name
        python = package_python(name)
        if not python.exists():
            subprocess.run([sys.executable, '-m', 'venv', str(root / '.venv')], env=env, check=True)
        pip = [uv, 'pip', 'install', '--python', str(python)] if uv else [str(python), '-m', 'pip', 'install']
        if args.index_url:
            pip += ['--index-url', args.index_url]
        if args.wheelhouse:
            pip += ['--find-links', str(Path(args.wheelhouse).resolve())]
        if args.offline:
            pip += ['--offline'] if uv else ['--no-index']
            subprocess.run([*pip, '-r', str(root / 'requirements.agent.lock')], env=env, check=True)
        builds = WORKSPACE / 'temp/integration-editable-builds' / name
        builds.mkdir(parents=True, exist_ok=True)
        subprocess.run([str(python), '-X', 'utf8', '-c',
            'import setuptools.build_meta as b,sys; b.build_editable(sys.argv[1])', str(builds)],
            cwd=root, env=env, check=True)
        wheels = list(builds.glob('*.whl'))
        if len(wheels) != 1:
            raise ValueError('Expected one editable wheel; inspect ' + str(builds))
        subprocess.run([*pip, '--no-deps', str(wheels[0])], env=env, check=True)
    return {'installed': True, 'runtimes': [str(package_python('sc2-editor-mcp'))]}


def expected_servers():
    env = {'SC2_AGENT_WORKSPACE': str(WORKSPACE), 'PYTHONUTF8': '1',
           'SC2_EDITOR_MCP_PYTHON': str(package_python('sc2-editor-mcp'))}
    sc2 = runtime_command('sc2-editor-mcp', 'sc2_mcp', ['--project-states', '--ui-language', 'zh-CN'])
    return {'sc2-editor': {'command': sc2[0],
        'args': sc2[1:],
        'env': env, 'enabled': True, 'startup_timeout_sec': 30, 'tool_timeout_sec': 300}}


def global_skill():
    return '''---
name: sc2-agent-tools
description: Discover StarCraftIIAgent for editable GUI trigger logic, terrain and scene edits, mixed map tasks, assets, SC2Graph queries, and offline CLI/MCP tools.
---

Use the StarCraftIIAgent workspace explicitly selected for this task or the current StarCraftIIAgent checkout. Otherwise read `workspace` from `SC2_AGENT_INTEGRATION_CONFIG` or `%LOCALAPPDATA%/StarCraftIIAgent/integrations.json`. If neither setting exists, use the registered checkout at `{workspace}`. Check `AGENTS.md`, `integrations/CAPABILITIES.json`, and `skills/sc2-project-entry/SKILL.md` there. Report invalid explicit paths and preserve Hub project ownership.
Follow that router for Data-first edits, GUI triggers, terrain, mixed tasks (`sc2_graph_route` / `tools/sc2.py start --route-only --task`), `sc2-graph` discovery, offline-first validation (`sc2_validate_run_test` / `tools/sc2.py`), and shared CLI/MCP tools. Use the explicitly supplied map, never substitute the selected mod. GUI work starts with `sc2_trigger_context`; inspect terrain capabilities and the actual map before edits; hand off the same working copy with fresh context.
The primary agent handles tasks by default. Delegate bounded sub-tasks only with explicit user permission to use subagents in the current task. Select the provider and model through the workspace model registry, subject to the current workspace delegation policy.
'''.replace('{workspace}', WORKSPACE.as_posix())


def register_codex(remove=False):
    import tomlkit
    settings = user_config()
    home = Path(os.environ.get('CODEX_HOME', Path.home() / '.codex'))
    config = home / 'config.toml'
    home.mkdir(parents=True, exist_ok=True)
    expected = expected_servers()
    registration = settings.get('registration', {})
    owned = registration.get('servers', {})
    managed = dict(owned)
    skill = home / 'skills/sc2-agent-tools/SKILL.md'
    text = global_skill().encode('utf-8')
    skill_owned = registration.get('skill_owned', bool(registration.get('skill_sha256')))
    actual_skill_hash = hashlib.sha256(skill.read_bytes()).hexdigest() if skill.exists() else None
    # A changed user skill is never silently overwritten or removed.
    if (skill.exists() and skill.read_bytes() != text and (not remove or skill_owned)
            and not (skill_owned and actual_skill_hash == registration.get('skill_sha256'))):
        difference = ''.join(difflib.unified_diff(
            skill.read_text(encoding='utf-8-sig').splitlines(keepends=True),
            text.decode('utf-8').splitlines(keepends=True),
            fromfile=str(skill), tofile='generated/sc2-agent-tools/SKILL.md'))
        raise ValueError('Global skill name is already used by different content: ' + str(skill) + '\n' + difference)
    with process_lock(home / 'sc2-agent-registration.lock', timeout=2):
        before = config.read_bytes() if config.exists() else b''
        parsed = tomlkit.parse(before.decode('utf-8-sig'))
        servers = parsed.setdefault('mcp_servers', tomlkit.table())
        for name, value in expected.items():
            current = servers[name].unwrap() if name in servers else None
            if remove:
                if current is not None and name in owned:
                    if current != owned[name]:
                        raise ValueError('Registered server changed; inspect before removing: ' + name)
                    del servers[name]
            else:
                if current is not None and current != value and current != owned.get(name):
                    raise ValueError('MCP name is already in use: ' + name)
                if current is None or name in owned:
                    managed[name] = value
                servers[name] = value
        after = tomlkit.dumps(parsed).encode('utf-8')
        if before != after:
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
            backup = home / ('config.toml.sc2-agent-' + stamp + '.bak')
            with backup.open('xb') as stream:
                stream.write(before)
            if (config.read_bytes() if config.exists() else b'') != before:
                raise ValueError('Codex configuration changed concurrently')
            atomic(config, after)
        if remove:
            if skill_owned and registration.get('skill_sha256') == actual_skill_hash and skill.exists():
                skill.unlink()
            for key in ('servers', 'skill_sha256', 'skill_owned'):
                settings.get('registration', {}).pop(key, None)
            if not settings.get('registration'):
                settings.pop('registration', None)
        else:
            skill_owned = skill_owned or not skill.exists()
            atomic(skill, text)
            settings.setdefault('registration', {}).update(
                {'servers': managed, 'skill_sha256': hashlib.sha256(text).hexdigest(),
                 'skill_owned': skill_owned})
        save_settings(settings)
    return {'state': 'unregistered' if remove else 'registered', 'config': str(config),
            'changed': before != after, 'current_chat_connection': 'not_verified'}


def register(remove=False, clients=('codex',)):
    settings = user_config()
    if not settings or settings.get('workspace') != str(WORKSPACE):
        raise ValueError('Configure this workspace before registering')
    results = {}
    if 'codex' in clients:
        results['codex'] = register_codex(remove)
    result = {'state': 'unregistered' if remove else 'registered', 'clients': results,
              'changed': any(value.get('changed') for value in results.values())}
    if 'codex' in results:
        result['config'] = results['codex']['config']
        result['current_chat_connection'] = 'not_verified'
    return result


def stage_registration():
    import tomlkit
    destination = WORKSPACE / 'temp/sc2-global-registration'
    document = tomlkit.document()
    document['mcp_servers'] = expected_servers()
    atomic(destination / 'mcp.toml', tomlkit.dumps(document).encode('utf-8'))
    atomic(destination / 'sc2-agent-tools/SKILL.md', global_skill().encode('utf-8'))
    return {'state': 'ready_for_registration', 'directory': str(destination),
            'command': 'python "' + str(WORKSPACE / 'tools/sc2-integration.py') + '" --ui-language zh-CN register',
            'global_configuration_written': False}


def diagnose():
    results = {}
    for name, module in (('sc2-editor-mcp', 'sc2_mcp.local_cli'),):
        python = package_python(name)
        if not python.is_file():
            results[name] = {'ok': False, 'error': 'runtime_missing'}
            continue
        command = 'capabilities'
        proc = subprocess.run(runtime_command(name, module, ['--ui-language', 'zh-CN', command]),
                              capture_output=True, text=True, encoding='utf-8', timeout=60)
        results[name] = {'ok': proc.returncode == 0, 'exit_code': proc.returncode}
        if proc.returncode:
            results[name]['diagnostic'] = (proc.stdout + proc.stderr)[-4000:]
    return {'ok': all(v['ok'] for v in results.values()), 'runtimes': results}


def main():
    parser = UIArgumentParser(description='Install, configure, diagnose and register the shared local/MCP integration.')
    commands = parser.add_subparsers(dest='command', required=True)
    installer = commands.add_parser('install')
    installer.add_argument('--index-url')
    installer.add_argument('--wheelhouse', type=Path)
    installer.add_argument('--offline', action='store_true')
    commands.add_parser('configure')
    for name in ('diagnose', 'stage-registration'):
        commands.add_parser(name)
    for name in ('register', 'unregister'):
        command = commands.add_parser(name)
        command.add_argument('--clients', choices=('all', 'codex'), default='codex',
                             help='Register SC2 Editor in Codex')
    commands.add_parser('smoke')
    args = parser.parse_args()
    if args.command == 'smoke':
        return subprocess.call(runtime_command('sc2-editor-mcp', 'sc2_integration_smoke',
            []))
    if args.command in ('register', 'unregister', 'stage-registration') and importlib.util.find_spec('tomlkit') is None:
        # Keep the caller's Windows process identity when editing Codex settings.
        # Only the pure-Python TOML library is needed from the isolated runtime.
        sys.path.insert(0, str(package_python('sc2-editor-mcp').parents[1] / 'Lib/site-packages'))
    try:
        clients = ('codex',)
        result = {'install': lambda: install(args), 'configure': lambda: configure(args),
                  'register': lambda: register(clients=clients),
                  'unregister': lambda: register(True, clients), 'diagnose': diagnose,
                  'stage-registration': stage_registration}[args.command]()
        print(json.dumps({'ok': True, 'result': result}, ensure_ascii=False))
        return 1 if result.get('ok') is False else 0
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(json.dumps({'ok': False, 'error': {'code': 'setup_failed', 'message': str(exc)}}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
