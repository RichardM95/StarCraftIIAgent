# SC2 Data Editor – Effects & Weapons

## Validators in Effects

Attach validators to `ValidatorArray` on any effect. If **any validator returns false**, the effect is **not applied**:

```xml
<CEffectDamage id="ConditionalDamage">
    <Amount value="50"/>
    <ValidatorArray index="0" value="TargetIsExposed"/>
    <ValidatorArray index="1" value="CasterNotBurrowed"/>
</CEffectDamage>
```

See `sc2data-behaviors-validators` for validator definition patterns.

---

## TargetFind (`TargetFindData.xml`)

TargetFind types determine where an effect or weapon "finds" its target point/unit:

| Common TargetFind | Meaning |
|---|---|
| `TargetPoint` | The originally targeted location |
| `SourcePoint` | The caster's location |
| `BuffTarget` | Unit the behavior is applied to |

---

## Footprints (`FootprintData.xml` / `TerrainData.xml`)

Footprints define the terrain blocked by a structure:

```xml
<CFootprint id="MyStructureFootprint">
    <Layers index="0">
        <Row index="0" value="PPPPPP"/>
        <Row index="1" value="PPPPPP"/>
    </Layers>
</CFootprint>
```

`P` = passable, `X` = blocked.

---

## Naming Conventions

| Item | Convention |
|---|---|
| Weapon id | `UnitNameWeapon` or descriptive name (e.g. `MarineWeapon`) |
| Root effect id | Same as weapon or ability id (e.g. `MarineWeaponEffect`) |
| Damage effect id | Root + `Damage` (e.g. `MarineWeaponDamage`) |
| Search effect id | Root + `Search` (e.g. `SiegeSplashSearch`) |
| Apply behavior effect | `ApplyBehaviorName` (e.g. `ApplyLockedDown`) |
| Upgrade id | `PascalCase` (e.g. `InfantryWeaponLevel1`) |

---
