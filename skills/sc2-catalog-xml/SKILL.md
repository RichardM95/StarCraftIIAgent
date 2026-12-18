---
name: sc2-catalog-xml
description: StarCraft II GameData XML authoring for the selected project. Use when creating or modifying units, abilities, actors, behaviors, effects, weapons, upgrades, requirements, validators, or footprints. Covers schema rules, parent inheritance, effective-value evidence, localization, and editor round-trip safety.
---

# SC2 Catalog XML Authoring

Use [sc2-graph](../sc2-graph/SKILL.md) for incoming declarations, impact and examples. Confirm inheritance and effective values with Catalog tools.

## Implementation choice

Use this check before selecting triggers, including when fixing an existing trigger. Split the request into observable effects and the coordination they need. Query the active Catalog, inherited values and real consumers. For example, check search filters and validators for target exclusions, behaviors for periodic effects and stacks, and upgrades or requirements for stats and command access.

Prefer data for each part it can reliably express. Verify player, eligible forms, timing, stacking, refresh and relevant transitions. A field name alone does not establish that the chain works. If data coverage is uncertain, check a relevant saved example or a focused probe. Distinguish an unverified path from a demonstrated limitation.

Before choosing [GUI triggers](../sc2-map-triggers/SKILL.md), identify the chain checked and the precise missing capability. Keep only the remaining orchestration there, such as persisting choices across maps. Test that acquisition and reload apply each effect once. Existing polling, an empty upgrade or a shorter trigger implementation is insufficient justification.

## When to Use

Load this skill when writing or editing GameData XML in `*.SC2Mod/Base.SC2Data/GameData/*.xml` — units, abilities, actors, behaviors, effects, weapons, upgrades, requirements, validators, footprints, or any catalog object.

This skill is the **Catalog XML router**. It owns project-wide schema rules, parent inheritance, effective-value evidence, localization anchors, and editor round-trip safety. For deep XML work on a specific catalog family, route to the matching `sc2data-*` sub-skill under `skills/sc2data/`.

For cross-mod unit migration, official-ID filtering, chain extraction or migration package work, load `skills/sc2-unit-migration/SKILL.md` before editing.

## Catalog Sub-Skill Router

For deep XML authoring on a specific catalog family, load the matching `sc2data-*` sub-skill under `skills/sc2data/`. This skill retains the project-wide **schema rules** and **effective-value workflow** that all sub-skills obey.

| Task | Sub-skill | Path |
|---|---|---|
| `CUnit` / `CAbil*` / `CMover` / `CTurret` XML | `sc2data-units-abilities` | `skills/sc2data/sc2data-units-abilities/SKILL.md` |
| `CBehavior*` / `CValidator*` XML | `sc2data-behaviors-validators` | `skills/sc2data/sc2data-behaviors-validators/SKILL.md` |
| `CEffect*` / `CWeapon` / `CUpgrade` / damage chain XML | `sc2data-effects-weapons` | `skills/sc2data/sc2data-effects-weapons/SKILL.md` |
| `CActor*` XML (Unit/Action/Model/Beam/Sound) | `sc2data-actors-visuals` | `skills/sc2data/sc2data-actors-visuals/SKILL.md` |
| `.BlizWiz` XML files, wizard templates | `sc2data-wizards` | `skills/sc2data/sc2data-wizards/SKILL.md` |
| Unit catalog reference (editor IDs, races, 18 co-op commanders) | `sc2data-units-reference` | `skills/sc2data/sc2data-units-reference/SKILL.md` |

> Sub-skills complement the existing top-level skills: `sc2-actor-system` (actor events/messages/extraction), `sc2-localization` (anchor strings), `sc2-map-triggers` (trigger XML wiring). When a sub-skill topic overlaps with a top-level skill, the top-level skill owns project conventions and the sub-skill owns schema reference.

## Pre-Edit Workflow (mandatory)

