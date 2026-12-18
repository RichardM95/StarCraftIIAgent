# AGENTS.md — workspace entry

[中文](AGENTS.md)
<!-- translation-source: AGENTS.md; sha256: a969a3ee51f4db081936b86fbdd4bd679c6388cbc42361028923d4b44835dfe3 -->
## Offline-first authoring and validation

For disposable Components copies, allocate one directory per task with `python tools/runtime-storage.py start "<name>" --purpose development --ui-language en`. Use `validation`, `offline-test` or `diagnostics` where appropriate. Keep related candidates together. After delivery and all readers have finished, run `finish <id>` with `--failed` on failure. Store only reproducible material and use `pin <id>` before finishing to retain it. Historical directories are inventory-only. See [temporary copies](docs/agents/project-data.en.md#temporary-copies).

Generate offline, check and run as needed. Edit GUI source and use CLI or MCP for queries and previews. Use `sc2_validate_run_test` to build, package and launch maps. Diagnose and extend unsupported generation first, then run regressions and recheck the project. Explain any remaining blocker or missing native evidence before handoff through `agent-desktop` then `computer-use`. Explicit native requests and Editor acceptance can go directly to handoff. Stop when offline evidence suffices. See [offline testing](wiki/guides/offline-testing.en.md).

`Editor accepted` is an optional branch. An offline run may advance from `static validation passed` directly to scoped `packaged runtime passed`, without claiming Editor acceptance. Ledgers with `Validation Route: offline` require `Offline Validation` and runtime evidence; legacy ledgers default to `editor`.


**Author: 扯蛋虾米.** Unified attribution: [AUTHORS](AUTHORS.en.md).

AGENTS.md is the authoritative rule entry. Read agent-config.json when paths matter; route domain reading through [wiki/index](wiki/index.en.md), opening [catalog](wiki/catalog.en.md) only if needed. README is the human overview; wiki/reference/editor-guide.md contains Editor workflow notes (Chinese original).

## User language

Follow [language selection](wiki/guides/agent-language.en.md): explicit instruction → fixed personal preference → current user's natural language → system default. Inspect preferences read-only with tools/agent-language.py --json when needed. Code, paths and quotes do not switch language. Pass --ui-language en or zh-CN to tools. Read usage pages in the selected language; skills/technical rules retain one source and are explained in the selected language. UI language never changes SC2 --locale, config, IDs or exact acceptance labels. Ordinary queries do not save preferences.

## Project and editing rules

When given a primary Components .SC2Mod directory and asked to initialize/select, run `python tools/init-project.py "<primary-mod-components-path>"` directly. It infers SC2/Mods/Maps, resolves recursive dependencies and writes agent-config.json. Do not require manual JSON editing. Ask only for missing paths that cannot be derived from a nonstandard layout. Verify project identity from the chosen component; never guess Bank, Library ID or prefixes.

For known local CASC paths, prefer `python tools/sc2-official-cache.py extract --asset "<virtual-path>" --output "<new-file>" --ui-language en` with bundled native x64 CascLib. Keep the MCP managed library separate. See [local CASC](wiki/reference/official-casc-cache.en.md).

For unresolved official components during initialization, follow [official CASC dependency diagnosis](wiki/reference/official-casc-cache.en.md#unresolved-official-dependencies-during-initialization) to check built-in sources and cache coverage. A component absent from the cache is not evidence that the game lacks the dependency. Restore tool-readable evidence, then retry strict initialization.

After initialization follow project.source_mode: in_place edits the configured primary source; workspace_copy edits project.source_mod, resolved relative to the workspace or absolute. Missing copy stops writes. Deploy using tools/deploy-mod.py in the verified direction. Never edit publish/.

Confirm hand-written Galaxy entry points/include order from current Triggers. Edit only hand-written source, never Lib*.galaxy, MapScript.galaxy or other generated output.

Suite wiki/ stores reusable rules/references. Project design, mechanisms and cross-session issues belong in project data located by tools/project-paths.py. Update current topic facts; record necessary decisions/reasons rather than change histories. Link canonical pages; omit redundant file lists, test output, issue details or commit hashes from decision logs. Git holds history.

The Editor route follows reported → root cause confirmed → source fixed → static validation passed → Editor accepted → packaged runtime passed. Before numeric changes record local object, parent, inherited value and intended override. Before text edits identify world hover, selection panel, command card, tooltip or Editor text. Report only the exact highest proven gate. Static checks cannot establish Editor accepted without reload/save evidence or packaged runtime passed without in-game steps/results.

Check local evidence first. When searches stall, try another source and ask only if a material fact remains missing. Ingest project design into docs/design/ with provenance in docs/sources.md after selecting a project. Only reusable findings with scope/evidence enter suite wiki/.

When design and implementation disagree, use the [evidence rules](docs/agents/retrospective.en.md#when-design-and-implementation-disagree) to distinguish implemented behavior, pending verification and superseded proposals. Check editable source and matching acceptance evidence before deciding whether documentation, tests or implementation need work. A historical proposal alone does not justify editing game content.

## Repository purpose and routes

For SC2 asset discovery, cross-file references, impact or Galaxy call chains, start with [sc2-graph](skills/sc2-graph/SKILL.md). Keep direct edits and effective values with domain tools. Use CodeGraph for toolkit code.

Implementation tasks load skills/sc2-project-entry/SKILL.md, then relevant specialists. Documentation/tool maintenance reads only relevant rules/files. Local AGENTS.md, config, skills and tool --help/source are the contract; global skills only locate this workspace. [Issue tracking](docs/agents/issue-tracker.en.md), [domain docs](docs/agents/domain.en.md) and [research](docs/agents/research.en.md) define their respective workflows.

The selected project comes from local config; only absence means unselected. Inspect actual config/Triggers/component identity. No fixed campaign, Bank, library or prefix is assumed.

Use DesignDocument.md for general capability sources and wiki/log.md for reusable decisions.

For patch-helper os error 206 or string replacement failures, follow wiki/implementation/agent-context-efficiency.md (English technical reference). Use precise replacements, preserve encoding/newlines and run affected tools/docs/mod checks.

## Rules before code changes

For new work, changes, fixes and refactors, [check the Data Editor first](skills/sc2-catalog-xml/SKILL.md#implementation-choice). Prefer Catalog data for every part it can implement reliably. Before using triggers, identify the data chain checked, its specific gap and the remaining GUI responsibility. Apply each benefit once.

**Production maps, mods and changes intended for them** must use editable trigger GUI for logic beyond Catalog data. Follow the [GUI guide](skills/sc2-map-triggers/references/gui-first.md) through project definitions, native GUI, custom GUI definitions, editable XML and tool repairs. Report unresolved operations and finish independent work. Never bypass this rule through script expressions, hidden nodes or standalone Galaxy. Convert affected legacy logic to data or GUI and preserve unrelated scripts.

**Dedicated test maps may use Custom Script without a separate request.** Follow the [test map boundary](skills/sc2-map-triggers/references/gui-first.md#test-maps). Production changes in a test copy still follow production rules. Exclude test injections before merging, audit against the production baseline and verify the implementation being delivered.

Group and localize additions. Regenerate the baseline from current Triggers and compare ordering and script changes. For direct XML edits run the [audit](wiki/guides/trigger-author.md#gui-脚本审计) with the original baseline.

Production maps call exported mod GUI actions as the conservative handoff practice. Check generated calls; the [Editor evidence boundary](wiki/reference/trigger-knowledge.en.md#editor-behavior-evidence-boundary) distinguishes practice from proven linker behavior.

Before XML edits run tools/sc2-catalog-query.py; inspect exact exports or tools/sc2-reference-query.py for field shapes. Names/IDs are case-sensitive; samples do not prove active loading. Validate actual changed components; tools/docs use their own scopes.

When adding or changing Catalog text, use the target locale's `GameStrings.txt` for player text and `ObjectStrings.txt` for Data Editor text. Follow [sc2-localization](skills/sc2-localization/SKILL.md) to verify effective references, audit before handoff, and restore missing entries after an Editor save.

Follow the [data naming and player text skill](skills/sc2-data-naming-and-text/SKILL.md) when writing, revising, or reviewing player-facing descriptions for talents, abilities, upgrades, buttons, and status effects.

XML comments/attributes use ASCII. AbilAutoCmd is not a valid SC2 button type; CBehaviorBuff does not support InitEffect. Pure-comment Catalog files are rejected. Check existing dependencies for validators/entities before adding duplicates.

Galaxy locals belong at the start of the function, before executable statements. Conservatively use while and explicit assignment (i = i + 1); this is a workspace policy, not proof all other syntax is invalid. Query target language/API/generated evidence. Include relative paths without extensions, such as include "Scripts/MyScript". Write test scripts in the editable source of the isolated test map. Generated MapScript.galaxy and Lib*.galaxy remain read-only.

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

**Multi-item work and resumption.** Track original requests and revisions using [per-item delivery](skills/sc2-tools-validation/SKILL.md#multi-item-delivery). Resume unfinished work first. Distinguish candidates, source integration, deployment and observed acceptance. Identify blockers and untested cases. Leave deferred or cancelled work alone unless the user reopens it or new evidence warrants review.

Reuse unchanged rules/evidence. Recheck changed source/config/implementation, preserving freshness and prepublication checks. Do not rerun passing checks with identical inputs without a reason. Report scope. Execute directly with sufficient information; plan when substantial choices require it.

The workspace develops mods/maps; it does not provide whole-project translation, translation knowledge bases, automatic UI extraction or encyclopedia generation. Development string-key/anchor/encoding maintenance stays with sc2-localization and local tools. Bilingual agent usage does not change that boundary.
