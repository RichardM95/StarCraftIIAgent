---
name: sc2-catalog-xml
description: StarCraft II GameData XML authoring for the selected project. Use when creating or modifying units, abilities, actors, behaviors, effects, weapons, upgrades, requirements, validators, or footprints. Covers schema rules, parent inheritance, effective-value evidence, localization, and editor round-trip safety. 用于 SC2 物编 XML、单位、技能、行为、效果、武器、升级、验证器、占用与命令卡编写。
---

# SC2 Catalog XML Authoring

Use [sc2-graph](../sc2-graph/SKILL.md) for incoming declarations, impact and examples. Confirm inheritance and effective values with Catalog tools.

## Implementation choice

Use this check before selecting triggers, including when fixing an existing trigger. Split the request into observable effects and the coordination they need. Query the active Catalog, inherited values and real consumers. For example, check search filters and validators for target exclusions, behaviors for periodic effects and stacks, and upgrades or requirements for stats and command access.

Prefer data for each part it can reliably express. Verify player, eligible forms, timing, stacking, refresh and relevant transitions. A field name alone does not establish that the chain works. If data coverage is uncertain, check a relevant saved example or a focused probe. Distinguish an unverified path from a demonstrated limitation.

Before choosing [GUI triggers](../sc2-map-triggers/SKILL.md), identify the chain checked and the precise missing capability. Keep only the remaining orchestration there, such as persisting choices across maps. Test that acquisition and reload apply each effect once. Existing polling, an empty upgrade or a shorter trigger implementation is insufficient justification.

## When to Use

Load this skill when writing or editing GameData XML in `*.SC2Mod/Base.SC2Data/GameData/*.xml` — units, abilities, actors, behaviors, effects, weapons, upgrades, requirements, validators, footprints, or any catalog object. For cross-mod unit migration, official-ID filtering, chain extraction or migration package work, load [sc2-unit-migration](../sc2-unit-migration/SKILL.md) before editing.

## Catalog Sub-Skill Router

This skill owns project-wide **schema rules** and **effective-value workflow**. For deep XML authoring on a specific catalog family, load the matching `sc2data-*` sub-skill:

| Task | Sub-skill | Path |
|---|---|---|
| `CUnit` / `CAbil*` / `CMover` / `CTurret` XML | `sc2data-units-abilities` | [sc2data-units-abilities](../sc2data/sc2data-units-abilities/index.md) |
| `CBehavior*` / `CValidator*` XML | `sc2data-behaviors-validators` | [sc2data-behaviors-validators](../sc2data/sc2data-behaviors-validators/index.md) |
| `CEffect*` / `CWeapon` / `CUpgrade` / damage chain XML | `sc2data-effects-weapons` | [sc2data-effects-weapons](../sc2data/sc2data-effects-weapons/index.md) |
| `CActor*` XML (Unit/Action/Model/Beam/Sound) | `sc2data-actors-visuals` | [sc2data-actors-visuals](../sc2data/sc2data-actors-visuals/index.md) |
| `.BlizWiz` XML files, wizard templates | `sc2data-wizards` | [sc2data-wizards](../sc2data/sc2data-wizards/index.md) |
| Unit catalog reference (editor IDs, races, 18 co-op commanders) | `sc2data-units-reference` | [sc2data-units-reference](../sc2data/sc2data-units-reference/index.md) |

> When a sub-skill topic overlaps with a top-level skill (`sc2-actor-system`, `sc2-localization`, `sc2-map-triggers`), the top-level skill owns project conventions and the sub-skill owns schema reference.

## Pre-Edit Workflow (mandatory)

