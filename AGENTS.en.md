# AGENTS.md — workspace entry

[中文](AGENTS.md)
<!-- translation-source: AGENTS.md; sha256: cc61662eaa2d04589f191daef02fe45ee9e6003150982055003ac4d38c99ef26 -->

**Author: 扯蛋虾米.** Unified attribution: [AUTHORS](AUTHORS.en.md).

**AGENTS.md is the authoritative workspace rule entry.** Read `agent-config.json` when project paths matter; route domain reading through [wiki/index](wiki/index.en.md), opening [wiki/catalog](wiki/catalog.en.md) only if needed. [README](README.en.md) is the human overview; [wiki/reference/editor-guide.md](wiki/reference/editor-guide.md) contains Editor workflow notes (Chinese original).

Split mixed requests using the [capability registry](integrations/CAPABILITIES.json). Distinguish game abilities from agent skills. For mixed requests pass task IDs and risks to `sc2_graph_route` or the [CLI router](tools/SC2GRAPH.md) and follow the returned workflows. Use `start --route-only` for planning and `start --verify-plan` to run bound checks. Collect evidence for remaining required_checks. Load workflows and topics on demand. Queries are read-only. For explicit edits, handle necessary in-scope changes, checks and fixes. Confirm before expanding to other gameplay, shared systems, major design changes or irreversible operations.

## User language

Follow [language selection](wiki/guides/agent-language.en.md): explicit user instruction → fixed personal preference → current user's natural language → system default. Inspect preferences read-only with `python tools/agent-language.py --json` when needed; code, paths, and quotes do not switch language. Pass `--ui-language en` or `--ui-language zh-CN` to tools. Read usage guides in the selected language; skills and technical references retain a single canonical source and are explained in the selected language. UI language never changes SC2 `--locale`, project config, object IDs, or exact acceptance labels; ordinary queries do not save preferences.

