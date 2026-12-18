# Task routing

| Requested outcome | Primary skill | First effective action |
|---|---|---|
| Find assets, providers, cross-file declarations, impact or Galaxy callers | [sc2-graph](../../sc2-graph/SKILL.md) | Select search/resolve, references/explore/impact or symbols/trace on the explicit project. Skip for single effective values. |
| Reconcile design, tests and current behavior | [Evidence rules](../../../docs/agents/retrospective.en.md#when-design-and-implementation-disagree) | Resolve project data with `tools/project-paths.py`. Compare the current editable source and effective dependencies with the latest matching test and its scope. Update the topic and its index together. |
| Analyze or build a Boss encounter, including its health bar, attack rotation, phases or rewards | [sc2-boss-encounters](../../sc2-boss-encounters/SKILL.md) | Identify the encounter entry, Boss unit and resolution on the explicit map |
| Design or revise optional objectives around each mission's challenge | [sc2-map-triggers](../../sc2-map-triggers/SKILL.md) | Inspect what the challenge changes on each target map, then follow [optional objective design](../../sc2-map-triggers/references/map-adaptation.md#design-optional-objectives-around-the-challenge) |
| Query, create, repair, refactor or convert triggers, variables or objectives | [sc2-map-triggers](../../sc2-map-triggers/SKILL.md) | sc2_trigger_context on the explicit project, then [GUI-first conversion and audit](../../sc2-map-triggers/references/gui-first.md) |
| Check offline GUI generation support or locate an unsupported declaration | [sc2-tools-validation](../../sc2-tools-validation/SKILL.md) | Scan the explicit map or mod and its active dependencies before choosing build or Editor validation |
| Terrain, expansion, placed units/doodads, create/move regions or pathing | sc2-terrain-editing | capabilities, then inspect/select the actual map |
| Complete an objective on entry into an existing region | sc2-map-triggers | Query and uniquely bind the existing region |
| Move a spawn point, create/move a region or place a unit, then implement or check its mission behavior | sc2-terrain-editing then sc2-map-triggers | Hand off the working copy and bound IDs after placement changes, then refresh trigger context on that copy |
| Diagnose behavior of an already placed mission object | sc2-map-triggers | Read logic first; load terrain skill if placement is implicated |
| Inspect handwritten Galaxy or script an isolated test map / wave conversion / unit data | sc2-galaxy-scripting / sc2-attack-wave-scaling / sc2-catalog-xml | Verify handwritten entry / wave source / active effective definitions |


The handoff includes the working copy path, changed components, object or region names and IDs, and evidence scope. Terrain writes change resource fingerprints. Re-read context before generating GUI candidates. A missing/ambiguous resource needs the actual target's candidates. For existing-resource requests, inspect it read-only before authoring behavior.

| Task type | Load next skill | Wiki page |
|---|---|---|
| Export/adapt bilingual roguelike talent lists as Excel, inspect UserData or static GUI registrations | [肉鸽天赋清单导出](../../sc2-roguelike-talent-export/SKILL.md) | Project-local export mapping and diagnostics |
| Design or implement roguelike mechanics, audit passive entries across forms, diagnose draw/shop/reward/restore paths, compare balance | [SC2肉鸽机制专用技能](../../sc2-roguelike-mechanics/SKILL.md) | `wiki/implementation/bank-system.md` for restoration |
| Icon, portrait or battlefield unit appearance design | [SC2美术入口](../../sc2-art/SKILL.md) | Icon, portrait and unit Actor art specialists |
| M3 model creation, Blender export, materials, mounts, muzzle alignment, animation, portrait rig or model crash | [模型制作与验收](../../sc2-m3-modeling/SKILL.md) | Start with the relevant reference and trace the active Actor and Model |
| Catalog IDs, editor names, player names and tooltip wording | [数据命名与说明](../../sc2-data-naming-and-text/SKILL.md) | SCORE reference cases; target effective values |
| Galaxy diagnosis or [isolated test map scripting](../../sc2-map-triggers/references/gui-first.md#test-maps) | `sc2-galaxy-scripting` | `wiki/implementation/galaxy-gotchas.md`, `wiki/reference/galaxy-language.md` |
| Writing/editing mod XML (units, abilities, behaviors, effects, weapons, upgrades, validators, footprints) | `sc2-catalog-xml` | `wiki/implementation/xml-patterns.md`, `wiki/implementation/xml-patterns/catalog-rules.md` |
| Extracting, validating or publishing custom unit data chains between mods | `sc2-unit-migration` | `wiki/guides/unit-migration.md`, `wiki/guides/unit-migration.en.md` |
| Deep actor work (CActorUnit/Action/Model/Beam/Sound, VFX/audio, texture swaps, morph transitions, inactive-XML extraction) | `sc2-actor-system` | `wiki/reference/actors.md`, `wiki/implementation/xml-patterns/editor-roundtrip-and-actors.md` |
| Bank system, campaign persistence, mission saves, unlocks | `sc2-bank-system` | `wiki/implementation/bank-system.md`, `wiki/reference/galaxy-bank.md` |
| Localization (GameStrings/ObjectStrings/TriggerStrings), string anchors, blank editor names, GameHotkeys | `sc2-localization` | `wiki/implementation/localization.md` |
| Supplementary local/MCP tools, official assets, editor warnings | `sc2-shared-tools` | `wiki/guides/shared-tools.md` |
| Choose verification, run static or packaged tests, assess evidence | `sc2-tools-validation` | `wiki/guides/offline-testing.md`, `wiki/implementation/testing-feedback-workflow.md` |
| Open the Editor, save native Components, or verify an action in the Editor | `sc2-editor-handoff` | `wiki/guides/editor-handoff.md` |
| Attack wave scaling, AI personality wave migration | `sc2-attack-wave-scaling` | `skills/sc2-attack-wave-scaling/references/ai-personality-to-gui-triggers.md` |
