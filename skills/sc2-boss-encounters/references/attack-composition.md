# Compose Boss attacks

Start with a player decision. Write one sentence that says what the player notices, how they respond, and when the opportunity ends. For example, a firing line locks its direction and gives the player time to step to either side. Choose the parts of the attack that make that decision possible.

## Choose the parts

| Part | Common choices | Output the next part uses |
|---|---|---|
| Target selection and lock | Arena point, position sampled once, a new point per shot, or a unit tracked until lock | The saved point, direction or target unit, its coordinate space, and when it can change |
| Footprint | Circle, annulus, cone, lane, staggered points, or an area that follows a moving object | Center or path, dimensions, and the unit-center or footprint rule |
| Timing | Windup, staggered warnings or releases, flight, periodic pulses, and recovery | Event order and durations. Use the same clock for comparable gameplay intervals |
| Warning | Ground mark, directional guide, target highlight, caster animation, or sound | Which area is threatening, when it becomes dangerous, and whether the player can still change it |
| Delivery | Instant Search, delayed Effect, point missile, Search along a missile's path, beam, moving caster, or a spawned hazard | The actual point, path, or affected unit at which resolution can happen |
| Resolution | Single hit, area Search, distance bands, periodic damage, status effects, or displacement | Eligible units, damage or status applied, and whether each unit can be hit again |
| Feedback | Launch flash or sound, ground impact, hit effect on a unit, or a visible persistent hazard | What the player sees for release, resolved impact, successful hit, or cancellation |
| Lifecycle | Cast gate, overlap rules, recovery, interruption, phase handoff, or hazard expiry | Which cast owns each warning, shot and hazard, and what persists when the cast ends |

Use a part only when it supports the intended attack. A beam can resolve at a point without a missile. A lane can be delivered by a moving projectile, a sequence of ground strikes, or the moving caster. Choose the delivery by when and where each player can be hit.

## Connect the parts

1. **Give the warning and hit the same source of geometry.** Derive them from the locked center, direction, or strike points. If the warning tracks, update both sides until the defined lock event. For a follow-up area with a different footprint, show the additional warning when that area is committed.
2. **Choose where the attack resolves.** For a point missile, resolve at arrival. For a traveling hit, check along the path and define whether each unit can be hit repeatedly. For a lingering hazard, create it at the intended event and give it its own duration, cue and cleanup. Resolve each damage area exactly where the selected delivery says it can occur.
3. **Connect feedback to the event it describes.** Attach launch feedback to release, ground impact feedback to resolved impact, and unit feedback to a real damage or status event. An empty landing may show an explosion. A canceled shot follows its specified cancellation presentation.
4. **Identify what owns delayed work.** In a serial attack, one active cast can hold its strike handles. If casts overlap, associate delayed callbacks and Actors with their cast and, where needed, the specific strike. For each interruption or phase exit, write which pending releases, impacts and hazards cancel, then check that policy before each affected event.
5. **Walk the player route.** Mark a legal escape or counterplay option for the complete pattern, including overlapping areas, hazards that outlast the cast, and terrain. Check the time available from the first cue that tells the player what to do.

## Attack worksheet

Fill in the fields that affect the intended player decision and the implementation.

| Field | Design record |
|---|---|
| Player response | Cue, expected action, latest useful decision point, and reachable safe space |
| Cast entry | Phase, valid target criteria, trigger or Ability command, and whether another cast can overlap |
| Target and footprint | Sampling and lock event, point or direction, shape, dimensions, and eligibility at the edge |
| Event order | Warning, release, first possible harm, last possible harm, and recovery. Mark where each clock starts |
| Delivery and resolution | Effect chain, where it resolves, damage or status, filters, and repeat-hit rule |
| Feedback | Cue Actor and host, launch effect, ground or unit response, and stop event |
| Exit policy | What happens before release, during flight, after a partial impact, and on phase exit |
| Acceptance | Expected positions, releases, impacts, damage and visible cleanup for the cases that can differ |

For a volley or multi-stage attack, add one timeline row per independently timed strike or hazard.

| Strike or hazard | Lock | Warning | Release | Impact or expiry | Cancel behavior |
|---|---|---|---|---|---|
|  |  |  |  |  |  |

## Replace a part safely

| Change | Update together | Verify first |
|---|---|---|
| Point aim to tracking aim | Sampling, lock event, cue position and effect origin | Move before and after lock |
| Point impact to a traveling hit | Path cue, travel search, per-projectile hit limit and terminal feedback | Probe the side and the end of the path |
| One hit to a lasting hazard | Impact-to-hazard handoff, hazard cue, tick interval and expiry | Enter, leave and return while the hazard is active |
| One shot to a volley | Per-strike point, timing, state, output counts and marker ownership | Interrupt between two releases, then replay |
| Replace visuals | Actor events, host, destroy or expiry event and rendered outline | Compare an empty impact, a hit and a cancellation |
| Add a phase | Cast gate, old phase exit policy, bar binding and next rotation entry | Cross a phase threshold during windup |

