"""Read an isolated SC2 fixture over real MCP stdio."""
from __future__ import annotations
import argparse
import asyncio
from contextlib import AsyncExitStack
import hashlib
import json
import os
from pathlib import Path
import uuid

from sc2_integration_runtime import WORKSPACE, runtime_command


def fingerprint(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()}


async def run():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    base = WORKSPACE / 'temp/integration-smoke' / uuid.uuid4().hex
    source = base / 'fixture.SC2Map'
    data = source / 'Base.SC2Data/GameData'
    data.mkdir(parents=True)
    (source / 'DocumentInfo').write_text('<DocInfo><Dependencies/></DocInfo>', encoding='utf-8')
    (source / 'MapScript.galaxy').write_text('void InitMap() {}\n', encoding='utf-8')
    (data / 'UnitData.xml').write_text('<Catalog><CUnit id="IntegrationProbe"><LifeMax value="100"/></CUnit></Catalog>', encoding='utf-8')
    baseline = fingerprint(source)
    sc2_python = WORKSPACE / 'integrations/sc2-editor-mcp/.venv/Scripts/python.exe'
    env = {**os.environ, 'SC2_AGENT_RUNTIME_ROOT': str(base / 'runtime'),
           'SC2_AGENT_WORKSPACE': str(WORKSPACE), 'SC2_EDITOR_MCP_PYTHON': str(sc2_python),
           'PYTHONUTF8': '1', 'PYTHONIOENCODING': 'utf-8'}
    report = {'fixture': str(source), 'runtime': str(base / 'runtime'),
              'numpy': __import__('numpy').__version__, 'editor': 'not_run', 'packaged_runtime': 'not_run'}

    async def call(session, name, arguments):
        result = await session.call_tool(name, arguments)
        if result.isError:
            raise ValueError(name + ': ' + '\n'.join(c.text for c in result.content if hasattr(c, 'text')))
        structured = getattr(result, 'structuredContent', None)
        return structured if structured is not None else json.loads(next(c.text for c in result.content if hasattr(c, 'text')))

    try:
        async with AsyncExitStack() as stack:
            launch = runtime_command('sc2-editor-mcp', 'sc2_mcp', ['--project-states'])
            streams = await stack.enter_async_context(stdio_client(StdioServerParameters(
                command=launch[0], args=launch[1:], env=env)))
            sc2 = await stack.enter_async_context(ClientSession(*streams))
            await sc2.initialize()
            tools = await sc2.list_tools()
            report['sc2_mcp_tools'] = len(tools.tools)
            opened = await call(sc2, 'sc2_project_open', {'path': str(source), 'writable': False})
            key = opened['result']['project_id']
            inspected = await call(sc2, 'sc2_catalog_inspect', {'project_id': key, 'catalog_type': 'Unit', 'object_id': 'IntegrationProbe'})
            report['catalog_inspect'] = inspected['ok']
            report['source_unchanged_after_sc2_reads'] = fingerprint(source) == baseline
            report['passed'] = report['catalog_inspect'] and report['source_unchanged_after_sc2_reads']
            return report
    finally:
        (base / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
        print(json.dumps({'report': str(base / 'report.json'), 'passed': report.get('passed', False)}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        report = asyncio.run(run())
        return 0 if report.get('passed', report.get('source_unchanged_after_sc2_reads')) else 1
    except Exception as exc:
        def leaves(error):
            if isinstance(error, BaseExceptionGroup):
                return [message for child in error.exceptions for message in leaves(child)]
            return [str(error)]
        print(json.dumps({'ok': False, 'error': {'code': 'smoke_failed',
            'messages': leaves(exc)}}, ensure_ascii=False))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
