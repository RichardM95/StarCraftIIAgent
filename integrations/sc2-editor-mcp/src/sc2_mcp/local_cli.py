"""JSON CLI using the exact same dispatcher and validation as the MCP adapter."""
from __future__ import annotations
import argparse
import inspect
import json
from pathlib import Path
import sys
import time
from typing import get_args, get_type_hints
from .agent_bridge import runtime_base
from sc2_i18n import UIArgumentParser
from .dispatch import Dispatcher
from .errors import SC2Error
from .operations import create_operations


def _activation(value):
    return json.loads(value) if value.lstrip().startswith('[') else value


def _graph_commands(commands):
    """Expose the shared signatures without opening a project or starting jobs."""
    graph = commands.add_parser('graph', help='SC2Graph 资源、引用与调用链 / assets, references and calls')
    actions = graph.add_subparsers(required=True, metavar='ACTION')
    for name, (fn, _) in create_operations(None).items():
        if not name.startswith('sc2_graph_'):
            continue
        doc = inspect.getdoc(fn)
        action = actions.add_parser(name.removeprefix('sc2_graph_'), help=doc, description=doc,
                                    allow_abbrev=False)
        hints = get_type_hints(fn)
        fields = inspect.signature(fn).parameters
        action.set_defaults(operation=name, graph_fields=tuple(fields))
        for key, field in fields.items():
            hint = hints[key]
            types = get_args(hint) or (hint,)
            options = dict(required=field.default is inspect.Parameter.empty, default=argparse.SUPPRESS)
            if hint is bool:
                options['action'] = argparse.BooleanOptionalAction
            elif key == 'effect_activation':
                options['type'] = _activation
            elif dict in types or list in types or any(getattr(t, '__origin__', None) is list for t in types):
                options['type'] = json.loads
            elif int in types:
                options['type'] = int
            action.add_argument('--' + key.replace('_', '-'), **options)


def main(argv=None):
    parser = UIArgumentParser(description='SC2 shared local tools')
    parser.add_argument('--state', type=Path, help='Explicit isolated state; otherwise use project runtime routing')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('capabilities')
    _graph_commands(commands)
    tools = commands.add_parser('tools')
    tools.add_argument('--operation', help='Return only one operation schema')
    tools.add_argument('--names-only', action='store_true')
    call = commands.add_parser('call')
    call.add_argument('operation')
    group = call.add_mutually_exclusive_group()
    group.add_argument('--arguments', help='JSON object; use a file for multiline or shell-sensitive values')
    group.add_argument('--arguments-file', type=Path)
    for name in ('mods-dir', 'campaigns-dir', 'official-cache', 'installation'):
        call.add_argument('--'+name, type=Path, help='Project generation context path (sc2_project_open only)')
    args = parser.parse_args(argv)
    dispatcher = None
    try:
        dispatcher = Dispatcher(args.state or runtime_base() / 'sc2', project_states=args.state is None)
        if args.command == 'tools':
            selected = {n: value for n, value in dispatcher.operations.items() if not args.operation or n == args.operation}
            if args.operation and not selected:
                raise SC2Error('unsupported_operation', 'Unknown operation', operation=args.operation)
            result = {'ok': True, 'result': list(selected) if args.names_only else [{'name': n, 'read_only': readonly,
                       'description': inspect.getdoc(fn), 'parameters': dispatcher.schemas[n].model_json_schema()}
                       for n, (fn, readonly) in selected.items()]}
        else:
            arguments = json.loads(args.arguments_file.read_text('utf-8-sig') if args.command == 'call' and args.arguments_file
                                   else args.arguments if args.command == 'call' and args.arguments is not None else '{}')
            if not isinstance(arguments, dict):
                raise SC2Error('invalid_request', '参数必须是 JSON 对象')
            operation = 'sc2_capabilities' if args.command == 'capabilities' else args.operation
            if args.command == 'graph':
                arguments = {key: vars(args)[key] for key in args.graph_fields if key in vars(args)}
            paths = {key: str(getattr(args,key).resolve()) for key in
                     ('mods_dir','campaigns_dir','official_cache','installation')
                     if args.command == 'call' and getattr(args,key) is not None}
            if paths:
                if operation != 'sc2_project_open':
                    raise SC2Error('invalid_request', 'Path flags apply to sc2_project_open; other calls use the project context')
                context = arguments.get('generation_context') or {}
                if not isinstance(context, dict):
                    raise SC2Error('invalid_request', 'generation_context must be an object')
                if any(key in context and context[key] != value for key,value in paths.items()):
                    raise SC2Error('invalid_request', 'Conflicting generation context in path flags and JSON arguments')
                arguments['generation_context'] = {**context, **paths}
            # The CLI process owns jobs until completion; callers can run it in an exec session.
            if operation in dispatcher.schemas and 'background' in dispatcher.schemas[operation].model_fields:
                arguments.setdefault('background', False)
            result = dispatcher.call(operation, arguments)
            payload = result['result']
            job_id = payload.get('job_id') if isinstance(payload, dict) else None
            if (operation not in ('sc2_job_status', 'sc2_job_cancel') and isinstance(job_id, str)
                    and any(job_id in service.jobs.items for service in dispatcher.services.values())):
                while True:
                    status = dispatcher.call('sc2_job_status', {'job_id': job_id})
                    payload = status['result']
                    job = payload['summary'] if 'report_name' in payload else payload
                    state = job['state']
                    if state == 'completed':
                        result = status
                        break
                    if state not in ('queued', 'running', 'cancelling'):
                        error = job.get('error') or {'code': state, 'message': job.get('recovery', state)}
                        result = {'ok': False, 'error': error, 'result': {
                            k: payload[k] for k in ('report_name', 'report_file', 'characters') if k in payload}}
                        result['result'].update(job_id=job_id, state=state)
                        if 'recovery' in job:
                            result['result']['recovery'] = job['recovery']
                        break
                    time.sleep(0.1)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0 if result['ok'] else 1
    except SC2Error as exc:
        error = exc.as_dict()
        print(json.dumps({'ok': False, 'error': dispatcher.error_payload(error) if dispatcher else error}, ensure_ascii=False))
        return 2 if exc.code in ('invalid_request', 'unsupported_operation') else 1
    except (ValueError, OSError) as exc:
        error = {'code': 'invalid_request', 'message': str(exc)}
        print(json.dumps({'ok': False, 'error': dispatcher.error_payload(error) if dispatcher else error}, ensure_ascii=False))
        return 2
    finally:
        if dispatcher:
            dispatcher.close()


if __name__ == '__main__':
    sys.exit(main())
