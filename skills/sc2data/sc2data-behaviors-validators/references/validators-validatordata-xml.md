# SC2 Data Editor – Behaviors & Validators

## Validators (`ValidatorData.xml`)

File: `Base.SC2Data/GameData/ValidatorData.xml`

Validators return **true or false**. They are used in:
- **Effects** — false = effect not applied
- **Behaviors** `Disable` — false = behavior disabled (dormant) while condition fails
- **Behaviors** `Remove` — false = behavior permanently removed
- **Abilities** — false = ability unavailable / grayed out
- **Actor** `Terms` — via `ValidateUnit UpgradeId` term

### Naming Convention

Named as sentence fragments describing the **true condition**:

```
"CasterNotBurrowed"       — true when caster is not burrowed
"TargetIsAlive"           — true when target is alive
"IsPhoenix"               — true when unit type is Phoenix
"PlayerHasBarracks"       — true when player owns at least one Barracks
```

---

### Validator Types

| XML Type | Tests |
|---|---|
| `CValidatorUnitType` | Is unit a specific type? |
| `CValidatorUnitOrder` | Is unit performing a specific order/ability? |
| `CValidatorUnitComparison` | Compare a unit vital/value to a threshold |
| `CValidatorPlayerComparison` | Compare a player resource to a threshold |
| `CValidatorCombine` | AND / OR / NOT of other validators |
| `CValidatorPlayerRequirement` | Does player meet a tech requirement? |
| `CValidatorLocationPathable` | Is a location pathable? |
| `CValidatorConditionCustom` | Galaxy-script custom condition (advanced) |

---

### CValidatorUnitType — check unit type

```xml
<CValidatorUnitType id="IsZergling">
    <UnitType value="Zergling"/>
    <!-- Negate field not set = true when IS Zergling -->
</CValidatorUnitType>

<CValidatorUnitType id="IsNotHero">
    <UnitType value="HeroBase"/>
    <Negate value="1"/>   <!-- true when unit is NOT a hero -->
</CValidatorUnitType>
```

### CValidatorUnitComparison — compare unit stat

```xml
<CValidatorUnitComparison id="TargetBelowHalfHP">
    <WhichUnit value="Target"/>
    <Value index="0" value="Life"/>
    <Value index="1" value="LifeMax"/>
    <Fraction value="0.5"/>         <!-- 50% threshold -->
    <Compare value="LT"/>           <!-- Less Than: life < 50% max -->
</CValidatorUnitComparison>
```

Compare operators: `LT` (less than), `LE` (≤), `EQ` (equal), `GE` (≥), `GT` (greater than), `NE` (not equal).

### CValidatorPlayerComparison — check player resource

```xml
<CValidatorPlayerComparison id="PlayerHasEnoughMinerals">
    <Value index="0" value="Minerals"/>
    <Compare value="GE"/>
    <Threshold value="100"/>
</CValidatorPlayerComparison>
```

### CValidatorCombine — boolean logic

```xml
<!-- AND: both must be true -->
<CValidatorCombine id="TargetAliveAndNotShielded">
    <Type value="And"/>
    <ValidatorArray index="0" value="TargetIsAlive"/>
    <ValidatorArray index="1" value="IsNotShielded"/>
</CValidatorCombine>

<!-- OR: at least one must be true -->
<CValidatorCombine id="IsGroundOrStructure">
    <Type value="Or"/>
    <ValidatorArray index="0" value="IsGround"/>
    <ValidatorArray index="1" value="IsStructure"/>
</CValidatorCombine>

<!-- NOT: negate a validator -->
<CValidatorCombine id="NotCloaked">
    <Type value="Not"/>
    <ValidatorArray index="0" value="IsCloaked"/>
</CValidatorCombine>
```

### CValidatorUnitOrder — check if unit is performing an order

```xml
<CValidatorUnitOrder id="TargetIsAttacking">
    <WhichUnit value="Target"/>
    <Abil value="Attack"/>
</CValidatorUnitOrder>
```

---

## Validators in Context

### In effects (gates application):

```xml
<CEffectDamage id="FinisherDamage">
    <Amount value="200"/>
    <ValidatorArray index="0" value="TargetBelowHalfHP"/>  <!-- only deal if below 50% HP -->
</CEffectDamage>
```

### In behaviors — Disable (temporarily dormant):

While the validator returns false, the behavior is suppressed but stays on the unit:

```xml
<CBehaviorBuff id="AuraOnlyWhileMoving">
    <ValidatorArray type="Disable" index="0" value="TargetIsMoving"/>
</CBehaviorBuff>
```

### In behaviors — Remove (permanently stripped):

When the validator returns false, the behavior is removed entirely:

```xml
<CBehaviorBuff id="ExpiresWhenFullHP">
    <ValidatorArray type="Remove" index="0" value="TargetBelowHalfHP"/>
</CBehaviorBuff>
```

### In abilities (gates availability):

Ability is grayed out / uncastable when validator returns false:

```xml
<CAbilEffectTarget id="MyAbility">
    <ValidatorArray index="0" value="NotBurrowed"/>
</CAbilEffectTarget>
```

### In actor Terms:

```xml
<On Terms="ActorCreation; ValidateUnit MyUpgrade" Send="AnimGroupApply Superior"/>
```

---

## Best Practices

- Name validators as true-condition fragments: prefer `"TargetIsAlive"` over `"NotDead"`.
- Use `CValidatorCombine` with `type="And"` rather than stacking multiple `ValidatorArray` entries if you need to reuse the combination elsewhere.
- `Disable` validators keep the behavior instance alive (useful for toggleable auras). `Remove` permanently strips — use when the behavior should be gone forever if the condition fails.
- Set `MaxCount value="1"` on most buffs to prevent unintended stacking.
- For auras: put the `PeriodicEffectArray` on the source unit's behavior, and use a `CEffectSearch` to reach nearby targets — never apply directly to all units from the behavior.
- Keep validators simple and composable — build complex logic from `CValidatorCombine` of simple validators.

## Task routing refinement

Trace the owning Unit/Ability/Effect through the complete inherited Behavior/Validator chain. Distinguish array replacement from dependency-appended entries; stack, duration and target filtering remain runtime questions after XML validation.
