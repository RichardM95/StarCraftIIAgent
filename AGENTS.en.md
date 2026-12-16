# AGENTS.md — workspace entry

[中文](AGENTS.md)
<!-- translation-source: AGENTS.md; sha256: 7d9af80b81b4a91b97c0ccd3fbbb0632ab7c5a0656ace3b4a53ecd9d91bb6d55 -->
## Offline-first authoring and validation

Default order: offline generation, checks and task-required runtime acceptance → `agent-desktop` → `computer-use`. Start GUI trigger work with editable source; use CLI or MCP for ordinary queries, previews and static checks. For map runtime acceptance, default to `sc2_validate_run_test` to build and package offline, then launch the game directly. When generation is unsupported, diagnose and attempt to extend the generator first, add regressions and validate the current project, then resume the offline workflow. If evidence is insufficient, the extension remains blocked, or native samples are needed, state the reason and perform the necessary Editor step through the handoff. Explicit native requests and specific Editor acceptance may enter that branch directly. Stop when offline evidence satisfies the task; desktop controllers are fallbacks. [Offline workflow](wiki/guides/offline-testing.en.md)

`Editor accepted` is an optional branch. An offline run may advance from `static validation passed` directly to scoped `packaged runtime passed`, without claiming Editor acceptance. Ledgers with `Validation Route: offline` require `Offline Validation` and runtime evidence; legacy ledgers default to `editor`.


**Author: 扯蛋虾米.** Unified attribution: [AUTHORS](AUTHORS.en.md).

AGENTS.md is the authoritative rule entry. Read agent-config.json when paths matter; route domain reading through [wiki/index](wiki/index.en.md), opening [catalog](wiki/catalog.en.md) only if needed. README is the human overview; wiki/reference/editor-guide.md contains Editor workflow notes (Chinese original).

## User language

Follow [language selection](wiki/guides/agent-language.en.md): explicit instruction → fixed personal preference → current user's natural language → system default. Inspect preferences read-only with tools/agent-language.py --json when needed. Code, paths and quotes do not switch language. Pass --ui-language en or zh-CN to tools. Read usage pages in the selected language; skills/technical rules retain one source and are explained in the selected language. UI language never changes SC2 --locale, config, IDs or exact acceptance labels. Ordinary queries do not save preferences.

## Project and editing rules

When given a primary Components .SC2Mod directory and asked to initialize/select, run `python tools/init-project.py "<primary-mod-components-path>"` directly. It infers SC2/Mods/Maps, resolves recursive dependencies and writes agent-config.json. Do not require manual JSON editing. Ask only for missing paths that cannot be derived from a nonstandard layout. Verify project identity from the chosen component; never guess Bank, Library ID or prefixes.

