# SC2 Data Editor – Units & Abilities

## Key References

| Resource | URL |
|---|---|
| Data Editor Introduction | https://s2editor-guides.readthedocs.io/New_Tutorials/04_Data_Editor/058_Data_Editor_Introduction/ |
| Units guide | https://s2editor-guides.readthedocs.io/New_Tutorials/04_Data_Editor/059_Units/ |
| Validators guide | https://s2editor-guides.readthedocs.io/New_Tutorials/04_Data_Editor/071_Validators/ |
| Buttons guide | https://s2editor-guides.readthedocs.io/New_Tutorials/04_Data_Editor/075_Buttons/ |
| SC2Mapster wiki | https://sc2mapster.wiki.gg/ |
| Abilities (wiki) | https://sc2mapster.wiki.gg/wiki/Data/Abilities |
| Units (wiki) | https://sc2mapster.wiki.gg/wiki/Data/Units |
| Data Editor settings (wiki) | https://sc2mapster.wiki.gg/wiki/Data_Types |
| ShadowDragon Base.SC2Data (real GameData XML reference) | https://github.com/ShadowDragonSC2/Base.SC2Data/tree/main/GameData |
| **External schema reference** | https://github.com/ShadowDragonSC2/Base.SC2Data/raw/refs/heads/main/.vscode/schemas/catalogsData.xsd — Always consult this for exact fields, attributes, and structure of units, abilities, movers, turrets, requirements, and races. Do not assume fields exist; verify against the schema. |
| **SC2 Unit Catalog IDs** | See skill `sc2data-units-reference` for a full list of all multiplayer unit/structure catalog IDs (editor IDs), races, attributes, and expansion of origin — use when looking up the correct `id` string to reference for a parent or existing unit.

## File Organization Pattern — One File Per Unit

Rather than adding entries into monolithic type-specific files (`UnitData.xml`, `ActorData.xml`, etc.), the recommended approach is to create **one self-contained XML file per unit or feature**. All catalog types for that unit — unit, weapon, effects, abilities, behaviors, actors, models, sounds — live together in that one file.

**Directory structure:**
```
Base.SC2Data/
  GameData.xml                             ← lists all included files
  GameData/
    Terran/NCO/Herc/
      Herc.xml                             ← all data for Herc in one file
    Zerg/MyUnit/
      MyUnit.xml                           ← all data for MyUnit in one file
```

**`GameData.xml`** at the mod root uses `<Includes>` to register each file:
```xml
<?xml version="1.0" encoding="utf-8"?>
<Includes>
    <Catalog path="GameData/Terran/NCO/Herc/Herc.xml"/>
    <Catalog path="GameData/Zerg/MyUnit/MyUnit.xml"/>
</Includes>
```

**Each unit file** uses a single `<Catalog>` root containing all data types for that unit in sequence:
```xml
<?xml version="1.0" encoding="UTF-8"?>
<Catalog>
    <!-- Button -->
    <CButton id="MyUnit" .../>\

    <!-- Unit -->
    <CUnit id="MyUnit" parent="Generic_Unit_Ground">...</CUnit>

    <!-- Weapon + its effects -->
    <CWeaponLegacy id="MyUnit_Weapon">...</CWeaponLegacy>
    <CEffectDamage id="MyUnit_Weapon@Damage">...</CEffectDamage>

    <!-- Ability + its effects + behaviors -->
    <CAbilEffectTarget id="MyUnit_Ability">...</CAbilEffectTarget>
    <CEffectSet id="MyUnit_Ability@Set">...</CEffectSet>
    <CBehaviorBuff id="MyUnit_Ability@Buff">...</CBehaviorBuff>

    <!-- Actor, Model, Sound -->
    <CActorUnit id="MyUnit" unitName="MyUnit">...</CActorUnit>
    <CModel id="MyUnit" parent="Unit">...</CModel>
    <CSound id="MyUnit@Death" parent="Zerg_ExplosionSmall"/>

    <!-- Requirement -->
    <CRequirement id="MyUnit@Use"/>

    <!-- Data collection — groups entries for the editor UI -->
    <CDataCollectionUnit id="MyUnit">
        <DataRecord Entry="Unit,MyUnit"/>
        <DataRecord Entry="Actor,MyUnit"/>
        <DataRecord Entry="Model,MyUnit"/>
        <DataRecord Entry="Weapon,MyUnit_Weapon"/>
    </CDataCollectionUnit>
</Catalog>
```

**To add a new unit:**
1. Create `GameData/YourFaction/UnitName/UnitName.xml` with a `<Catalog>` root.
2. Add `<Catalog path="GameData/YourFaction/UnitName/UnitName.xml"/>` to `GameData.xml`.

> See [ShadowDragon Base.SC2Data](https://github.com/ShadowDragonSC2/Base.SC2Data) — `GameData.xml` for the include list, and any unit subfolder (e.g. `GameData/Terran/Campaign/NCO/Herc/Herc.xml`) for a complete self-contained real-world example.

---

## XML Basics

```xml
<?xml version="1.0" encoding="utf-8"?>
<Catalog>
    <!-- Each entry has an id and optionally a parent to inherit from -->
    <CUnit id="MyHero" parent="Zergling">
        <!-- Fields that differ from the parent only -->
        <LifeMax value="500"/>
        <ShieldsMax value="0"/>
        <Speed value="4.13"/>
    </CUnit>
</Catalog>
```

**Rules:**
- The `id` attribute is the data key used everywhere else in data and Galaxy.
- If `parent` is omitted, the entry has no explicit parent (inherits from default base).
- Only fields that **differ** from the parent need to be written — everything else inherits.
- `default="1"` marks an entry as the default override for that type.
- Commented-out XML (`<!-- ... -->`) is live documentation left by Blizzard; safe to reference but not active.
- Arrays use `index` to address specific slots: `<WeaponArray index="0" Link="MyWeapon"/>`.

---
