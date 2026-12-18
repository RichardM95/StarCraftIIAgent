# SC2 Data Editor – Units & Abilities

## Ability Subtypes Reference

| XML Type | Use case |
|---|---|
| `CAbilEffectTarget` | Targeted — range + arc, fires effect at point or unit |
| `CAbilEffectInstant` | No-target instant cast (self-buff, passive trigger) |
| `CAbilBehavior` | Toggle a behavior on/off |
| `CAbilBuild` | Build a structure (button on a worker) |
| `CAbilTrain` | Train a unit at a building |
| `CAbilResearch` | Research an upgrade at a building |
| `CAbilMorph` | Transform the caster unit into a different unit type |
| `CAbilMorphPlacement` | Morph that requires a placement target (e.g. Barracks → Flying) |
| `CAbilHarvest` | Harvest resources (worker gather) |
| `CAbilInteract` | Interact with a target (e.g. repair) |
| `CAbilInventory` | Manage item inventory |
| `CAbilLearn` | Spend XP/points to learn a skill (hero talents) |
| `CAbilMerge` | Merge multiple units into one |
| `CAbilMove` | Override movement command |
| `CAbilQueue` | Queue sub-abilities (used for multi-stage abilities) |
| `CAbilRally` | Set a rally point |
| `CAbilRevive` | Revive a dead hero |
| `CAbilSpecialize` | Hero specialization/talent selection |
| `CAbilStop` | Stop command |
| `CAbilTransport` | Load/unload transport |
| `CAbilWarpTrain` | Train via Warp Gate mechanic |
| `CAbilArmMagazine` | Arm + fire (e.g. nuclear launch: arm first, then fire separately) |

---

## Ability Fields Reference

### Set ID — shared command buttons

`Set ID` is a string shared across multiple abilities. When a player issues an order or sends a unit to a selection with a `Set ID`, **all abilities with the same Set ID** on that unit respond. Used for `BurrowDown`/`BurrowUp` so holding a `Burrow` key issues for the correct morph ability:

```xml
<CAbilMorph id="BurrowDown_Zergling">
    <CmdButtonArray index="Execute" DefaultButtonFace="Burrow" SetId="BrwD"/>
</CAbilMorph>
<CAbilMorph id="BurrowDown_Roach">
    <CmdButtonArray index="Execute" DefaultButtonFace="Burrow" SetId="BrwD"/>
</CAbilMorph>
```

### Cooldown Location

Controls which scope the cooldown is shared across:

| Value | Meaning |
|---|---|
| `Ability` | Default — cooldown is per-ability instance on this unit |
| `Unit` | Shared across all morphed forms of the same unit |
| `Player` | All units of this player share one cooldown (global per-player) |
| `Global` | All players share one cooldown (fully global) |

### Cooldown Operation

How a dynamic cooldown modification (e.g. from an upgrade or behavior) is applied:

| Value | Effect |
|---|---|
| `Add` | Add to remaining cooldown |
| `Add if Not In Cooldown` | Add only if ability is not currently on cooldown |
| `Max` | Set to whichever is larger (current vs. new) |
| `Min` | Set to whichever is smaller |
| `Multiply` | Multiply remaining cooldown |
| `Set` | Override remaining cooldown directly |

### Charge System

Abilities with charges can be used multiple times before triggering a cooldown:

| Field | Purpose |
|---|---|
| `Count Max` | Maximum charge count |
| `Count Start` | Charges available at game start |
| `Count Use` | Charges consumed per use (usually 1) |
| `Time Start` | Initial recharge time |
| `Time Use` | Recharge time per charge restored |
| `Time Delay` | Wait after all charges depleted before recharge begins |
| `Hide Count` | Suppress the charge counter in the UI |

### State Behavior

`State Behavior` links a behavior to the ability's lifecycle — the behavior is created when the ability's state changes (created/destroyed/enabled/disabled). Useful for passive effects that mirror ability availability.

### Shared Flags

| Flag | Effect |
|---|---|
| `Disable While Dead` | Automatically disable ability when unit is dead |
| `Disabled` | Start disabled by default (enable via effect or script) |
| `Register Charge Event` | Allow actor events for charge state changes |
| `Register Cooldown Event` | Allow actor events for cooldown state changes |
| `Skip Preload` | Do not preload ability assets |
| `Snap Target To Unit Radius` | Force-snap target to the edge of the target unit's radius |

### Veterancy Level Min / Skip

Used with hero abilities to gate or skip levels:

- `Veterancy Level Min` — minimum level before this ability is available (for tiered hero abilities)
- `Veterancy Level Skip` — if leveling skips past this level (from bonus XP), behaviour is defined here

### Refund Fraction

`-1` means 100% refund of resources if the ability is cancelled before its "Refundable Stage" (e.g. cancelled mid-build).

---

## Movers (`MoverData.xml`)

File: `Base.SC2Data/GameData/MoverData.xml`

| XML Type | Use |
|---|---|
| `CMoverMissile` | Projectile movement (homing, ballistic, linear) |
| `CMoverAvoid` | Ground unit avoidance mover |
| `CMoverBallistic` | Arc projectile |

```xml
<CMoverMissile id="MyMissile">
    <MotionPhases index="0" MaxSpeed="10"/>   <!-- max speed of the missile -->
</CMoverMissile>

<CMoverAvoid id="Ground2">
    <!-- Ground movement with collision avoidance -->
</CMoverAvoid>
```

---

## Turrets (`TurretData.xml`)

```xml
<CTurret id="MyTurret">
    <YawArc value="360"/>      <!-- rotation arc in degrees (360 = any direction) -->
    <YawRate value="999"/>     <!-- rotation speed (degrees/sec) -->
</CTurret>
```

---
