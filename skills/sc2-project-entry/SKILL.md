---
name: sc2-project-entry
description: StarCraft II mod and campaign planning and implementation entry point. Use for SC2Mod/SC2Map, mission objective design, catalog XML, Galaxy, triggers, actors, localization, terrain, map expansion, scene composition, or Editor handoff. 星际 2 模组与战役开发统一技能入口和任务路由器。
---

# SC2 Project Entry (Unified Router)

## When to Use

Load this skill for SC2 mod or campaign implementation. Workspace-wide rules—language selection, project initialization (`tools/init-project.py`), CASC dependency diagnosis, editing/compiled boundaries, temporary copy storage (`tools/runtime-storage.py`), and offline-first acceptance—are owned by [AGENTS.md](../../AGENTS.md) ([English](../../AGENTS.en.md)); do not maintain duplicate copies here.

- Each skill retains a single canonical source (no duplicate translated skill copies) and is explained in the user's chosen language per [agent-language.en.md](../../wiki/guides/agent-language.en.md).
- For documentation or tool-only maintenance, read the relevant files directly without loading specialist SC2 skills.
- Read `agent-config.json` when project paths matter, then verify project identity from the actual configured source and Triggers.

## Task Routing

Use [the registry](../../integrations/CAPABILITIES.json) for workflow IDs, topic paths and supported operations. Separate game abilities from skill maintenance. Resolve each intent in mixed requests, then deduplicate checks. A keyword suggestion alone never authorizes a write. Read the relevant knowledge topic directly; do not reload its parent workflow.

For an explicit edit, include necessary changes with verified local scope. Check shared consumers before changing paired fields. Stop for a decision on changes to unrelated gameplay, shared systems, major design changes or irreversible operations. Read-only requests never imply edits.

1. **Asset/impact discovery:** Use [sc2-graph](../sc2-graph/SKILL.md) on demand for cross-file references, providers, change impact, or Galaxy call chains. Skip graph setup for simple single-field edits or effective-value lookups.
2. **Implementation order:** First [check Data Editor coverage](../sc2-catalog-xml/SKILL.md#implementation-choice) for every gameplay change (including fixes). Prefer Catalog data wherever reliable; route remaining logic to [editable trigger GUI](../sc2-map-triggers/SKILL.md). [Isolated test maps](../sc2-map-triggers/references/gui-first.md#test-maps) may use Custom Script without separate approval.
3. **Select specialist:** Choose the matching row in [task routing](references/task-routing.md) and load only the relevant specialist. For recurring issues run `python tools/sc2.py start --query KEY`; before adding Catalog IDs check declarations with `python tools/sc2.py find-id ID --family Unit` (using the actual family). See [SC2 CLI](../../tools/README.md).
4. **Explicit map precedence:** An explicitly supplied map identifies the map task target even when `agent-config.json` selects a different mod. Resolve paths and preserve Hub task ownership before opening the project.
5. **Validation route:** Follow the offline-first route in [AGENTS.md](../../AGENTS.md); [sc2-tools-validation](../sc2-tools-validation/SKILL.md) owns validation selection and [sc2-editor-handoff](../sc2-editor-handoff/SKILL.md) owns native Editor operations (`agent-desktop` → `computer-use`).

## Specialist Routing

After loading a router skill, follow its own sub-skill table for family-level detail:
- [sc2-galaxy-scripting](../sc2-galaxy-scripting/SKILL.md) → `skills/galaxy/galaxy-*/index.md`
- [sc2-catalog-xml](../sc2-catalog-xml/SKILL.md) → `skills/sc2data/sc2data-*/index.md`
- [sc2-art](../sc2-art/SKILL.md) → `sc2-icon-art`, `sc2-unit-portrait`, `sc2-unit-actor-art`, `sc2-m3-modeling`
- [sc2-shared-tools](../sc2-shared-tools/SKILL.md) → supplementary CLI/MCP operations and [sc2-official-assets](../sc2-official-assets/SKILL.md)

## Large Lookup Sources (do NOT read start-to-finish)

- `DataEditorXML/*.txt` — selected catalog dumps already covered by the graph; grep one identified file for exact fields
- `DataEditorXML/SC2GameDataComponents/` — query with `tools/sc2-reference-query.py`, restricting family, component, and area
- Project `runtime/catalog/` (or external reference cache) — query with `tools/sc2.py graph query`
- `wiki/reference/triggers-native/` — native function signatures
- Git history (`git log -n <N> -- <path>`) for historical provenance

## Sibling Dependency Mods & Project Identity

- **Recursive dependencies only:** Do not infer active dependencies by listing sibling folders under `Mods/`. Start at the primary mod, read `ComponentList.SC2Components` to locate its info component, parse `<Dependencies>`, and recursively repeat for each locally resolved component mod. Presence on disk alone never proves active loading.
- **Evidence-based identity:** Read project identity, Library IDs, Bank names, and prefixes from the actual configured source; preserve existing interfaces and use unique names for new projects. Historical names and inactive exports are reference evidence only.
