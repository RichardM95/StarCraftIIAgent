---
name: sc2-project-entry
description: StarCraft II mod and campaign planning and implementation entry point. Use for SC2Mod/SC2Map, mission objective design, catalog XML, Galaxy, triggers, actors, localization, terrain, map expansion, scene composition, or Editor handoff.
---

# SC2 Project Entry (Unified Router)

## User language

Follow [the shared language policy](../../wiki/guides/agent-language.en.md). Read the personal preference only when needed; explicit user language wins, then a fixed preference, the user's natural language, and system language. Pass the chosen `--ui-language en` or `--ui-language zh-CN` to public tools. Keep skill IDs, commands, object IDs and lifecycle labels unchanged. UI language is independent of SC2 `--locale`; explain original technical references in the user's language. Do not create duplicate translated skills.

## When to Use

Load this skill for SC2 mod or campaign implementation. Read `agent-config.json` when project paths matter and `AGENTS.md` for repository rules. For documentation or tool-only maintenance, use the relevant file directly. Specialist skills (galaxy-scripting, catalog-xml, map-triggers, tools-validation, editor-handoff, etc.) provide the task-specific detail.

When the user supplies a primary Components `.SC2Mod` folder path and asks to initialize or select a project, run `python tools/init-project.py "<path>"` directly. Do not ask the user to edit `agent-config.json` or list dependencies. Ask for extra paths only if the tool cannot infer a nonstandard layout. After initialization, verify the project-specific identity from evidence; never guess a Bank name, Library ID, script block, or code prefix.

