# SC2 Data Editor – Effects & Weapons

## Best Practices

- Always route through a `CEffectSet` — even for a single effect — to make future additions trivial.
- Set `DisplayEffect` on weapons to the direct `CEffectDamage` so tooltips show accurate numbers.
- Add `ValidatorArray` on `CEffectDamage` for conditional hits rather than filtering at the weapon level.
- Use `CEffectSearch` + `CEffectDamage` for splash/AoE rather than multiple separate weapons.
- Effects are forward-declared: ability → effect → sub-effect(s). Do not circular-reference.
- Keep each effect id uniquely named; Blizzard's data is dense and naming collisions cause silent overrides.

## Task routing refinement

Trace Weapon -> Effect -> Set/Search/Damage/Behavior/Validator, plus ActorAction/VFX when presentation is affected. Check inherited array indexes before editing. Damage multiplicity, targeting and range need scenario evidence.
