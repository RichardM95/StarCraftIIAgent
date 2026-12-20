# SC2 Data Editor – Effects & Weapons

## Key References

| Resource | URL |
|---|---|
| Data Editor Introduction | https://s2editor-guides.readthedocs.io/New_Tutorials/04_Data_Editor/058_Data_Editor_Introduction/ |
| SC2Mapster wiki | https://sc2mapster.wiki.gg/ |
| Effects (wiki) | https://sc2mapster.wiki.gg/wiki/Data/Effects |
| Targets for Effects (wiki) | https://sc2mapster.wiki.gg/wiki/Targets_for_Effects |
| Weapons (wiki) | https://sc2mapster.wiki.gg/wiki/Data/Weapons |
| SC2Mapster mkdocs reference | https://sc2mapster.github.io/mkdocs/galaxy/ |
| ShadowDragon Base.SC2Data (real GameData XML reference) | https://github.com/ShadowDragonSC2/Base.SC2Data/tree/main/GameData |
| **External schema reference** | https://github.com/ShadowDragonSC2/Base.SC2Data/raw/refs/heads/main/.vscode/schemas/catalogsData.xsd — Always consult this for exact fields, attributes, and structure of effects, weapons, and upgrades. Do not assume fields exist; verify against the schema. |

## Effect Chain Architecture

```
CWeapon
  └─ Effect ──► CEffectSet
                  ├─► CEffectDamage             (subtract HP)
                  ├─► CEffectApplyBehavior      (add buff/debuff)
                  ├─► CEffectCreateUnit         (spawn unit)
                  ├─► CEffectSearch / EnumArea  (AoE spread)
                  │     └─► CEffectDamage
                  └─► CEffectLaunchMissile ──► CEffectDamage
```

An ability or weapon fires a **single root effect**. That root is almost always a `CEffectSet` which chains multiple phases.

---

## Weapons (`WeaponData.xml`)

File: `Base.SC2Data/GameData/WeaponData.xml`

```xml
<CWeapon id="MyWeapon">
    <EditorCategories value="Race:Terran"/>
    <DisplayEffect value="MyWeaponDamage"/>     <!-- effect shown in tooltip for damage display -->
    <Effect value="MyWeaponEffect"/>            <!-- root effect to fire on attack -->
    <Range value="5"/>                          <!-- attack range -->
    <Period value="0.8608"/>                    <!-- attack period (seconds between attacks) -->
    <DamagePoint value="0.0"/>                  <!-- % of Period before damage applies (0–1) -->
    <BackswingPoint value="0.5"/>              <!-- % of Period before unit can move/turn -->
    <Arc value="360"/>                          <!-- attack arc in degrees -->
    <Flags index="AttackTargetMover" value="1"/>
    <TargetFilters value="Visible;Self,Ally,Neutral,Dead,Invulnerable"/>
</CWeapon>
```

### Weapon key fields

| Field | Purpose |
|---|---|
| `Effect` | Root effect fired on attack |
| `DisplayEffect` | Effect used for tooltip damage display (can differ) |
| `Range` | Attack range |
| `Period` | Attack speed — seconds per attack |
| `DamagePoint` | Where in the Period animation the hit lands (0.0–1.0) |
| `BackswingPoint` | Where the unit can move again after attacking |
| `Arc` | Cone arc for directional weapons |
| `TargetFilters` | Which targets can be attacked |

---

## Effect Types

File: `Base.SC2Data/GameData/EffectData.xml`

### CEffectSet — chain multiple effects

```xml
<CEffectSet id="MyAbilityEffect">
    <EffectArray index="0" value="MyAbilityDamage"/>
    <EffectArray index="1" value="MyAbilityApplyBuff"/>
    <EffectArray index="2" value="MyAbilitySpawnUnit"/>
</CEffectSet>
```

### CEffectDamage — deal damage

```xml
<CEffectDamage id="MyWeaponDamage">
    <Amount value="25"/>
    <Kind value="Ranged"/>              <!-- Melee, Ranged, Spell, Splash -->
    <DamageModifierSource value="Weapon"/>
    <ValidatorArray index="0" value="IsTargetNotInvulnerable"/>
    <AttributeBonus index="Armored" value="10"/>  <!-- bonus vs Armored: 25+10=35 -->
    <AttributeBonus index="Light" value="5"/>
</CEffectDamage>
```

### CEffectApplyBehavior — apply a buff/debuff

Core EffectData sets `<Behavior value="##id##"/>` on the anonymous class default. For effect `Foo` with the field omitted, use `sc2_graph_explain` on Effect/Foo, field `Behavior`, and check the expanded ID in the active Behavior Catalog. If no layer overrides the default, Behavior/Foo is the target. If a named parent sets `Behavior` to `Bar`, the effect applies Behavior/Bar even when Behavior/Foo exists. An explicit empty value clears the link. Use `sc2_graph_effective_references` for the reverse check. Report the winning source and target, and flag incomplete dependency or parent evidence before suggesting edits.

```xml
<CEffectApplyBehavior id="MyStunApply">
    <Behavior value="MyStunBehavior"/>
    <ValidatorArray index="0" value="IsTargetAlive"/>
</CEffectApplyBehavior>
```

### CEffectRemoveBehavior — strip a buff

```xml
<CEffectRemoveBehavior id="MyBuffRemove">
    <Behavior value="MyBuff"/>
</CEffectRemoveBehavior>
```

### CEffectSearch — AoE by radius

```xml
<CEffectSearch id="MyAoeSearch">
    <AreaArray index="0" Radius="2.5" Effect="MyAoeDamage"
               TargetFilters="Visible,Alive;Self,Ally,Neutral,Dead"/>
    <SearchFlags index="SameCliff" value="1"/>   <!-- ignore units on different cliff levels -->
</CEffectSearch>
```

### CEffectEnumArea — custom-shape AoE

```xml
<CEffectEnumArea id="MyLineAoe">
    <AreaArray index="0" Effect="MyAoeDamage" Radius="2" Arc="30" Distance="8"/>
</CEffectEnumArea>
```

### CEffectLaunchMissile — spawn a projectile

```xml
<CEffectLaunchMissile id="MyMissileLaunch">
    <Mover value="MyMissile"/>
    <ImpactEffect value="MyMissileImpact"/>
    <LaunchMissileFlags index="DeleteOnImpact" value="1"/>
    <ImpactLocation><Effect value="TargetPoint"/></ImpactLocation>
</CEffectLaunchMissile>
```

### CEffectCreateUnit — spawn a unit

```xml
<CEffectCreateUnit id="SpawnMyUnit">
    <UnitType value="MySpawnUnit"/>
    <Owner value="Caster"/>              <!-- Caster, Neutral, etc. -->
    <Count value="1"/>
</CEffectCreateUnit>
```

### CEffectIssueOrder — command a unit

```xml
<CEffectIssueOrder id="ForceAttack">
    <Ability value="Attack"/>
    <AbilityCmd value="Attack"/>
</CEffectIssueOrder>
```

### CEffectModifyPlayer — modify a player resource

```xml
<CEffectModifyPlayer id="GrantMinerals">
    <Owner value="Caster"/>
    <Resource index="Minerals" value="50"/>   <!-- add 50 minerals to caster's player -->
</CEffectModifyPlayer>
```

---