Before renaming an ID, inspect `dep-conflicts` and `unit-closure`. Keep a project TSV with `rename-map`, preview `rename-id`, and ask for confirmation of the affected files before applying the fingerprint. Resolve external map and handwritten script hits first. See [SC2 CLI](../../tools/README.en.md#dependency-conflicts-and-renames).

Use the explicit XML index for discovery. For orphan or missing-link diagnoses use `sc2_catalog_explain` and `sc2_catalog_references` with `mode="direct"` for immediate users of an object; use `full` for transitive impact on the selected project. After an Editor save, query the current project to refresh the derived reference index. An edit bound to a stale `source_context_id` requires a fresh preview. Incomplete active dependencies leave the target unverified.

1. **Query first:** Run `python tools/sc2-catalog-query.py` for the target ID, unit, or family. Identify the current project and active-dependency providers. Do NOT guess field names or IDs — they are case-sensitive.
2. **Inspect one source:** Open the relevant current XML fragment. If field shape or a proven pattern is still needed, search one identified `DataEditorXML/*.txt` dump. For a component-level official/partner precedent, run `python tools/sc2-reference-query.py find <term> --area gamedata --family <Family> --component <name> --limit 20`. Reuse findings instead of repeating broad searches. Snapshot presence does not prove an active dependency.
3. **Read patterns:** Consult the relevant section of `wiki/implementation/xml-patterns.md` and `wiki/implementation/xml-patterns/catalog-rules.md`.
4. **Effective-value evidence:** Before editing a statistic, prove the effective value — record local unit, parent, inherited value at the exact field/index, and intended override. A missing child field may still be correct if the parent supplies the value.
5. **New rows go in typed catalogs:** `AbilData.xml`, `UnitData.xml`, `ButtonData.xml`, etc. — not in `GameData.xml`. Avoid duplicate `(catalog type, id)` entries across files.

## XML Schema Fundamentals

### Child Value Elements (not raw attributes)
Most catalog fields require child elements with `value="..."`:
```xml
<!-- WRONG -->
<CUnit id="Marine" LifeMax="100" Speed="3.15"/>

<!-- CORRECT -->
<CUnit id="Marine" parent="MarineBase">
    <LifeMax value="100"/>
    <Speed value="3.15"/>
    <CostResource index="Minerals" value="75"/>
</CUnit>
```

### Behavior Modification Nesting
```xml
<CBehaviorBuff id="MyBuff">
    <Modification WeaponRange="1">
        <DamageDealtFraction index="Melee" value="0.2"/>
    </Modification>
</CBehaviorBuff>
```

### Command Card Layout

Before restoring a missing entry, trace the effective root → destination → return path for the actual producer and form. Classify each route as normally visible, gated, intentionally hidden or test-only using project decisions, inherited slots and runtime gates. A destination page alone cannot establish player access. With unclear intent, preserve the layout and report the missing evidence. Test eligible and ineligible states, then open and return on the original card. See [injected navigation](../../wiki/guides/offline-testing.en.md#command-card-evidence).
Write simple fields of a new or edited button as attributes on one line. Keep the
exact page, button index, field values and explicit empty overrides:

```xml
<CardLayouts index="0">
    <LayoutButtons index="2" Face="SwarmStimulant" Type="AbilCmd" AbilCmd="SwarmStimulant,Execute" Requirements="" Row="1" Column="0"/>
</CardLayouts>
```

For an inherited button, verify the page and array index against the effective
unit first. Remove it with `<LayoutButtons index="8" removed="1"/>`; move it
with a coordinate override such as `<LayoutButtons index="8" Row="1" Column="0"/>`.
To undo a local addition, delete its declaration and verify the indices of later
implicit buttons and pages. Avoid empty pages, unindexed coordinate-only buttons
and deletion by clearing Face and setting Type to Undefined.

Index and coordinate semantics:

- `Row` is 0-2 and `Column` is 0-4, both 0-based. Spoken and screenshot
  coordinates are 1-based: 第2行第5列 is `Row="1" Column="4"`.
- `index="N"` addresses position `N` of the array **below this file in the
  merge chain** (dependency layers, then `parent=`), not a line number.
  Resolve it from the merged state; when a parent is rewritten in the same
  layer, children rebase onto the parent's post-merge array first.
- Overriding or moving an inherited button needs `index` plus the changed
  fields. Appending a new button may omit `index`; it lands at the end in file
  order. A coordinate-only entry without `index` adds a second button and
  leaves the inherited one in place.
- If training charges correctly but the hover omits costs, follow [native cost diagnosis](../../wiki/implementation/xml-patterns/production.md#missing-native-cost-on-a-working-command) before editing prices or text. Compare card and ability `Requirements` first. Keep the ability gate and any distinct visibility rules.
- Unmentioned fields inherit. Override the affected index and only the fields
  that change. When replacing a command, clear obsolete bindings explicitly
  where legal (e.g. `Requirements=""`). Preserve those clears when folding.
  Supply typed values for `Row`, `Column` and `Type`.
- Recheck the merged page and its descendants after a move or removal.
  Repack only the affected suffix when an index gap disrupts rendering or
  an order change is necessary. Preserve unrelated effective bindings and
  retire stale trailing indices. See [common command-card regressions](../../wiki/implementation/xml-patterns/catalog-rules.md#common-command-card-regressions).
- A blank button means no `Face` and no `AbilCmd`: a coordinate-only entry or
  `Face="" Type="Undefined"`. Both render an unreadable empty cell. A
  `Type="Undefined"` entry that does carry a `Face` is a legal display-only
  button; if it also carries `AbilCmd`, the field is inert, so rewriting it to
  `AbilCmd` changes gameplay and needs a decision, not a format pass.
- Keep one `CardLayouts` element per card per `CUnit`. A second element with
  the same `CardId` merges as appended buttons and duplicates the page.
- Card navigation is layout, not an ability: a submenu back button is
  `Type="CancelSubmenu"` with no `AbilCmd`. Do not add a page-back
  `CAbilEffectInstant` plus empty `CEffectSet` just to carry the button.

Only fold simple, unique scalar children of the edited button. Preserve mixed
or nested content, comments, repeated fields and attribute/child name conflicts.
Preserve explicit empty values such as `Requirements=""` when folding.

### Array Indexing
`CmdButtonArray`, `InfoArray`, `CostResource`, `AffectedUnitArray`, `EffectArray` all require explicit `index=` or `value=` keys.

## Hard Rules

- Follow [SC2 XML rules](../../AGENTS.md#sc2-modding-xml-规则): comments/attribute values use ASCII; no `AbilAutoCmd`, `CBehaviorBuff.InitEffect` or comment-only catalogs. `InitialEffect` is a different field.
- **Check for duplicates** before adding a validator/entity that may already exist in the dependency chain.

## Inheritance & Parent Pitfalls

### `parent=` is data-field inheritance only
`parent="..."` does NOT create dependency relationships. For upgrades, never use `parent="HotS*"` on a custom `CUpgrade` — vanilla map triggers call `TechTreeUpgradeAddLevel` directly, causing double-apply. Write explicit `EffectArray` entries instead.

### Actor variant from named unit actor
When `parent="SomeUnitActor"`, the `##unitName##` macro resolves to the nearest ancestor defining `unitName`, NOT the leaf. Override every unit-name-specific event by index in the child actor. Red entries in the Editor are cosmetic (they indicate overrides).

### Morph variants
When using a copied `CAbilMorph`, override inherited morph target with `<InfoArray index="0" Unit="CustomTarget"/>`. Replace the inherited ability in the same `AbilArray` slot (use `index=`), don't append.

## Validators

- `CValidatorCombine` defaults to `Type="Or"`. Omit explicit `<Type value="Or"/>` (Editor canonicalizes it away). Use explicit `<Type value="And"/>` for AND, and `<Negate value="1"/>` to invert instead of `Type="Not"`.
- Pre-existing validator from Void.SC2Mod: `SourceIsNotStationary` (unit movement speed > 0) — do NOT redefine.

## Effects & Damage

- `CEffectDamage` only accepts `Amount` (and damage type fields). `ImpactLocation`, `WhichUnit`, `KillType` do NOT exist.
- `CBehaviorBuff.Modification.DamageDealtFraction` is **additive**: positive = bonus damage, negative = reduction. `0.6` means +60% (final multiplier 1.6), not 60% final.

## Zerg Upgrades

`ZergGroundArmorsLevel1/2/3` are separate upgrades that each fire once. A unit gets full +3 only if `EffectArray` entries exist on **all three** levels. Add `AffectedUnitArray` + `EffectArray` (LifeArmor and LifeArmorLevel, +1 each) to all three.

## Footprints

Consult `DataEditorXML/* Footprints.txt` before changing `CUnit.Footprint`. Footprints carry `Check`, `Place`, `Pathing` layers + `Shape`. For creep-friendly buildings, preserve size/shape/layers and only clear the creep blocker (`Negative[Creep]`).

## Localization Anchors

Use the effective XML field to resolve the displayed string. Put player text in `GameStrings.txt` and Data Editor metadata or confirmed editor-only labels in `ObjectStrings.txt`. Follow the [Catalog text workflow](../sc2-localization/SKILL.md#catalog-text-workflow) for new references, handoff audits, and restoration after an Editor save.

## EditorCategories

Do not copy `EditorCategories` from inactive exports. Grep active `DataEditorXML/` for valid values. Collapse unsupported faction families (`FactionMecha`, `FactionPurifier`, etc.) to `ObjectFamily:Campaign` while preserving `ObjectType`.

## Post-Edit Validation

For the reverse check (mounted ability → main button), add `--basic-commands` to the effective card audit. Compare all playable forms, technology states and return commands using the [command review checklist](../../wiki/guides/offline-testing.md#基础指令反查). Check command indices and inherited requirements even when a slot looks correct.

For hero casts, trace both outer and nested persistent clocks, caster validators, pending missiles, impact effects and actor destruction. Test death during warning, flight and partial impact, then revival and a fresh cast. Check that cancelled work cannot resume, landed units persist and simultaneous casts by other casters are unaffected.

1. Choose [checks by impact](../sc2-tools-validation/SKILL.md#focused-readback). Read back the changed effective fields and affected consumers. For component validation, target the actual source with `python tools/validate-mod.py --mod-dir "<component>"`. Use `python tools/test-suite.py --scope mod` for broader mod checks and the full suite for cross-scope work when warranted.
2. For player-visible behavior, use [offline testing](../../wiki/guides/offline-testing.md). Use native Editor handoff when requested or required by the operation. Record each result only for its tested scope.
3. After an Editor save affecting localized data, audit references read-only first. Use [the localization workflow](../sc2-localization/SKILL.md#catalog-text-workflow) and `--fill` only for verified missing anchors within the authorized edit scope. Check the resulting text and diff.

## Reference

- `wiki/implementation/xml-patterns.md` — main XML patterns
- `wiki/implementation/xml-patterns/catalog-rules.md` — deep catalog rules
- `wiki/implementation/xml-patterns/core.md` — core patterns
- `wiki/implementation/xml-patterns/production.md` — production chains
- `wiki/implementation/xml-patterns/editor-roundtrip-and-actors.md` — actor round-trip
- `wiki/reference/actors.md` — actor architecture
- `tools/schemas/sc2-xsd/Catalog.xsd` — formal schema

## Chinese Task Knowledge (Merged)

Distilled from `references/data-and-production.md` and `references/source-caveats.md`. Chinese narrative compressed to operational bullets; duplicates with sections above omitted.

### Production & Command Card Workflow

For discrepancies in batch size, fractional supply, time or refunds, compare the native display with [order and morph measurements](../../wiki/implementation/xml-patterns/production.md#batch-and-morph-measurements) before editing balance values.

For an inherited or missing command, run `python tools/audit-actor-and-card-integrity.py --mode effective --mod-dir "<component>" --unit "<UnitID>" --json`. Repeat `--unit` for alternate forms and supply `--baseline "<earlier component>"` to inspect removed, moved or unmounted commands. Review field providers, card page, coordinates and Show/Use gates. Reproduce unresolved overlaps in the actual player state before changing slots.

When an isolated map and a campaign map disagree, compare the map's declared dependencies, the Catalog provider for each affected field, and the client's observed result. Repeat `--mod-dir` for the explicit campaign maps and use `--strict --json` to find incomplete dependency reports. Compare the slot, command binding and provider for each expected map, including maps that inherit the common definition. Follow the [campaign-map acceptance workflow](../../wiki/guides/offline-testing.en.md#campaign-map-command-card-acceptance) for representative native checks.
- Trace `Unit → Ability / Weapon → Effect → Behavior / Validator / Requirement`, then bring producer, button, Actor, Model, Sound, Mover, Turret, and localization into the same change.
- Verify, in order: producer `AbilArray`, the producing ability's `InfoArray`, target `Unit`, button `Face`, `Type="AbilCmd"` with exact `AbilCmd`, actual card layout & inherited slot, then `Show`/`Use` Requirements.
- For faction branches, check effective `Show` gates on the card and command, including multiple unlocks. For engine-controlled overlaps, verify each transition and restoration in the client. Preserve inherited `Attack`/`Stop`/`Rally`/morph slots. Follow [state and shared ability checks](../../wiki/implementation/xml-patterns/catalog-rules.md#state-transitions-and-shared-abilities).
- Worker sub-menus must match both `CardLayouts index` and `CardId` — appending a same-named sub-card alone is insufficient.
- Units with weapons still need a valid `Attack` ability; movement/warp also require `Move`/`Warpable`.
- When copying abilities, audit `Smart`, `SmartPriority`, `SmartValidatorArray` to avoid the right-click being intercepted.
- Auto-cast filters handle generic target attributes; use validators for precise unit sets / quantity conditions. For scripted side effects, verify the actual caster and target events.

### Cost & Display Caveats
- Prefer native cost display; do not hardcode upgrade-variable numbers in tooltips.
- Check `IgnoreUnitCost`, the immediate product and `InfoArray.Resource` together. Preserve working fees even when the intermediate unit is free. Verify native icons and actual spending separately.
- For batch production, query original `Resource` first, then compute total batch cost; morph may involve cost deltas.
- `CostResource` `Multiply` is reported as not applicable — prefer existing `Add`/`Subtract`/`Set` examples and verify against actual data.

### Warp & Upgrades
- Multiple `CAbilWarpTrain` on the same building sharing one warp opportunity must share one charge link with `Location=Unit` — otherwise cross-ability cooldown bypass or all-buildings-share-cooldown bugs occur.
- `WarpTrain` repeated `Unit` sub-items are normalized by the Editor on save; multi-unit output needs independent completion-stage logic, not the standard `Train` batch example.
- Non-Protoss warp units: verify `Warpable`, birth/build Actor, `BuildModel`, and completion stages — successful normal training does not prove successful warp.
- For each form, verify tech-allow state. Weapon/armor per-level upgrades need each level + each form audited; if a shared damage effect was already modified by a vanilla upgrade, do not stack the same number again.
- New `CUpgrade` rows: do not treat `parent` as dependency or unlock. Vanilla campaign Bank triggers may grant the vanilla upgrade separately and stack with custom effects — test both grant paths.

### Requirement & Validator Notes
- `CRequirement` uses `NodeArray index="Show" Link="..."` for Show/Use; Not nodes use `OperandArray`. Confirm the active source before reusing a dependency validator.
- `CValidatorCombine` default is Or — check the default record; use explicit And for all-must-match, `Negate` to invert, never construct `Type="Not"`.

### Footprint Caveats (extend the section above)
- When adjusting creep placement, preserve original size, shape, `Check`/`Place`/`Pathing` layers, plus resource-building `NearResources`/`DropOff`/gas-vent constraints.

### Source Caveats (from `source-caveats.md`)
- **Upgrade structure conflict:** `xml-patterns/core.md` shows a `CUpgrade`/`Level`/`Effect` effect-execution example not used elsewhere. Treat it as an unverified sample; check actual `CUpgrade` schema and official exports before adopting.
- **Export override conflict:** Folders may include Coop Commanders references; complete inactive XML folders may not exist. Confirm export inclusion and active-dependency enablement separately.
