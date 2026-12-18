# SC2 Data Editor – Actors & Visuals

## Common Actor Messages (Send)

| Message | Effect |
|---|---|
| `Create` | Create this actor (or a referenced actor) |
| `Destroy` | Destroy this actor |
| `DestroyFinal` | Destroy immediately, no death animation |
| `AnimPlay Attack` | Play animation named "Attack" once |
| `AnimBracketStart Attack Attack` | Start looping anim: Opening/Content/Closing tokens |
| `AnimBracketStop Attack` | Stop the bracketed animation |
| `AnimClear Attack` | Clear a running animation |
| `AnimGroupApply Superior` | Apply animation group (variation set) |
| `SetTintColor {255 128 0 255}` | Tint colour (R G B A 0–255) |
| `SetOpacity 0.5 0` | Set opacity (0.0=opaque, 1.0=transparent); 0=no blend |
| `ModelSwap NewModelId` | Swap the model at runtime |
| `GlowStart` | Start pulsing glow |
| `GlowStop` | Stop pulsing glow |
| `HaloStart` | Start outline halo |
| `HaloStop` | Stop outline halo |
| `HaloSetColor {R G B}` | Set halo colour |
| `StatusSet Status 1` | Set status flag (e.g. Cloak) |
| `SetWalkAnimMoveSpeed 3` | Adjust walk animation playback rate |
| `TerrainSquibActivateGroup MyGroup` | Activate a terrain squib group |
| `SendToRef ::Target Create` | Tell the target actor to Create |

---

## CActorUnit — Full Example

```xml
<CActorUnit id="MyUnitActor" parent="GenericUnitStandard" unitName="MyUnit">
    <!-- Cross-actor messaging alias (e.g. _UnitMedium for medium-sized units) -->
    <Aliases value="_UnitMedium"/>

    <!-- Reusable event macro (defined elsewhere, expands into multiple On entries) -->
    <Macros value="StandardDeathMacro"/>

    <!-- Primary model -->
    <Model value="MyUnitModel"/>
    <AnimBlendTime value="0.300000"/>

    <!-- Construction model shown while building -->
    <BuildModel value="MyUnitBuildModel"/>

    <!-- Portrait model for unit info panel -->
    <PortraitModel value="MyUnitPortrait"/>

    <!-- Placement ghost model -->
    <PlacementModel value="MyUnitPlacement"/>

    <!-- Death variations -->
    <DeathArray index="Normal" ModelLink="MyDeathModel" SoundLink="MyDeathSound" VoiceLink=""/>
    <DeathArray index="Blast" ModelLink="MyBlastDeathModel"/>

    <!-- Unit sounds -->
    <SoundArray index="Ready" value="MyUnit_Ready"/>
    <SoundArray index="What" value="MyUnit_What"/>
    <SoundArray index="Yes" value="MyUnit_Yes"/>
    <SoundArray index="Attack" value="MyUnit_Attack"/>
    <SoundArray index="Pissed" value="MyUnit_Pissed"/>

    <!-- UI icons -->
    <GroupIcon><Image value="Assets\Textures\wireframe-myunit.dds"/></GroupIcon>
    <UnitIcon value="Assets\Textures\btn-unit-myunit.dds"/>
    <HighlightTooltip value="Unit/Tooltip/MyUnit"/>

    <!-- Health bar positioning -->
    <BarOffset value="25"/>
    <BarWidth value="90"/>

    <!-- Actor events -->
    <On Terms="ActorCreation" Send="AnimPlay Birth"/>
    <On Terms="UnitBirth.MyUnit" Send="Create MyBirthEffectActor"/>
    <On Terms="WeaponStart.MyWeapon.AttackStart" Send="AnimBracketStart Attack Attack"/>
    <On Terms="WeaponStop.MyWeapon.AttackStop" Send="AnimBracketStop Attack"/>
    <On Terms="Abil.MyAbility.SourcePrepStart" Send="AnimPlay Spell"/>
    <On Terms="Upgrade.MyUpgrade.Add" Send="AnimGroupApply Superior"/>
    <On Terms="UnitDeathCustomize; IsStatus DeathSuicide 0" Send="Create MyDeathSound"/>
    <On Terms="ActorOrphan" Send="Destroy"/>
</CActorUnit>
```

---

## CActorAction — Weapon Attack Sequence

Used with the `GenericAttack` parent. The three tokens are **Attack**, **Launch**, and **Impact**:

```xml
<CActorAction id="MyWeaponAction" parent="GenericAttack">
    <!-- Attack: play windup animation on the unit actor -->
    <On Terms="ActionStart" Send="AnimPlay Attack ::Creator"/>

    <!-- Launch: spawn projectile model at weapon launch point -->
    <On Terms="ActionLaunch" Send="Create MyProjectileModel ::Creator"/>

    <!-- Impact: spawn explosion model at target -->
    <On Terms="ActionImpact" Send="Create MyImpactModel ::Target"/>
</CActorAction>
```

---

## Actor Parents Reference

| Parent | What it provides |
|---|---|
| `GenericUnitStandard` | Default unit actor — selection circle, health bar, standard events |
| `GenericAttack` | Weapon action actor — Attack/Launch/Impact event tokens |
| `ModelAddition` | Attaches a model to another actor (buff visuals, attachments) |
| `ModelAnimationStyleContinuous` | Looping model (persistent AoE like Psi Storm) |
| `ModelAnimationStyleOneShot` | One-shot model (explosions, birth effects) |
| `BehaviorGlaze` | Applies glaze (overlay) while a behavior is active; uses `buff` token |
| `SoundOneShot` | Plays sound once then auto-destroys |
| `SoundContinuous` | Plays sound until destroyed |
| `Range Abil` | Range indicator for an ability |
| `Range Behavior` | Range indicator for a behavior/aura |
| `Range Weapon` | Range indicator for a weapon |
| `Cursor Splat` | AoE targeting cursor shown during ability targeting |

> **Warning:** When using `Range *` or `Cursor Splat` parents via the editor UI, the editor generates default `<On` events. After creation, **Reset To Parent Value** on the Events field, or manually delete the generated `<On` lines in XML view to avoid duplicate/broken event wiring.

---
