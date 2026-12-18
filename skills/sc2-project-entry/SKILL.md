---
name: sc2-project-entry
description: StarCraft II mod and campaign planning and implementation entry point. Use for SC2Mod/SC2Map, mission objective design, catalog XML, Galaxy, triggers, actors, localization, terrain, map expansion, scene composition, or Editor handoff.
---

# SC2 Project Entry (Unified Router)

## User language

Follow [the shared language policy](../../wiki/guides/agent-language.en.md). Read the personal preference only when needed; explicit user language wins, then a fixed preference, the user's natural language, and system language. Pass the chosen `--ui-language en` or `--ui-language zh-CN` to public tools. Keep skill IDs, commands, object IDs and lifecycle labels unchanged. UI language is independent of SC2 `--locale`; explain original technical references in the user's language. Do not create duplicate translated skills.

## When to Use

For disposable Components copies, follow [temporary copy management](../../docs/agents/project-data.en.md#temporary-copies). Allocate one task with `tools/runtime-storage.py start`, keep candidates together and finish only after all consumers exit. Keep unique work and rollback data outside disposable directories.

Load this skill for SC2 mod or campaign implementation. Read `agent-config.json` when project paths matter and `AGENTS.md` for repository rules. For documentation or tool-only maintenance, use the relevant file directly. Specialist skills (galaxy-scripting, catalog-xml, map-triggers, tools-validation, editor-handoff, etc.) provide the task-specific detail.

When the user supplies a primary Components `.SC2Mod` folder path and asks to initialize or select a project, run `python tools/init-project.py "<path>"` directly. Do not ask the user to edit `agent-config.json` or list dependencies. Ask for extra paths only if the tool cannot infer a nonstandard layout. After initialization, verify the project-specific identity from evidence; never guess a Bank name, Library ID, script block, or code prefix.

If initialization reports an unresolved official dependency, route to [official CASC dependency diagnosis](../../wiki/reference/official-casc-cache.en.md#unresolved-official-dependencies-during-initialization) before asking the user to supply components or accept incomplete initialization.

## Project Rules

`AGENTS.md` owns editing scope and Galaxy/XML constraints. Read `agent-config.json` for the selected project and paths, then verify its identity from the actual source. Use the relevant specialist skill for detailed implementation rules; do not maintain a second copy here.

## Task Routing

For resource discovery, cross-file references, change impact or Galaxy calls, use [sc2-graph](../sc2-graph/SKILL.md) on demand. Skip graph setup for simple field changes and effective values.

First [check Data Editor coverage](../sc2-catalog-xml/SKILL.md#implementation-choice) for each gameplay effect, including repairs. Prefer Catalog data wherever reliable. Route the remaining coordination to [editable trigger GUI](../sc2-map-triggers/SKILL.md). This order applies to production maps, mods and their candidates. [Isolated test maps](../sc2-map-triggers/references/gui-first.md#test-maps) may use Custom Script without a separate request.

Choose the matching row in [task routing](references/task-routing.md) and load only the relevant specialist. For recurring issues use `python tools/sc2.py start --query KEY`. Before adding Catalog IDs, check declarations with `python tools/sc2.py find-id ID --family Unit` (choose the actual family). See [SC2 CLI](../../tools/README.md).

The supplied map identifies the map task target even when agent-config.json selects a different mod. Resolve paths and preserve Hub task ownership before opening the project.

**Offline first.** Use editable source → offline generation, checks and task-required runtime acceptance. Diagnose unsupported generation and attempt an evidence-backed generator extension before Editor fallback; validate the repair and resume offline work. Enter the Editor for an explicit native request, specific Editor acceptance, missing native evidence or a documented blocker after that attempt. Try `agent-desktop`, then `computer-use` on the same authorized target. Stop once the task's evidence is sufficient. The [validation skill](../sc2-tools-validation/SKILL.md) owns the route decision.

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
- Native Components saves use the authorized Editor handoff. Verify the saved change by reopening the exact target. Hand off only the blocked step if both controllers fail.

## Sibling Dependency Mods
Do not infer active dependencies by enumerating sibling folders under `Mods/`. Start at the primary mod, use `ComponentList.SC2Components` to locate its info component, read `<Dependencies>`, and recursively repeat for each locally resolved component mod. Presence on disk alone does not prove a dependency is active.

## Project identity and reference scope

Read project identity and naming from the actual configured source; preserve existing interfaces and use unique names for new projects. Historical prefixes, Bank names and deploy paths are examples, not defaults. Inactive exports provide reference evidence only; see `sc2-catalog-xml` for extraction limits.
