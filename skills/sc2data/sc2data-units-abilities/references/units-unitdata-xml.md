# SC2 Data Editor – Units & Abilities

## Units (`UnitData.xml`)

File: `Base.SC2Data/GameData/UnitData.xml`\
Types: `CUnit`, `CUnitHero`

### Minimal unit override

```xml
<CUnit id="MyUnit" parent="Marine">
    <Name value="Unit/Name/MyUnit"/>          <!-- references GameStrings.txt -->
    <LifeMax value="200"/>
    <LifeArmor value="1"/>
    <ShieldsMax value="0"/>
    <ShieldsArmor value="0"/>
    <EnergyMax value="0"/>
    <EnergyStart value="0"/>
    <Speed value="2.25"/>
    <Sight value="9"/>
    <Radius value="0.375"/>
    <EditorCategories value="Race:Terran"/>
    <AbilArray index="Move" Link="Move"/>
    <AbilArray index="Attack" Link="Attack"/>
    <AbilArray index="Stop" Link="Stop"/>
    <WeaponArray index="0" Link="MarineWeapon"/>
    <Attributes index="Light" value="1"/>
    <Attributes index="Biological" value="1"/>
    <CargoSize value="1"/>
</CUnit>
```

### Hero unit

```xml
<CUnitHero id="MyHeroUnit" parent="Zergling">
    <LifeMax value="600"/>
    <XP index="0" value="0"/>     <!-- XP thresholds per level -->
    <XP index="1" value="300"/>
    <XP index="2" value="600"/>
    <!-- Hero-specific fields -->
</CUnitHero>
```

### Key unit fields

| Field | Purpose |
|---|---|
| `LifeMax` | Max HP |
| `LifeArmor` | Armor value |
| `ShieldsMax` | Protoss shields |
| `EnergyMax` / `EnergyStart` | Mana pool |
| `Speed` | Movement speed |
| `Sight` | Vision radius |
| `Radius` | Collision radius |
| `Height` | Flight height |
| `AbilArray` | Abilities attached to this unit |
| `WeaponArray` | Weapons attached to this unit |
| `BehaviorArray` | Default behaviors on spawn |
| `CargoSize` | Transport slots consumed |
| `FoodCost` | Supply cost |
| `Attributes` | Light/Heavy/Biological/Mechanical/Psionic/Massive/Structure/Hover |
| `MovementType` | Ground/Fly/Burrowed/Cliff |
| `PlacementRadius` | Footprint radius for placement |
| `EditorCategories` | Organizational tags (Race, AbilityorEffectType, etc.) |

### Terran flying building cost pitfall

Several Terran buildings can **lift off** (fly). Each has a *separate* `CUnit` catalog entry with a `Flying` suffix. If the flying form's inherited cost is higher than the overridden grounded cost, **SC2 charges the difference when the building lifts off or lands**.

**Rule:** whenever you override a Terran building's cost, also override its `Flying` variant to match.

**Confirmed flying variants** (PlanetaryFortress cannot lift off and has NO flying variant):

| Grounded CUnit | Flying CUnit |
|---|---|
| `CommandCenter` | `CommandCenterFlying` |
| `OrbitalCommand` | `OrbitalCommandFlying` |
| `Barracks` | `BarracksFlying` |
| `Factory` | `FactoryFlying` |
| `Starport` | `StarportFlying` |

---

### Terran alternate-state building cost pitfall

Several Terran buildings have **alternate-state CUnit entries** that inherit the original base-mod cost. If the alternate state's inherited cost differs from your override, SC2 charges or refunds the difference when the state changes.

**SupplyDepotLowered** — when a Supply Depot is lowered underground it becomes a separate `CUnit`. Always match its cost to `SupplyDepot`.

| Primary CUnit | Alternate CUnit | Trigger |
|---|---|---|
| `SupplyDepot` | `SupplyDepotLowered` | Player lowers/raises depot |

**TechLab add-on variants** — each building that can build a TechLab has its own CUnit (e.g. `BarracksTechLab`). Always match all three to the generic `TechLab` cost.

| Generic CUnit | Building-specific CUnit |
|---|---|
| `TechLab` | `BarracksTechLab` |
| `TechLab` | `FactoryTechLab` |
| `TechLab` | `StarportTechLab` |

**Reactor add-on variants** — same pattern as TechLab. Always match all three to the generic `Reactor` cost.

| Generic CUnit | Building-specific CUnit |
|---|---|
| `Reactor` | `BarracksReactor` |
| `Reactor` | `FactoryReactor` |
| `Reactor` | `StarportReactor` |

**Rule:** whenever you override `SupplyDepot`, `TechLab`, or `Reactor`, override all their variant CUnit IDs to match.

---

### Zerg morph/burrowed unit cost pitfall

When a Zerg unit can **uproot, burrow, or morph**, SC2 uses a *separate* `CUnit` catalog entry for the transformed form. If that alternate form's `CostResource` (inherited from the base mod) is higher than the primary form's overridden cost, **SC2 charges the mineral/vespene difference when the unit transitions between states**.

**Rule:** whenever you override a Zerg unit's cost in `UnitData.xml`, you must also override the cost of ALL its morph-target variants to match.

**Confirmed variant IDs:**

| Primary CUnit | Variant CUnit | Transition |
|---|---|---|
| `SpineCrawler` | `SpineCrawlerUprooted` | Uproot/replant |
| `SporeCrawler` | `SporeCrawlerUprooted` | Uproot/replant |
| `SwarmHost` | `SwarmHostBurrowed` | Burrow to attack |
| `Lurker` | `LurkerBurrowed` | Burrow to attack |

**Units with suspected variants — confirm catalog ID with user before writing override:**

| Primary CUnit | Suspected variant | Confirm? |
|---|---|---|
| `Zergling` | `ZerglingBurrowed` | Yes |
| `Drone` | `DroneBurrowed` | Yes |
| `Queen` | `QueenBurrowed` | Yes |
| `Roach` | `RoachBurrowed` | Yes |
| `Baneling` | `BanelingBurrowed` | Yes |
| `Hydralisk` | `HydraliskBurrowed` | Yes |
| `Infestor` | `InfestorBurrowed` | Yes |
| `Ultralisk` | `UltraliskBurrowed` | Yes |
| `Viper` | `ViperBurrowed` | Yes |

**Workflow:** When modifying any Zerg unit cost, check sc2data-units-reference for known variants. If the variant ID is not in the confirmed list above, **ask the user to verify the catalog ID** from the SC2 Data Editor before writing the `CUnit` override.

### Race supply cap (`RaceData.xml`)

```xml
<CRace id="Prot">
    <StartingUnitArray index="1" Count="12"/>   <!-- starting workers -->
    <FoodCeiling value="275"/>                  <!-- max supply -->
</CRace>
```

---