For unresolved official components during initialization, follow [official CASC dependency diagnosis](wiki/reference/official-casc-cache.en.md#unresolved-official-dependencies-during-initialization) to check built-in sources and cache coverage. A component absent from the cache is not evidence that the game lacks the dependency. Restore tool-readable evidence, then retry strict initialization.

After initialization follow project.source_mode: in_place edits the configured primary source; workspace_copy edits project.source_mod, resolved relative to the workspace or absolute. Missing copy stops writes. Deploy using tools/deploy-mod.py in the verified direction. Never edit publish/.

Confirm hand-written Galaxy entry points/include order from current Triggers. Edit only hand-written source, never Lib*.galaxy, MapScript.galaxy or other generated output.

Suite wiki/ stores reusable rules/references. Project design, mechanisms and cross-session issues belong in project data located by tools/project-paths.py. Update current topic facts; record necessary decisions/reasons rather than change histories. Link canonical pages; omit redundant file lists, test output, issue details or commit hashes from decision logs. Git holds history.

The Editor route follows reported → root cause confirmed → source fixed → static validation passed → Editor accepted → packaged runtime passed. Before numeric changes record local object, parent, inherited value and intended override. Before text edits identify world hover, selection panel, command card, tooltip or Editor text. Report only the exact highest proven gate. Static checks cannot establish Editor accepted without reload/save evidence or packaged runtime passed without in-game steps/results.

Ask for missing information when needed. If repeated research no longer narrows the issue, stop and summarize findings. Ingest project design into docs/design/ with provenance in docs/sources.md after selecting a project. Only reusable findings with scope/evidence enter suite wiki/.

## Repository purpose and routes

A starting workspace for SC2 custom campaign development with AI assistance (CCM community): WoL/HotS/LotV DataEditorXML exports, XSD schemas, static linters, bounded Catalog tools and structured references.

Implementation tasks load skills/sc2-project-entry/SKILL.md, then relevant specialists. Documentation/tool maintenance reads only relevant rules/files. Local AGENTS.md, config, skills and tool --help/source are the contract; global skills only locate this workspace. [Issue tracking](docs/agents/issue-tracker.en.md), [domain docs](docs/agents/domain.en.md) and [research](docs/agents/research.en.md) define their respective workflows.

The selected project comes from local config; only absence means unselected. Inspect actual config/Triggers/component identity. No fixed campaign, Bank, library or prefix is assumed.

| Path | Purpose |
|---|---|
| AUTHORS.md | Unified attribution |
| agent-config.json | Portable workspace/install/Mods/maps/source/dependency paths |
| wiki/index.md | Task router |
| wiki/catalog.md | Full page inventory, only when routing is insufficient |
| wiki/log.md | General decision reasons; project decisions belong in project data |
| wiki/design/ | Project-data location guidance |
| wiki/implementation/ | Construction patterns, localization and pitfalls |
| wiki/reference/ | Lookups, Actors and SC2 references |
| wiki/guides/ | Handoff, multiple computers and simulated Bank tests |
| skills/ | One skill tree: root routers plus Galaxy/sc2data sub-skills |
| skills/galaxy/ | 13 API sub-skills, after sc2-galaxy-scripting |
| skills/sc2data/ | Six XML schema sub-skills, after sc2-catalog-xml |
| tools/ | Unified tests, static validators and Catalog queries |
| tools/schemas/sc2-xsd/ | Catalog/GameData/SC2Layout schemas |
| DataEditorXML/ | Query/grep before XML edits |
| DesignDocument.md | General capability sources; project sources stay in project docs |
| publish/ | Packaging only; never an editing source |

Configured Mods contains dependencies; configured Maps/Campaign contains campaign maps (for example void/paiur01.SC2Map). tools/project-paths.py returns docs/index/report/temp locations without creating them. Exports cover WoL, HotS and LotV; for Nova/Co-op/custom bases request the relevant export and update wiki/reference/data-editor-xml.md.

For patch-helper os error 206 or string replacement failures, follow wiki/implementation/agent-context-efficiency.md (English technical reference). Use precise replacements, preserve encoding/newlines and run affected tools/docs/mod checks.

## Rules before code changes

Prefer editable GUI events/conditions/actions for new or converted triggers. Use only a minimal embedded Custom Script for logic GUI cannot reasonably express. Standalone Galaxy is for explicit Galaxy requests or existing hand-written source maintenance. Generated scripts remain read-only.

Maps call exported mod GUI actions as the conservative handoff practice. Check generated calls; the [Editor evidence boundary](wiki/reference/trigger-knowledge.en.md#editor-behavior-evidence-boundary) distinguishes practice from proven linker behavior.

Before XML edits run tools/sc2-catalog-query.py; inspect exact exports or tools/sc2-reference-query.py for field shapes. Names/IDs are case-sensitive; samples do not prove active loading. Validate actual changed components; tools/docs use their own scopes.

When adding or changing Catalog text, use the target locale's `GameStrings.txt` for player text and `ObjectStrings.txt` for Data Editor text. Follow [sc2-localization](skills/sc2-localization/SKILL.md) to verify effective references, audit before handoff, and restore missing entries after an Editor save.

Follow the [data naming and player text skill](skills/sc2-data-naming-and-text/SKILL.md) when writing, revising, or reviewing player-facing descriptions for talents, abilities, upgrades, buttons, and status effects.

XML comments/attributes use ASCII. AbilAutoCmd is not a valid SC2 button type; CBehaviorBuff does not support InitEffect. Pure-comment Catalog files are rejected. Check existing dependencies for validators/entities before adding duplicates.

Galaxy locals belong at the start of the function, before executable statements. Conservatively use while and explicit assignment (i = i + 1); this is a workspace policy, not proof all other syntax is invalid. Query target language/API/generated evidence. Include relative paths without extensions, such as include "Scripts/MyScript". Write in mod source blocks or Base.SC2Data/Scripts/, not MapScript.galaxy.

## Dependency conflicts and rename decoupling

**A map's dependency table is ordered: later entries win.** Adding an external mod to a map usually pulls in its whole dependency chain, and some mod in that chain may define a **same-named id** that overrides our data. Not one byte of our files changes, yet the unit's look, abilities or menus do.

```bash
python tools/sc2cat.py dep-conflicts <map-dir> --search <dependency-root>        # same-named id conflicts across the whole closure, and who wins
python tools/sc2cat.py unit-closure <map> --search <root> --unit <id> --within <own-mod>   # one unit's chain only
```

### The rename map lives in the **working directory**

```text
./sc2cat-rename-map.tsv          ← in the current working directory, committed with the project
old_id  new_id  table  dependency  status
```

**Maintain it through the CLI; do not hand-edit it** (hand edits miss rows and drift in format):

```bash
python tools/sc2cat.py rename-map --add <old-id>=<new-id> --table CUnit --why StarCoop.SC2Mod   # add a row (working directory)
python tools/sc2cat.py rename-map                                                               # list everything
python tools/sc2cat.py rename-id <own-mod> <maps…> --pair <old-id>=<new-id>                     # perform the rename
python tools/sc2cat.py ref-check --baseline <original> --current <after>                        # reference conservation check
```

The **`dependency` column is the audit trail** (which dependency this rename avoids); the **`status` column** (`done`/`todo`) can be re-run in bulk. **A new dependency = add rows + apply + check**, without re-deriving the chain.

### Hard criterion: reference conservation

```text
after_old == 0        not a single old id left
after_new >= before   at least as many new ids as before
```

**Why not "dangling references"**: after a rename the old id is often **still defined** by someone else, so a dangling check cannot see it. The conservation criterion **does not depend on a complete closure** and is the only one that tested well.

> A rename must cover **six** reference forms: `AbilCmd="ID,Cmd"` · `Terms="Kind.ID.Event"` · trigger `<Value>ID</Value>` · `Reference="Table,ID,Field"` · localized `<d ref="Table,ID,Field"/>` · `PreloadAssetDB.txt` `id=` keys.
> Measurements and boundaries: [PITFALLS record](wiki/reference/devkit-pitfalls.md) section V (Chinese original); full workflow: [Wings of Liberty mod guide](wiki/guides/wol-mod.md) (Chinese original); subcommand list: [tools guide](tools/README.en.md).

## Editor operations and precautions

When the user asks to open a `.SC2Map` or `.SC2Mod`, or the task requires the native Editor, use `agent-desktop` first and `computer-use` as the desktop fallback for the configured `Support64\SC2Editor_x64.exe`. Reconfirm the same session, document and authorization before switching controllers. [Editor handoff](wiki/guides/editor-handoff.en.md#open-maps-and-mods)

For an authorized native Components save, use the available desktop controller, reopen the target path and read back the change. Hand off the remaining step if both controllers are blocked. Opening/saving Blizzard maps requires the user's Editor/account. For terrain editing, map expansion, scene composition and bridge/tunnel connections, load `skills/sc2-terrain-editing/SKILL.md` and query capabilities and scoped evidence for the explicitly supplied map. Mission objects and GUI organization also load `skills/sc2-map-triggers/SKILL.md`. Implemented operations may write isolated Components copies; gaps follow that skill's controlled Editor experiments; exhaustive Editor parity remains optional. The agent may perform authorized Editor steps when GUI control is verifiably available; request user action only for necessary unavailable steps. Record acceptance separately for the observed operation, artifact and result. Cinematics still need Editor work. For initialization obtain a real Components source (setup guidance); explicit archive conversion is available separately. Never open a map while the project mod is active as an external override. Add dependencies via Map → Modules → Dependencies → `<ModName>.SC2Mod`.

The primary agent handles tasks by default. Delegate to a native subagent, CLI or MCP worker only with explicit user permission for the current task.

## Independent workspace and execution scope

This directory owns its Git, ignores, tools, skills and suite docs. Relative user inputs and project.source_mod resolve against it; development projects come from config.

| Request | Action/validation |
|---|---|
| Query/explanation/read-only research | Read targeted evidence and answer; no maintenance ceremony |
| Documentation/local tool changes | Relevant links, skill entry or regressions; docs/tools scope |
| One existing text entry or unit field | Verify the actual reference or effective value and read back the edit. Check the scope of shared keys or inherited values before editing. |
| Mod/map changes spanning components | Select checks for the affected components. Use `--scope mod` on the explicit target when broad static coverage is needed. |
| Shared tools/full tests | Tool/docs plus necessary actual target checks; without project run tools and docs separately |
| Deployment/recovery | Perform when requested/needed within authorization; keep path protections and recovery |

Reuse unchanged rules/evidence. Recheck changed source/config/implementation, preserving freshness and prepublication checks. Do not rerun passing checks with identical inputs without a reason. Report scope. Execute directly with sufficient information; plan when substantial choices require it.

The workspace develops mods/maps; it does not provide whole-project translation, translation knowledge bases, automatic UI extraction or encyclopedia generation. Development string-key/anchor/encoding maintenance stays with sc2-localization and local tools. Bilingual agent usage does not change that boundary.