After cloning or moving, inspect with `python tools/sc2.py env --json --ui-language en`. Add `--repair` for requested recovery. Normal `start` and `graph prepare` recover local dependencies as needed. Queries and route-only calls do not install packages. See [environment recovery](setup.en.md#environment-recovery).

## Project and editing rules

- **Project initialization and identity:** Only an absent local `agent-config.json` means no project is selected. When given a primary Components `.SC2Mod` directory and asked to initialize or select a project, run `python tools/init-project.py "<primary-mod-components-path>"` directly to infer SC2/Mods/Maps paths, resolve recursive dependencies, and write the config; do not require manual JSON editing. Ask only for missing paths that cannot be derived from a nonstandard layout. Verify project identity from the configured source and Triggers; never guess a Bank, Library ID, or code prefix.
- **Local CASC and official dependency diagnosis:** For known official virtual paths, prefer `python tools/sc2-official-cache.py extract --asset "<virtual-path>" --output "<new-file>" --ui-language en` with bundled native x64 CascLib (keep the MCP managed library separate; see [local CASC](wiki/reference/official-casc-cache.en.md)). For unresolved official components during initialization, follow [official dependency diagnosis](wiki/reference/official-casc-cache.en.md#unresolved-official-dependencies-during-initialization) to check built-in game sources and cache coverage; absence from cache is not evidence the game lacks the dependency—restore tool-readable evidence first, then retry strict initialization.
- **Source and compiled boundaries:** Follow `project.source_mode` in `agent-config.json`: `in_place` edits the configured primary mod; `workspace_copy` edits `project.source_mod` (relative to the workspace or absolute; missing copy stops writes) and deploys via `tools/deploy-mod.py`. Never edit `publish/`. Confirm hand-written Galaxy entry points and include order from current Triggers and edit only hand-written source; never edit `Lib*.galaxy`, `MapScript.galaxy`, or other generated outputs.
- **Temporary copies:** For disposable Components copies, allocate one task directory with `python tools/runtime-storage.py start "<name>" --purpose development --ui-language en` (or `validation`, `offline-test`, `diagnostics`), keeping related candidates together. After delivery and once all consumers exit, run `finish <id>` (`--failed` on failure). Store only reproducible material, `pin <id>` before finishing if retention is needed, and treat historical directories as inventory-only. CLI and MCP access renews registered copies. Use `heartbeat <id>` for external readers. Check `archives`, `skipped` and project `archive_usage` in cleanup reports. On archive warnings, run `archives --verify` and require confirmed disuse and an independent backup before cleanup. Use `release <id> --confirm-inactive` for deferred archiving and reclamation only after verifying disuse and that the original is disposable. Keep uncertain tasks. See [temporary copies](docs/agents/project-data.en.md#temporary-copies).
- **Maintenance, research, and conflict resolution:** Suite `wiki/` holds reusable rules and references; project design, mechanics, and cross-session issues belong in project data (`python tools/project-paths.py`). General capability sources live in [DesignDocument.md](DesignDocument.md) and reusable decisions in [wiki/log.md](wiki/log.md). Decision logs record decisions and reasons with canonical links—omit redundant file lists, test outputs, issue details, or commit hashes. Check local evidence first; pivot when searches stall and ask only when material facts remain missing. Ingest user-supplied project design into project `docs/design/` with provenance in `docs/sources.md`. When design and implementation disagree, follow [evidence rules](docs/agents/retrospective.en.md#when-design-and-implementation-disagree) to separate implemented behavior, pending verification, and superseded proposals; historical proposals alone never justify game edits.
- **Issue workflow and acceptance gates:** The Editor route follows `reported` → `root cause confirmed` → `source fixed` → `static validation passed` → `Editor accepted` → `packaged runtime passed`. Before numeric changes record local object, parent, inherited value, and intended override; before UI text edits identify world hover, selection panel, command card, tooltip, or Editor text. Report only the exact highest proven gate: clean static checks prove only `static validation passed`, never `Editor accepted` without reload/save evidence or `packaged runtime passed` without in-game steps and results. `Editor accepted` is an optional branch; an offline run may advance from `static validation passed` directly to scoped `packaged runtime passed` without claiming Editor acceptance (`Validation Route: offline` ledgers require `Offline Validation` and runtime evidence; legacy ledgers default to `editor`).

## Skills, graph and delegation

- **Graph and domain tools:** For SC2 asset discovery, cross-file references, change impact, or Galaxy call chains, start with [sc2-graph](skills/sc2-graph/SKILL.md); keep simple edits and effective-value checks with domain tools; use CodeGraph for toolkit source code.
- **Subagent delegation:** The primary agent handles tasks by default. Delegate to a native subagent, CLI, or MCP worker only with explicit user permission for the current task; permission applies only to that task.
- **Unified skill library:** Located under `skills/` (router + topic-index `index.md` layout). SC2 mod/map implementation tasks load [sc2-project-entry](skills/sc2-project-entry/SKILL.md), then relevant specialists; documentation or tool maintenance reads only relevant rules and files. Local `AGENTS.md`, `agent-config.json`, `skills/`, and tool `--help`/source are the contract; global skills only locate this workspace.
- **Issue tracking and campaign research:** Record issues in committed Markdown ledgers (see [issue-tracker.en.md](docs/agents/issue-tracker.en.md)). For campaign research, query with `tools/sc2.py graph query` first, and use `tools/sc2-reference-query.py` scoped by component, catalog family, and limit before opening matched snippets (see [research.en.md](docs/agents/research.en.md)). Bundled `DataEditorXML/` covers **WoL**, **HotS**, and **LotV** campaign/mod layers; for other bases (Nova, Co-op, custom extensions), request that export and update [data-editor-xml.md](wiki/reference/data-editor-xml.md).

## Rules before code changes

### Offline-first authoring and validation
Generate offline, validate, and run as needed. Edit GUI source and use CLI or MCP for queries and previews; use `sc2_validate_run_test` to build, package, and launch maps. Diagnose and extend unsupported generation first, then run regressions and recheck the project. Explain any remaining blocker or missing native evidence before handoff through `agent-desktop` → `computer-use`. Explicit native requests and specific Editor acceptance may go directly to handoff. Stop when offline evidence suffices. See [offline testing](wiki/guides/offline-testing.en.md).

### Implementation order: Data Editor first, trigger GUI for the rest
For new work, changes, fixes, and refactors, split features via [Data Editor coverage check](skills/sc2-catalog-xml/SKILL.md#implementation-choice). Prefer Catalog data wherever reliable; before using triggers, state the data chain checked, its specific gap, and remaining GUI responsibility. Never apply the same benefit in both layers.

### Production maps and mods use editable trigger GUI
**Production maps, mods, and changes intended for them** must use editable trigger GUI for logic beyond Catalog data. Follow the [GUI guide](skills/sc2-map-triggers/references/gui-first.md) through project definitions, native GUI, custom GUI definitions, editable XML, and tool/generator fixes; report unresolved gaps and complete independent work. Never bypass via script expressions, hidden nodes, or standalone Galaxy; convert affected legacy logic to data or GUI while preserving unrelated scripts. Group and localize additions, compare ordering and script diffs against a fresh baseline from current Triggers, and run the [GUI script audit](wiki/guides/trigger-author.md#gui-脚本审计) with the original baseline for direct XML edits.

**Dedicated test maps may use Custom Script** without a separate request under the [test map boundary](skills/sc2-map-triggers/references/gui-first.md#test-maps); production changes in a test copy still follow production rules and must exclude test injections before merging. **Production maps call exported mod GUI actions** and verify generated calls; see [Editor evidence boundary](wiki/reference/trigger-knowledge.en.md#editor-behavior-evidence-boundary).

### Catalog, XML and localization
- Run `python tools/sc2.py graph query` before XML edits; inspect `DataEditorXML/*.txt` or `python tools/sc2-reference-query.py` for exact field shapes and precedents. Names and IDs are case-sensitive; samples do not prove active loading.
- Write player-facing Catalog text to the target locale's `GameStrings.txt` and Data Editor text to `ObjectStrings.txt`; follow [sc2-localization](skills/sc2-localization/SKILL.md) to verify references, audit before handoff, and restore missing entries after Editor saves.
- Follow [data naming and player text](skills/sc2-data-naming-and-text/SKILL.md) when writing, revising, or reviewing player-facing names and descriptions.

### SC2 Modding XML rules
- XML comments and attribute values must use ASCII only
- `AbilAutoCmd` is invalid in the SC2 XML schema — do not add it
- `CBehaviorBuff` does not support `InitEffect` — do not propose designs using it
- Comment-only catalog files are rejected by SC2 — every catalog needs real entries
- Check existing dependencies before adding validators or entities to avoid duplicates

### Galaxy Script rules
- Hoist local variables to the very top of each function body before executable statements
- Conservatively use `while (...)` and explicit assignment (`i = i + 1;`) in hand-written Custom Script; verify language/API specifics against target evidence
- Use extensionless relative include paths (e.g. `include "Scripts/MyScript"`)
- `MapScript.galaxy` and `Lib*.galaxy` are read-only generated outputs; write test scripts in the editable source of isolated test maps

## Editor GUI operations and precautions

When the user asks to open a `.SC2Map`/`.SC2Mod` or a task requires the native Editor, use `agent-desktop` → `computer-use` on the configured `Support64\SC2Editor_x64.exe`, reconfirming the same session, document, and authorization before switching controllers. Verify target path, launch branch, and save evidence per [Editor handoff](wiki/guides/editor-handoff.en.md#open-maps-and-mods).

- **Native scope:** Opening/saving Blizzard maps (requires SC2 login); cutscenes and cinematics; native Components saves (save via authorized desktop controller, reopen target path and read back; hand off only remaining steps if both controllers fail).
- **Terrain and scene editing:** Load [sc2-terrain-editing](skills/sc2-terrain-editing/SKILL.md) to query capabilities and scoped evidence for the explicit map (also load [sc2-map-triggers](skills/sc2-map-triggers/SKILL.md) for mission objects and GUI organization). Write supported edits to isolated copies, use controlled Editor experiments for gaps, execute Editor steps when authorized and GUI control is verified, hand off only unavailable steps, and record operation, artifact, and observed result separately.
- **Precautions:** **Never** open a map while the project mod is active as an external override (loads the mod version instead of vanilla); add dependencies via Map → Modules → Dependencies → `<ModName>.SC2Mod`.

## Independent workspace and execution scope

This directory is a standalone StarCraftIIAgent workspace owning its Git, ignores, tools, skills, and suite docs. Relative user inputs and relative `project.source_mod` paths resolve against this workspace; development projects come from `agent-config.json`.

| Request | Action/validation |
|---|---|
| Query, explanation, or read-only research | Read targeted evidence and answer; no maintenance ceremony |
| Documentation or local tool changes | Relevant links, skill entry, or regressions; `--scope docs` or `tools` |
| One existing text entry or unit field | Verify actual reference or effective value and read back. Check shared-key or parent scope first |
| Mod/map changes spanning components | Select checks for affected components; use `--scope mod` on the explicit target when broad static coverage is needed |
| Shared tools or full tests | Tool/docs plus necessary actual target checks; without a project run `tools` and `docs` separately |
| Deployment or recovery | Perform when requested or needed within authorization; keep path protections and recovery |

- **Multi-item work and resumption:** Track original requests and revisions via [per-item delivery](skills/sc2-tools-validation/SKILL.md#multi-item-delivery), resume unfinished items on “continue”, distinguish candidates, source integration, deployment, and observed acceptance, and leave deferred/cancelled items closed unless reopened or new evidence warrants review. Reuse unchanged rules and evidence; avoid rerunning passing checks with identical inputs without reason; execute directly when information is sufficient and plan when substantial choices exist.
- **Tool failure recovery and Python runtime:** For patch-helper `os error 206` or string replacement errors, follow [agent-context-efficiency.md](wiki/implementation/agent-context-efficiency.md) using exact replacements, preserving encoding/newlines, and running `python tools/test-suite.py --scope tools|docs|mod` or matching regressions. If `python` is not on `PATH` or lacks `lxml`/dependencies on Windows, prefer the bundled isolated runtime `integrations/sc2-editor-mcp/.venv/Scripts/python.exe` (Python 3.12) before falling back to system Python 3.12+.
- **Service boundary:** This workspace develops mods/maps and does not provide whole-project translation, translation knowledge bases, automatic UI extraction, or encyclopedia generation. Development `GameStrings`/`ObjectStrings` key, anchor, and encoding maintenance stays with `sc2-localization` and local tools.
