# SC2 Data Editor – Effects & Weapons

## Effect Subtype Reference

Full list of all `CEffect*` subtypes for awareness:

| Subtype | Purpose |
|---|---|
| `CEffectSet` | Sequence multiple effects |
| `CEffectDamage` | Deal HP damage |
| `CEffectApplyBehavior` | Apply a buff/debuff behavior |
| `CEffectRemoveBehavior` | Strip a behavior |
| `CEffectSearch` | AoE by radius — runs sub-effect on all hits |
| `CEffectEnumArea` | Custom-shape AoE (arc, line) |
| `CEffectLaunchMissile` | Spawn a projectile that delivers an impact effect |
| `CEffectCreateUnit` | Spawn a unit |
| `CEffectIssueOrder` | Command a unit to perform an ability |
| `CEffectModifyPlayer` | Modify player resources (minerals, gas, supply) |
| `CEffectModifyUnit` | Modify unit vitals or stats directly |
| `CEffectCreatePersistent` | Create a timed persistent area (for abilities like Psi Storm) |
| `CEffectDestroyPersistent` | End a persistent effect early |
| `CEffectSwitch` | Conditional branch — pick effect by index |
| `CEffectRandom` | Random branch — pick from effect array randomly |
| `CEffectTeleport` | Move a unit to a new location instantly |
| `CEffectMorph` | Transform a unit into a different unit type |
| `CEffectTransferBehavior` | Move a behavior from one unit to another |
| `CEffectCancelOrder` | Cancel a unit's current order |
| `CEffectUserData` | Execute a user-data-driven branch (custom data lookups) |
| `CEffectLastTarget` | Re-use the final target from a previous effect |
| `CEffectUseCalldown` | Trigger a calldown ability |
| `CEffectLoadContainer` | Load a unit into transport |
| `CEffectRedirectMissile` | Change a missile's target mid-flight |
| `CEffectApplyForce` | Push a unit (physics force — used by e.g. Shockwave) |

---

## Effect Common Fields

These fields appear on most or all `CEffect*` types:

| Field | Purpose |
|---|---|
| `ValidatorArray` | AND gate — if any validator returns false, effect is skipped and linked actor event is suppressed |
| `Chance` | 0.0–1.0 probability the effect executes (default 1.0 = always) |
| `DebugTrace` | When `1`: shows visual debug markers in Test Mode at launch/impact locations |
| `CasterHistory` | Saves the effect in the caster's Effect History Limit (used by some validators) |
| `CanBeBlocked` | If `1`, queries the target unit's Block Chance — sends actor sub-event `Blocked` if blocked |

### Markers — prevent re-hitting in AoE

Markers tag a unit as already hit by this effect instance, preventing double-hits in area effects:

```xml
<CEffectSearch id="MySplash">
    <MarkerArray index="0" MatchFlags="Link" MismatchFlags=""/>
    <!-- Units already tagged with "Link" are skipped; new hits get tagged -->
</CEffectSearch>
```

Use `CValidatorUnitCompareMarkerCount` to gate effects based on marker state.

### Response & AI Notify Flags

| Field | Values | Meaning |
|---|---|---|
| `ResponseFlags` | `Acquire` | Target starts attacking the caster |
| `ResponseFlags` | `Flee` | Target runs away from caster |
| `AINotifyFlags` | `HelpFriend`, `HurtEnemy`, `HurtFriend`, `MajorDanger`, `MinorDanger` | Trigger AI threat/help response |

### First-effect targeting rule

The **first effect in an ability's effect chain** determines the ability's targeting type. If you need a targeted ability (click on unit or point), the root effect must be a type that accepts and uses a target. `CEffectIssueOrder` as the **first** effect will make the ability untargetable — place a `CEffectSet` first or ensure the ordering accounts for this.

---

## Damage Kind & Attribute Bonuses

| Kind | Notes |
|---|---|
| `Melee` | Affected by armor, melee upgrades |
| `Ranged` | Affected by armor, ranged upgrades |
| `Spell` | Ignores armor by default |
| `Splash` | Can hit multiple units |

Attribute bonuses add extra damage vs units with matching attributes:

```xml
<AttributeBonus index="Light" value="10"/>
<AttributeBonus index="Armored" value="5"/>
<AttributeBonus index="Biological" value="15"/>
<AttributeBonus index="Massive" value="20"/>
```

---

## Upgrades (`UpgradeData.xml`)

File: `Base.SC2Data/GameData/UpgradeData.xml`

Upgrades fire an effect chain when researched and can stack in levels:

```xml
<CUpgrade id="MyUpgrade">
    <EditorCategories value="Race:Terran"/>
    <Name value="Upgrade/Name/MyUpgrade"/>
    <EffectArray index="0" value="MyUpgradeEffect"/>
    <MaxLevel value="3"/>   <!-- 0 = no limit, 1 = single-level, 3 = tri-level -->
</CUpgrade>
```

Upgrades commonly fire `CEffectUpgradePlayer` (modify unit stats) or `CEffectApplyBehavior` effects.

---
