# Task Routing

Select the matching row and load only the relevant specialist skill.

## Core Data, Art & Text

| Domain / Task | Primary Skill | First Effective Action & Key Reference |
|---|---|---|
| Find assets, providers, cross-file declarations, impact, numeric/range solving, mixed-task routing, or Galaxy callers | [sc2-graph](../../sc2-graph/SKILL.md) | Use `sc2_graph_route` / `sc2_graph_prepare`, `search`/`resolve`, `references`/`explore`/`impact`, `solve`/`mechanism`, or `symbols`/`trace` on the explicit project ([SC2Graph guide](../../../tools/SC2GRAPH.md)). Skip setup for single effective values. |
| Write or edit mod XML (units, abilities, behaviors, effects, weapons, upgrades, validators, footprints) | [sc2-catalog-xml](../../sc2-catalog-xml/SKILL.md) | Use `sc2_graph_explain` for effective fields and `sc2_graph_effective_references` for inherited references (`wiki/implementation/xml-patterns.md`, `catalog-rules.md`). |
| Deep actor work (`CActorUnit`/Action/Model/Beam/Sound, VFX/audio, texture swaps, morph transitions, inactive extraction) | [sc2-actor-system](../../sc2-actor-system/SKILL.md) | Query active effective actor chain (`wiki/reference/actors.md`, `editor-roundtrip-and-actors.md`). |
| Extract, validate, or publish custom unit data chains or merge mod layers | [sc2-unit-migration](../../sc2-unit-migration/SKILL.md) | Audit dependency conflicts and unit closure first (`wiki/guides/unit-migration.md`). |
| Official Blizzard assets, CASC paths, and read-only extraction | [sc2-official-assets](../../sc2-official-assets/SKILL.md) | Verify virtual path and extract via `tools/sc2-official-cache.py` (`wiki/reference/official-casc-cache.md`). |
| Icon, portrait, or battlefield unit appearance design | [sc2-art](../../sc2-art/SKILL.md) | Route to `sc2-icon-art`, `sc2-unit-portrait`, or `sc2-unit-actor-art` by deliverable. |
| M3 model creation, Blender export, materials, mounts, muzzle alignment, animations, portrait rigs, or model crashes | [sc2-m3-modeling](../../sc2-m3-modeling/SKILL.md) | Start with the matching reference and trace the active Actor and Model. |
| Catalog IDs, editor names, player names, and tooltip wording | [sc2-data-naming-and-text](../../sc2-data-naming-and-text/SKILL.md) | Check target effective values and SCORE reference cases before drafting text. |
| Localization (`GameStrings`/`ObjectStrings`/`TriggerStrings`), string anchors, blank editor names, `GameHotkeys` | [sc2-localization](../../sc2-localization/SKILL.md) | Identify the display consumer and run read-only anchor audit (`wiki/implementation/localization.md`). |

## Triggers, Galaxy, Campaign & Roguelike Systems

| Domain / Task | Primary Skill | First Effective Action & Key Reference |
|---|---|---|
| Query, create, repair, refactor, or convert triggers, variables, objectives, or existing-region entry behavior | [sc2-map-triggers](../../sc2-map-triggers/SKILL.md) | Run `sc2_trigger_context` on the explicit project, bind existing regions uniquely, then follow [GUI-first](../../sc2-map-triggers/references/gui-first.md). |
| Design or revise optional objectives around a mission's challenge | [sc2-map-triggers](../../sc2-map-triggers/SKILL.md) | Inspect what the challenge changes on each target map, then follow [optional objective design](../../sc2-map-triggers/references/map-adaptation.md#design-optional-objectives-around-the-challenge). |
| Attack wave quantity scaling or Custom AI personality migration to GUI triggers | [sc2-attack-wave-scaling](../../sc2-attack-wave-scaling/SKILL.md) | Inspect active wave source/profile (`skills/sc2-attack-wave-scaling/references/ai-personality-to-gui-triggers.md`). |
| Inspect handwritten Galaxy or script an isolated test map | [sc2-galaxy-scripting](../../sc2-galaxy-scripting/SKILL.md) | Confirm handwritten source entry and include order (`wiki/implementation/galaxy-gotchas.md`, `galaxy-language.md`). |
| Bank system, campaign persistence, mission saves, unlocks | [sc2-bank-system](../../sc2-bank-system/SKILL.md) | Inspect active Bank schema and save/restore call sites (`wiki/implementation/bank-system.md`, `galaxy-bank.md`). |
| Analyze, design, or build a Boss encounter (health bar, attack rotation, phases, rewards) | [sc2-boss-encounters](../../sc2-boss-encounters/SKILL.md) | Identify the encounter entry, Boss unit, and resolution on the explicit map. |
| Design, implement, diagnose, or balance roguelike mechanics (talents, curses, draw, shop, freeze, rewards, restore) | [sc2-roguelike-mechanics](../../sc2-roguelike-mechanics/SKILL.md) | Establish active UserData/GUI mapping and trace restoration (`wiki/implementation/bank-system.md`). |
| Export/adapt bilingual roguelike talent lists as Excel, inspect UserData or static GUI registrations | [sc2-roguelike-talent-export](../../sc2-roguelike-talent-export/SKILL.md) | Probe project UserData/GUI registration tables and diagnostics. |

## Terrain, Validation, Tools & Reconciliation

| Domain / Task | Primary Skill | First Effective Action & Key Reference |
|---|---|---|
| Terrain, map expansion, placed units/doodads, create/move regions, or pathing | [sc2-terrain-editing](../../sc2-terrain-editing/SKILL.md) | Query terrain capabilities, then inspect the explicit target map. |
| Move spawn point, create/move region, or place unit, then implement or check mission behavior | [sc2-terrain-editing](../../sc2-terrain-editing/SKILL.md) → [sc2-map-triggers](../../sc2-map-triggers/SKILL.md) | Hand off the working copy and bound IDs after placement edits, then refresh trigger context on that copy (see handoff note below). |
| Diagnose behavior of an already placed mission object | [sc2-map-triggers](../../sc2-map-triggers/SKILL.md) | Read trigger logic first; load `sc2-terrain-editing` only if placement is implicated. |
| Choose verification, check offline GUI generation coverage, run static or packaged tests, assess evidence | [sc2-tools-validation](../../sc2-tools-validation/SKILL.md) | Scan the explicit target and active dependencies before choosing offline build or Editor validation (`wiki/guides/offline-testing.md`, `testing-feedback-workflow.md`). |
| Open the SC2 Editor, save native Components, or verify an Editor action | [sc2-editor-handoff](../../sc2-editor-handoff/SKILL.md) | Confirm target path and controller authorization (`wiki/guides/editor-handoff.md`). |
| Supplementary local/MCP tools, CLI registration, or Editor warnings | [sc2-shared-tools](../../sc2-shared-tools/SKILL.md) | Check local CLI/MCP availability and contract (`wiki/guides/shared-tools.md`). |
| Reconcile design documents, tests, and current implementation | [Evidence rules](../../../docs/agents/retrospective.en.md#when-design-and-implementation-disagree) | Resolve project data with `tools/project-paths.py`, compare editable source against latest matching test scope, and update topic + index together. |

## Terrain-to-Trigger Handoff Note

When a task spans terrain/placement edits and trigger logic, the handoff must include: working copy path, changed components, object or region names and IDs, and evidence scope. Terrain writes change resource fingerprints—always re-read trigger context before generating GUI candidates. Missing or ambiguous resources require candidates from the actual target; inspect existing resources read-only before authoring behavior.
