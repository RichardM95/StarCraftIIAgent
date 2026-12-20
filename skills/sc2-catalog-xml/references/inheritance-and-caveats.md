# Inheritance, Validators, Effects, Upgrades & Footprints

Reference pitfalls for Catalog XML inheritance, validators, damage chains, upgrades, footprints, and reference-source caveats.

## Inheritance & Parent Pitfalls

- **`parent=` is data-field inheritance only:** `parent="..."` does NOT create dependency relationships or tech unlocks. For custom `CUpgrade`, never use `parent="HotS*"` — vanilla map/Bank triggers may call `TechTreeUpgradeAddLevel` or grant the vanilla upgrade separately, causing double-apply. Write explicit `EffectArray` entries instead and test both grant paths.
- **Actor variant from named unit actor:** When `parent="SomeUnitActor"`, the `##unitName##` macro resolves to the nearest ancestor defining `unitName`, NOT the leaf. Override every unit-name-specific event by index in the child actor. Red entries in the Editor are cosmetic (they indicate overrides).
- **Morph variants:** When using a copied `CAbilMorph`, override inherited morph target with `<InfoArray index="0" Unit="CustomTarget"/>`. Replace the inherited ability in the same `AbilArray` slot (use `index=`), don't append.

## Requirements & Validators

- `CRequirement` uses `NodeArray index="Show" Link="..."` for Show/Use; `Not` nodes use `OperandArray`. Confirm the active source before reusing a dependency validator.
- `CValidatorCombine` defaults to `Type="Or"`. Omit explicit `<Type value="Or"/>` (Editor canonicalizes it away). Use explicit `<Type value="And"/>` for all-must-match and `<Negate value="1"/>` to invert — never construct `Type="Not"`.
- Pre-existing validator from `Void.SC2Mod`: `SourceIsNotStationary` (unit movement speed > 0) — do NOT redefine.

## Effects & Damage

- `CEffectDamage` only accepts `Amount` (and damage type fields). `ImpactLocation`, `WhichUnit`, and `KillType` do NOT exist.
- `CBehaviorBuff.Modification.DamageDealtFraction` is **additive**: positive = bonus damage, negative = reduction. `0.6` means +60% (final multiplier 1.6), not 60% final.

## Zerg Upgrades

- `ZergGroundArmorsLevel1/2/3` are separate upgrades that each fire once. A unit gets full +3 only if `EffectArray` entries exist on **all three** levels. Add `AffectedUnitArray` + `EffectArray` (`LifeArmor` and `LifeArmorLevel`, +1 each) to all three.

## Footprints

- Consult `DataEditorXML/* Footprints.txt` before changing `CUnit.Footprint`. Footprints carry `Check`, `Place`, `Pathing` layers + `Shape`.
- For creep-friendly buildings, preserve original size, shape, `Check`/`Place`/`Pathing` layers, and resource-building `NearResources`/`DropOff`/gas-vent constraints; only clear the creep blocker (`Negative[Creep]`).

## EditorCategories

- Do not copy `EditorCategories` from inactive exports. Grep active `DataEditorXML/` for valid values. Collapse unsupported faction families (`FactionMecha`, `FactionPurifier`, etc.) to `ObjectFamily:Campaign` while preserving `ObjectType`.

## Source Caveats

- **Upgrade structure conflict:** `wiki/implementation/xml-patterns/core.md` shows a `CUpgrade`/`Level`/`Effect` effect-execution example not used elsewhere. Treat it as an unverified sample; check actual `CUpgrade` schema and official exports before adopting.
- **Export override conflict:** Folders may include Co-op Commanders references; complete inactive XML folders may not exist. Confirm export inclusion and active-dependency enablement separately.