## Find a campaign mechanic

| Borrow | Source and entry |
|---|---|
| Directional warning with a traveling hit | [Taldarion](rwdr-sotp-case-studies.md#taldarion-warns-before-a-projectile-crosses-the-lane), `TaldarionPsionicArrowPreview` and missile Search |
| Per-shot aim and warning ownership | [Eledis](rwdr-sotp-case-studies.md#eledis-gives-each-missile-its-own-warning), per-volley trigger, marker and launch |
| Falloff plus staggered pulse fans | [Nightling](rwdr-sotp-case-studies.md#nightling-separates-the-fireball-from-staggered-frost), SoulBlast and `LaziotSoulBilizzard` |
| Caster-hosted warning and separate resolution | [Moriy](rwdr-sotp-case-studies.md#moriy-drives-warning-and-resolution-from-separate-events), Behavior expiry and cone searches |
| Distinct landing points and distance bands | [Yagdra](supreme-case-studies.md#yagdra), acid missile Persistent and Impact Search |
| Directional ground arc, active beam and periodic damage | [Zurvan](supreme-case-studies.md#zurvan), prep arc and lightning chain |
| Projectile and independently timed damage zone | [Slivan](supreme-case-studies.md#slivan), puke missile and puddle Behavior |
| Charge length, moving area and displacement | [Kraith](supreme-case-studies.md#kraith), ground guide and forward Search |

The linked cases identify the source maps and objects. Their declared fields and event chains support design choices. Measure the new map's rendered cues and gameplay timing independently.

## Combine parts on a test map

These are design examples. Give each new combination its own gameplay and player-view test.

| Combination | Player decision and mechanism | First test |
|---|---|---|
| Tracking aim, then a fixed traveling sweep | During tracking, show an aim cue. Lock the final direction, show the full lane and allow a sideways dodge. Use the missile's Search to deal damage along the lane. | Move once before lock and once after it. Confirm the warned lane and actual hit route agree. Check that an empty terminal arrival follows its own feedback rule |
| Staggered missiles with one lingering impact | Show every planned landing point. Only the marked lingering strike creates a timed hazard at impact. Give that hazard a visible duration and preserve a usable exit around it. | Dodge the first impact and leave the later hazard. Check that impact, hazard spawning and periodic damage occur at their own events. Interrupt the volley before the lingering strike and verify the intended hazard outcome |
| Directional pressure followed by delayed ground strikes | Warn one sector and leave a reachable exit. After it resolves, lock delayed ground strikes around the new player position and show their points before release. | Take each advertised exit. Confirm the follow-up has its own warning time and leaves a route out when it overlaps with any remaining hazard |

For source examples, pair Taldarion's traveling Search or Eledis's independent landing cues with Slivan's persistent hazard or Zurvan's sector warning. Check how the original triggers connect the parts before borrowing the design. [Custom campaign cases](rwdr-sotp-case-studies.md) · [Supreme cases](supreme-case-studies.md)

## Two worked designs for the Boss Mechanics Laboratory

| Design field | Tracking lane sweep | Three bombs with a lingering zone |
|---|---|---|
| Player response | Steer the moving aim during sampling, then step across the locked lane | Leave the marked landings and route around the third impact |
| Shared location | Save the final direction. Use the same start, angle and end for the ground cue and missile route | Save one point per bomb. The third bomb's cue, impact and zone share its saved point |
| Delivery and harm | One moving missile searches along its path. A per-cast hit record limits each victim to one hit | Each arrival resolves one ground burst. The third spawns a four-second zone with a half-second damage tick |
| Feedback | Moving aim, fixed red lane, visible round, one terminal burst and separate cancellation cue | A distinct third warning, impact bursts on empty ground and a continuing zone cue |
| Exit policy | Interrupt removes the direction cue and the live round. Prior damage remains applied | Interrupt stops pending bombs. An established zone expires on its own, and arena reset clears it immediately |
| Acceptance | Compare pre-lock and post-lock movement, side-of-lane boundaries, terminal feedback and interruption in flight | Compare three ordinary impacts, evasion, a canceled third bomb, entry and exit from the zone and reset while it exists |

Translate the chosen parts into [GUI, Catalog and Actor implementation](attack-implementation.md). Then use the [playtest and acceptance cases](playtest-acceptance.md) that distinguish the new combination's normal, dodge and interruption paths.
