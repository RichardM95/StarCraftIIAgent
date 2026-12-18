# SC2 Data Editor – Behaviors & Validators

## Key References

| Resource | URL |
|---|---|
| Validators guide | https://s2editor-guides.readthedocs.io/New_Tutorials/04_Data_Editor/071_Validators/ |
| Data Editor Introduction | https://s2editor-guides.readthedocs.io/New_Tutorials/04_Data_Editor/058_Data_Editor_Introduction/ |
| SC2Mapster wiki | https://sc2mapster.wiki.gg/ |
| Behaviors (wiki) | https://sc2mapster.wiki.gg/wiki/Data/Behaviors |
| Validators (wiki) | https://sc2mapster.wiki.gg/wiki/Data/Validators |
| ShadowDragon Base.SC2Data (real GameData XML reference) | https://github.com/ShadowDragonSC2/Base.SC2Data/tree/main/GameData |
| **External schema reference** | https://github.com/ShadowDragonSC2/Base.SC2Data/raw/refs/heads/main/.vscode/schemas/catalogsData.xsd — Always consult this for exact fields, attributes, and structure of behaviors and validators. Do not assume fields exist; verify against the schema. |

## Behaviors (`BehaviorData.xml`)

File: `Base.SC2Data/GameData/BehaviorData.xml`

Behaviors are applied to units via `CEffectApplyBehavior` and removed via `CEffectRemoveBehavior` or expiry.

### Behavior Types

| XML Type | Purpose |
|---|---|
| `CBehaviorBuff` | General-purpose buff/debuff; most common type |
| `CBehaviorAttributeModifier` | Modify unit stats (Speed, Armor, HP, etc.) |
| `CBehaviorUnitTracker` | Track units and fire effects at count thresholds |
| `CBehaviorReveal` | Reveal unit (remove stealth or reveal allies to enemies) |
| `CBehaviorAbilityModifier` | Modify ability parameters dynamically |
| `CBehaviorResource` | Resource regeneration (minerals, vespene) |

---

### CBehaviorBuff — General Buff/Debuff

```xml
<CBehaviorBuff id="MyStunBehavior">
    <EditorCategories value="AbilityorEffectType:Targeted"/>
    <Duration value="3"/>                          <!-- seconds; 0 = permanent until removed -->
    <DurationBonusArray index="HeroKills" value="1"/>  <!-- duration bonus per hero kill (if applicable) -->
    <MaxCount value="1"/>                          <!-- max stacking instances on one unit -->

    <!-- While active: disable unit's movement and attack -->
    <DisableArray index="Move" value="1"/>
    <DisableArray index="Attack" value="1"/>

    <!-- Validators to keep behavior active; false = disable while condition fails -->
    <ValidatorArray type="Disable" index="0" value="IsTargetAlive"/>

    <!-- Validators to permanently remove behavior -->
    <ValidatorArray type="Remove" index="0" value="IsTargetAboveHalfHP"/>

    <!-- Periodic effect while behavior is active -->
    <PeriodicEffectArray index="0" value="MyDoTEffect" Period="1"/>

    <!-- Effects fired on apply/expire -->
    <OnUnitBirth value="MyBuffApplyEffect"/>
    <OnRemove value="MyBuffExpireEffect"/>
</CBehaviorBuff>
```

### Key CBehaviorBuff fields

| Field | Purpose |
|---|---|
| `Duration` | How long the behavior lasts (0 = permanent) |
| `MaxCount` | Maximum stacking instances on one unit |
| `DisableArray` | Disable a unit command while active (Move, Attack, Hold, etc.) |
| `PeriodicEffectArray` | Effect fired every N seconds while active |
| `OnUnitBirth` | Effect fired when behavior is first applied |
| `OnRemove` | Effect fired when behavior expires/is removed |
| `InitVitalArray` | Modify a vital when applied (e.g. heal on apply) |
| `VitalMaxArray` | Modify max vital while active |

---

### CBehaviorAttributeModifier — Stat Modifier

```xml
<CBehaviorAttributeModifier id="SpeedBoost">
    <Duration value="10"/>
    <Modification>
        <SpeedMultiplier value="1.5"/>     <!-- 50% speed increase -->
    </Modification>
</CBehaviorAttributeModifier>

<CBehaviorAttributeModifier id="ArmorReduction">
    <Duration value="0"/>                  <!-- permanent until removed -->
    <Modification>
        <LifeArmorBonus value="-2"/>       <!-- reduce armor by 2 -->
    </Modification>
</CBehaviorAttributeModifier>
```

### Common Modification fields

| Field | Meaning |
|---|---|
| `SpeedMultiplier` | Multiply movement speed (1.0 = no change) |
| `LifeArmorBonus` | Add/subtract armor |
| `ShieldArmorBonus` | Add/subtract shield armor |
| `KillBountyModifier` | Multiply kill bounty |
| `DamageDealtFraction` | Multiply outgoing damage |
| `DamageTakenFraction` | Multiply incoming damage |
| `LifeRegenRate` | HP per second regeneration |

---

### Behavior Stacking

```xml
<CBehaviorBuff id="PoisonStack">
    <MaxCount value="10"/>          <!-- allow up to 10 stacks -->
    <Stack value="Duration"/>       <!-- stacking resets duration each application -->
</CBehaviorBuff>
```

Stack modes: `Duration` (reset timer), `None` (add count only), `Any` (max of duration and count).

---

### Aura Pattern (Behavior + Search Effect + Apply)

Auras are implemented as a looping effect on a behavior:

```xml
<!-- 1. The aura behavior on the source unit -->
<CBehaviorBuff id="HealingAuraBehavior">
    <Duration value="0"/>
    <PeriodicEffectArray index="0" value="HealingAuraSearch" Period="1"/>
</CBehaviorBuff>

<!-- 2. A search effect finds nearby allies -->
<CEffectSearch id="HealingAuraSearch">
    <AreaArray index="0" Radius="3" Effect="HealingAuraApply"
               TargetFilters="Alive;Self,Enemy,Neutral,Dead"/>
</CEffectSearch>

<!-- 3. Apply a heal behavior to each found unit -->
<CEffectApplyBehavior id="HealingAuraApply">
    <Behavior value="HealingAuraHeal"/>
</CEffectApplyBehavior>
```

---