Before renaming an ID, inspect `dep-conflicts` and `unit-closure`, keep a project TSV with `rename-map`, preview `rename-id`, resolve external map/script hits first, and ask confirmation of affected files before applying (see [SC2 CLI](../../tools/README.en.md#dependency-conflicts-and-renames)).

Use `sc2_graph_explain` and `sc2_graph_effective_references` (`mode="direct"` for immediate users; `full` for transitive impact). After an Editor save, re-query to refresh derived indexes; an edit bound to a stale `source_context_id` requires a fresh preview. Incomplete active dependencies leave the target unverified.

1. **Query first:** Run `python tools/sc2.py graph query` for the target ID, unit, or family. Never guess case-sensitive field names or IDs.
2. **Inspect one source:** Open the current XML fragment, one identified `DataEditorXML/*.txt`, or run `python tools/sc2-reference-query.py find <term> --area gamedata --family <Family> --component <name> --limit 20`. Snapshot presence does not prove active loading.
3. **Effective-value evidence:** Record local object, parent, inherited value at exact field/index, and intended override before editing stats.
4. **Typed catalogs:** Put new rows in `UnitData.xml`, `AbilData.xml`, `ButtonData.xml`, etc.—not `GameData.xml`. Avoid duplicate `(catalog type, id)` across files.

## XML Schema Fundamentals & Hard Rules

- **Child value elements:** Most fields use `<LifeMax value="100"/>` and `<CostResource index="Minerals" value="75"/>` rather than raw attributes on `<CUnit>`. Behavior modifications nest under `<Modification WeaponRange="1"><DamageDealtFraction index="Melee" value="0.2"/></Modification>`.
- **Array indexing:** `CmdButtonArray`, `InfoArray`, `CostResource`, `AffectedUnitArray`, and `EffectArray` require explicit `index=` or `value=` keys.
- **Hard rules:** Follow [SC2 XML rules](../../AGENTS.md#sc2-modding-xml-规则): ASCII-only comments/attributes; no `AbilAutoCmd`; no `CBehaviorBuff.InitEffect` (`InitialEffect` is different); no comment-only catalogs; check active dependencies before adding validators/entities to avoid duplicates.
- **Localization anchors:** Write player text to `GameStrings.txt` and Data Editor labels to `ObjectStrings.txt`; follow [Catalog text workflow](../sc2-localization/SKILL.md#catalog-text-workflow).

### Command Card Layout

Write simple fields of a new or edited button as attributes on one line (`<LayoutButtons index="2" Face="SwarmStimulant" Type="AbilCmd" AbilCmd="SwarmStimulant,Execute" Requirements="" Row="1" Column="0"/>`). Remove inherited buttons with `<LayoutButtons index="8" removed="1"/>`, move them with indexed coordinate overrides, never create blank coordinate-only or `Face="" Type="Undefined"` cells, keep one `CardLayouts` per `CardId`, and use `Type="CancelSubmenu"` (not dummy abilities) for submenu back buttons.

For full index/coordinate semantics, folding rules, and cost/display diagnostics, read [references/command-card-and-production.md](references/command-card-and-production.md).

### Production & Command Card Workflow

Trace `Unit → Ability / Weapon → Effect → Behavior / Validator / Requirement`, bringing producer, button, Actor, Model, Sound, Mover, Turret, and localization into one change. For inherited/missing commands or map-vs-isolated disagreements, run `python tools/audit-actor-and-card-integrity.py --mode effective --mod-dir "<component>" --unit "<UnitID>" --json`.

For full production chains, command-card overlap rules, cost display, and `CAbilWarpTrain` rules, read [references/command-card-and-production.md](references/command-card-and-production.md).

## Specialist Reference Guides (load on demand)

- **Command cards, production, costs & warp:** [references/command-card-and-production.md](references/command-card-and-production.md) — button index/coordinate semantics, folding rules, production chains, batch/morph costs, `CAbilWarpTrain` shared charges, and campaign-map card disagreements.
- **Inheritance, validators, effects, upgrades & footprints:** [references/inheritance-and-caveats.md](references/inheritance-and-caveats.md) — `parent=` pitfalls, named unit actor macros, morph variants, `CValidatorCombine`/`CRequirement`, `CEffectDamage`/`DamageDealtFraction`, Zerg 3-level upgrades, footprints, `EditorCategories`, and source caveats.

## Post-Edit Validation

- **Reverse command check:** Add `--basic-commands` to effective card audit and review all playable forms, tech states, and return paths ([command review checklist](../../wiki/guides/offline-testing.md#基础指令反查)).
- **Hero casts:** Trace outer/nested persistent clocks, caster validators, pending missiles, impact effects, and actor teardown; test death during warning/flight/partial impact, revival, and simultaneous casts.
- **Scoped checks:** Choose [checks by impact](../sc2-tools-validation/SKILL.md#focused-readback). Read back changed effective fields, run `python tools/validate-mod.py --mod-dir "<component>"` or `python tools/test-suite.py --scope mod`, use [offline testing](../../wiki/guides/offline-testing.md) for player-visible behavior, and audit localization read-only before using `--fill` after Editor saves.

## Wiki Reference

- `wiki/implementation/xml-patterns.md` · `wiki/implementation/xml-patterns/catalog-rules.md` · `core.md` · `production.md` · `editor-roundtrip-and-actors.md`
- `wiki/reference/actors.md` · `tools/schemas/sc2-xsd/Catalog.xsd`
