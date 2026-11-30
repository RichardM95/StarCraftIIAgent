# 前路渺茫 and 旧日阴影 V4.5 attack case studies

These cases use the V4.5 voice-remaster campaign supplied by the user. Each map below declares `Mods/RwDR_Mod.SC2Mod`. The Catalog identifiers refer to that mod's `Base.SC2Data/GameData`. The map's generated `MapScript.galaxy` identifies the scheduled cast, while the Catalog identifies the warning, effect and Actor links. Durations are configured values. Player-view timing and effective boundaries require a run of the target build.

| Map | Boss | Selected pattern |
|---|---|---|
| `Maps/RWDR/Mission 9.SC2Map` | 戴尔达利安 (Taldarion) | A warned lane with a projectile that searches along its flight path |
| `Maps/SOTP/zMission_8.SC2Map` | 伊莱迪斯 (Eledis) | Separately aimed missile shots with independent landing cues |
| `Maps/SOTP/zMission_5.SC2Map` | 奥尔斯塔里安 (Nightling) | A delayed fireball and a separate series of frost impacts |
| `Maps/SOTP/zMission_10.SC2Map` | 莫里 (Moriy) | A self-centered pulse and a delayed forward cone |

## Taldarion warns before a projectile crosses the lane

- **Targeting and warning.** `Phase 3 Start` orders `TaldarionPsionicArrow` at Tolaris's current position. `TaldarionPsionicArrowInitialPersistent.Start` creates a directional quad through `TaldarionPsionicArrowPreview`. Its configured length is 15, its width is 0.75, and its cleanup timer is 2 seconds.
- **Delivery.** The Persistent schedules a missile after a configured 2-second period, gated by `CasterNotDeadStunnedorSilenced`. `TaldarionPsionicArrowLaunchMissile` uses `SearchEffect` and `DynamicSearchArea` with the 0.75-wide rectangular Search. The terminal `TaldarionPsionicArrowImpactDummy` is a point effect with no explicit damage child. The moving Search applies the damage.
- **Feedback.** `TaldarionPsionicArrowAttack` owns the launch sound. `TaldarionPsionicArrowDamageAttack` defines a separate model and sound for the damaged unit.
- **Reuse.** Use an advancing hit area when the dodge is sideways out of a line. Test units near the start, middle and end of the warned lane. Test the lane and each hit separately from the projectile's arrival at its terminal point.

## Eledis gives each missile its own warning

- **Targeting and warning.** `gf_ArchangelMissilepod` samples a point around Byron before each order while the phase HP condition holds. Each `ArchangelEledisMissilePodPersistent.Start` creates a ground marker and its targeting sound. The marker plays birth, stand and death animations, with a 3.25-second close timer.
- **Delivery.** The Persistent starts the actual missile after a configured 3-second delay, with the caster as its time-scale source. `ArchangelEledisMissilePodLaunchMissile` checks `CasterNotDead`, then flies to its sampled point and resolves a splash Damage effect. The phase script can modify the damage amount, so check the active phase before quoting damage.
- **Feedback.** `ArchangelEledisMissilePodAttack` binds a muzzle model and launch sound, and binds a blast model and impact sound separately. For the separate small-nuke pattern, `ArchangelEledisSmallNukeCP` owns the ground cue. The child detonation Persistent creates the falling model, and `ArchangelEledisSmallNukeDamage.Start` removes it and triggers the point explosion.
- **Reuse.** Decide whether a volley locks every point at the beginning or reacquires a point for each shot. Assign an independent marker and cleanup path to each pending impact. If a falling model represents an effect-timed strike, align its end with the actual damage event.

## Nightling separates the fireball from staggered frost

- **Targeting and warning.** `Nightling Abilities` uses `SoulBlast` aimed at Byron's position and `LaziotSoulBilizzard` aimed at sampled nearby points in the same rotation. The fireball's warning model follows `SoulBlastCreatePersistent.Start` and `.Stop`.
- **Delivery.** The fireball launches after the Persistent's configured 1.26-second delay. Its launch validator checks the caster state, and the missile resolves point splash with three damage bands. Each `BilizzardPeriodSet` instead starts an ice-ring presentation branch and a damage branch. The damage branch uses a configured 0.4-second delay before its radius-2.5 Search.
- **Feedback.** `SoulBlastAttack` has separate launch and impact assets. The frost ring follows `BilizzardDummySearch.Start`, while the frost impact sound follows the later `BilizzardSearchArea.Start`.
- **Reuse.** Give repeated ground hazards a fresh cue for each damaging pulse. Measure a late-arriving unit's response window against the nearest active pulse. Check the effect's timing as well as the interval between the map's Ability orders.

## Moriy drives warning and resolution from separate events

- **Targeting and warning.** The phase triggers issue `MoriyBossQ` without a target and aim `MoriyBossE` at Byron's position. The Q warning Actor starts and closes on the Q Behavior's on and off events. The E warning uses a caster-hosted arc with declared angle 135, radius 13.5 and a 3-second close timer.
- **Delivery.** Q uses a Behavior with a configured duration of 3 seconds. Its expiry points to a radius-8.5 Search that applies damage and silence, and its removal validator checks caster state. `MoriyBossEEPersistent` schedules two successive cone Searches from the caster. The second has the damage child. Its declared angle is 135 and radius is 13.
- **Feedback.** `MoriyBossQImpactModel` plays on the actual Q Search start. `MoriyBossEDamageAttack` defines a hit model and sound for the cone's damage event.
- **Reuse.** Test the warning, release, and status effect as distinct observations. Interrupt the cast during windup and verify both Actor cleanup and gameplay. Compare the cone's visible edge to the Search footprint in the target arena.