If initialization reports an unresolved official dependency, route to [official CASC dependency diagnosis](../../wiki/reference/official-casc-cache.en.md#unresolved-official-dependencies-during-initialization) before asking the user to supply components or accept incomplete initialization.

## Project Rules

`AGENTS.md` owns editing scope and Galaxy/XML constraints. Read `agent-config.json` for the selected project and paths, then verify its identity from the actual source. Use the relevant specialist skill for detailed implementation rules; do not maintain a second copy here.

## Task Routing

For resource discovery, cross-file references, change impact or Galaxy calls, use [sc2-graph](../sc2-graph/SKILL.md) on demand. Skip graph setup for simple field changes and effective values.

After reading this skill, route to the appropriate deep skill based on the task. Sub-skills under `skills/galaxy/` and `skills/sc2data/` are loaded after the corresponding top-level router skill.
The supplied map identifies the map task target even when agent-config.json selects a different mod. Resolve paths and preserve Hub task ownership before opening the project.

<!-- eval:offline-route -->
**Offline first.** Use editable source → offline generation, checks and task-required runtime acceptance. Diagnose unsupported generation and attempt an evidence-backed generator extension before Editor fallback; validate the repair and resume offline work. Enter the Editor for an explicit native request, specific Editor acceptance, missing native evidence or a documented blocker after that attempt. Try `agent-desktop`, then `computer-use` on the same authorized target. Stop once the task's evidence is sufficient. The [validation skill](../sc2-tools-validation/SKILL.md) owns the route decision.
<!-- /eval:offline-route -->

<!-- eval:map-routing -->

| Requested outcome | Primary skill | First effective action |
|---|---|---|
| Analyze or build a Boss encounter, including its health bar, attack rotation, phases or rewards | [sc2-boss-encounters](../sc2-boss-encounters/SKILL.md) | Identify the encounter entry, Boss unit and resolution on the explicit map |
| Design or revise optional objectives around each mission's challenge | [sc2-map-triggers](../sc2-map-triggers/SKILL.md) | Inspect what the challenge changes on each target map, then follow [optional objective design](../sc2-map-triggers/references/map-adaptation.md#design-optional-objectives-around-the-challenge) |
| Query/create/modify GUI events, conditions, actions, variables or objectives | sc2-map-triggers | sc2_trigger_context on the explicit project |
| Check offline GUI generation support or locate an unsupported declaration | [sc2-tools-validation](../sc2-tools-validation/SKILL.md) | Scan the explicit map or mod and its active dependencies before choosing build or Editor validation |
| Terrain, expansion, placed units/doodads, create/move regions or pathing | sc2-terrain-editing | capabilities, then inspect/select the actual map |
| Complete an objective on entry into an existing region | sc2-map-triggers | Query and uniquely bind the existing region |
| Move a spawn point, create/move a region or place a unit, then implement or check its mission behavior | sc2-terrain-editing then sc2-map-triggers | Hand off the working copy and bound IDs after placement changes, then refresh trigger context on that copy |
| Diagnose behavior of an already placed mission object | sc2-map-triggers | Read logic first; load terrain skill if placement is implicated |
| Existing handwritten Galaxy / wave conversion / unit data | sc2-galaxy-scripting / sc2-attack-wave-scaling / sc2-catalog-xml | Verify handwritten entry / wave source / active effective definitions |

<!-- /eval:map-routing -->

<!-- eval:terrain-handoff -->
The handoff includes the working copy path, changed components, object or region names and IDs, and evidence scope. Terrain writes change resource fingerprints. Re-read context before generating GUI candidates. A missing/ambiguous resource needs the actual target's candidates. For existing-resource requests, inspect it read-only before authoring behavior.
<!-- /eval:terrain-handoff -->

| Task type | Load next skill | Wiki page |
|---|---|---|
| Export/adapt bilingual roguelike talent lists as Excel, inspect UserData or static GUI registrations | [肉鸽天赋清单导出](../sc2-roguelike-talent-export/SKILL.md) | Project-local export mapping and diagnostics |
| Design or implement roguelike mechanics, audit passive entries across forms, diagnose draw/shop/reward/restore paths, compare balance | [SC2肉鸽机制专用技能](../sc2-roguelike-mechanics/SKILL.md) | `wiki/implementation/bank-system.md` for restoration |
| Icon, portrait or battlefield unit appearance design | [SC2美术入口](../sc2-art/SKILL.md) | Icon, portrait and unit Actor art specialists |
| Catalog IDs, editor names, player names and tooltip wording | [数据命名与说明](../sc2-data-naming-and-text/SKILL.md) | SCORE reference cases; target effective values |
| Writing/editing Galaxy script | `sc2-galaxy-scripting` | `wiki/implementation/galaxy-gotchas.md`, `wiki/reference/galaxy-language.md` |
| Writing/editing mod XML (units, abilities, behaviors, effects, weapons, upgrades, validators, footprints) | `sc2-catalog-xml` | `wiki/implementation/xml-patterns.md`, `wiki/implementation/xml-patterns/catalog-rules.md` |
| Extracting, validating or publishing custom unit data chains between mods | `sc2-unit-migration` | `wiki/guides/unit-migration.md`, `wiki/guides/unit-migration.en.md` |
| Deep actor work (CActorUnit/Action/Model/Beam/Sound, VFX/audio, texture swaps, morph transitions, inactive-XML extraction) | `sc2-actor-system` | `wiki/reference/actors.md`, `wiki/implementation/xml-patterns/editor-roundtrip-and-actors.md` |
| Bank system, campaign persistence, mission saves, unlocks | `sc2-bank-system` | `wiki/implementation/bank-system.md`, `wiki/reference/galaxy-bank.md` |
| Localization (GameStrings/ObjectStrings/TriggerStrings), string anchors, blank editor names, GameHotkeys | `sc2-localization` | `wiki/implementation/localization.md` |
| Supplementary local/MCP tools, official assets, editor warnings, bounded DeepSeek sub-tasks | `sc2-shared-tools` | `wiki/guides/shared-tools.md` |
| Choose verification, run static or packaged tests, assess evidence | `sc2-tools-validation` | `wiki/guides/offline-testing.md`, `wiki/implementation/testing-feedback-workflow.md` |
| Open the Editor, save native Components, or verify an action in the Editor | `sc2-editor-handoff` | `wiki/guides/editor-handoff.md` |
| Attack wave scaling, AI personality wave migration | `sc2-attack-wave-scaling` | `skills/sc2-attack-wave-scaling/references/ai-personality-to-gui-triggers.md` |

## Specialist Routing

After loading `sc2-galaxy-scripting` or `sc2-catalog-xml`, use that skill's own sub-skill table for the specific Galaxy API or catalog family.

## Large Lookup Sources (do NOT read start-to-finish)

- `DataEditorXML/*.txt` — selected catalog dumps already covered by the graph; grep one identified file for exact fields
- `DataEditorXML/SC2GameDataComponents/` — query with `tools/sc2-reference-query.py`, restricting family, component, and area
- Project `runtime/catalog/` (or external reference cache) — query with `tools/sc2-catalog-query.py`
- `wiki/reference/triggers-native/` — native function signatures
- Git history (`git log -n <N> -- <path>`) for historical provenance

## Editor-dependent operations and acceptance

- Opening and saving Blizzard maps (requires SC2 account login)
- Terrain and map adaptation: load `sc2-terrain-editing` and query current capabilities for the explicit map. It owns supported copy editing, controlled Editor experiments and operation-specific evidence. Authorized, verifiable GUI control may perform Editor steps; request user action only for unavailable steps.
- Cutscenes and cinematics
<!-- eval:native-save -->
- Native Components saves use the authorized Editor handoff. Verify the saved change by reopening the exact target. Hand off only the blocked step if both controllers fail.
<!-- /eval:native-save -->

## Chinese Task Knowledge (Merged)

Distilled from `references/project-and-sources.md` and `references/source-caveats.md`. No external network or game-run verification was performed.

### Sibling Dependency Mods
Do not infer active dependencies by enumerating sibling folders under `Mods/`. Start at the primary mod, use `ComponentList.SC2Components` to locate its info component, read `<Dependencies>`, and recursively repeat for each locally resolved component mod. Presence on disk alone does not prove a dependency is active.

### Project identity and reference scope

Read project identity and naming from the actual configured source; preserve existing interfaces and use unique names for new projects. Historical prefixes, Bank names and deploy paths are examples, not defaults. Inactive exports provide reference evidence only; see `sc2-catalog-xml` for extraction limits.

## Tool Commands

Use `tools/README.md` and each tool's `--help` for current commands and arguments. Project paths come from `agent-config.json`; sample data stays under this workspace's `DataEditorXML/SC2GameDataComponents/`.

## Implementation Workflow

<!-- eval:first-query -->
1. **Choose the first query:** For GUI triggers start with trigger context on the explicit map. For existing regions bind the unique resource there. After a placement change refresh context on the same copy. Load Catalog evidence when a task needs effective unit data, fields or overrides.
2. **Catalog changes:** Record object, parent, field/index, inherited value and intended override. Query the active dependency graph, refresh a stale index once, then inspect the relevant XML. Incomplete dependencies permit only explicitly requested partial read-only investigation. Use reference examples for field shape and reuse unchanged evidence.
<!-- /eval:first-query -->
3. **Project-unique IDs:** Make variants with project-unique IDs; only override same-name vanilla IDs when the user explicitly asks for a global change. Sync check gameplay, production entry, presentation, and localization chain.
4. **Edit component source:** Do not hand-edit `publish/`, auto-generated `MapScript.galaxy`, or compiled library output. Respect the current project's hand-authored script entry points.
5. **Choose validation by impact:** For a local text or unit field edit, use the [focused readback checks](../sc2-tools-validation/SKILL.md#focused-readback) and report the observed change. Check affected references before editing a shared key or parent. Use offline runtime or native Editor acceptance when the requested outcome requires that evidence.
6. **Record decisions:** Resolve project paths with `python tools/project-paths.py`; durable project facts go to docs/design/ or docs/implementation/ there, with design sources in docs/sources.md. Only reusable, sourced findings enter the suite wiki. Ordinary queries need no persistent record; see [project data](../../docs/agents/project-data.md).

## Offline-first routing

Follow [offline testing](../../wiki/guides/offline-testing.md) before Editor handoff. Prefer `sc2_validate_run_test` for map runtime tests; ordinary static checks launch no application. Editor acceptance is optional and requires its own observed evidence.
