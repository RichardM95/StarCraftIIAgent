---
name: sc2-shared-tools
description: Choose local SC2 tools or the shared CLI and MCP for assets, maps and editor diagnostics. 用于选择本地工具或共享 CLI/MCP 进行资源查询、地图分析与编辑器诊断。
---

# Shared SC2 tools

For M3/M3A creation, assembly and visual verification, use [SC2 model workflows](../sc2-m3-modeling/SKILL.md). Combine sc2_assets_model_inspect with sc2_assets_resolve for referenced resources. Check appearance and runtime behavior separately.

Load [project entry](../sc2-project-entry/SKILL.md). Read the [integration guide](../../wiki/guides/shared-tools.md) or its English link for setup, exact commands, JSON arguments and state ownership.

Follow the project entry task table for GUI behavior, physical terrain edits and mixed-task handoff. GUI work starts with sc2_trigger_context and sc2_trigger_author; terrain work starts with its capabilities and actual-map inspection. Existing Catalog effective-value queries, localization anchors and migration tools remain the default. Use the imported shared implementation for supplementary resources, source-context/asset audits, shell/region diagnostics, warnings and transactional candidates. Query its current `tools` schema instead of inventing parameters.

For supplementary operations, use connected `sc2-editor` MCP tools; if unavailable, run `python tools/sc2-local.py --ui-language <language> call <operation> --arguments-file <file>`. Both use the same dispatcher, validation and project state. Keep one transaction entry for the task. Business errors need diagnosis; do not change transport to bypass a guard. On an uncertain submission, inspect existing task/change IDs before repeating it.

Open an explicit target with `writable=false` for investigation; the returned project_id identifies that target. Authorized edits use its actual configured editing source and `writable=true`. The global entry never silently selects LoyalWOL for another workspace. Generated Galaxy and publish source edits are blocked even through batches and candidate application.

- Terrain, map expansion and scene composition: load [sc2-terrain-editing](../sc2-terrain-editing/SKILL.md) and use its current local tool contract for the explicit map. Mission-object wiring and GUI organization also load [sc2-map-triggers](../sc2-map-triggers/SKILL.md).
- Official resources: load [sc2-official-assets](../sc2-official-assets/SKILL.md).
- Resource discovery, reverse references, impact and static Galaxy calls: use [sc2-graph](../sc2-graph/SKILL.md). CLI shortcut: `python tools/sc2-local.py --ui-language zh-CN graph --help`.
- Review candidates and source hashes before applying; use the existing domain validators on the actual output. Report the exact applicable lifecycle status; a connected tool, completed worker, static pass, Editor acceptance and packaged runtime result are separate evidence.

For MPQ capability discrepancies, long candidate jobs, source identity diagnostics or interrupted submissions, follow [long-operation recovery](../../wiki/guides/shared-tools.md#长任务与来源诊断). Check the actual backend before reporting a missing capability.
