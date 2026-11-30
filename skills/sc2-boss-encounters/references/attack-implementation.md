# Boss attacks and telegraphs

Use this reference to trace a reference encounter or to author one attack for a new map. Complete one attack from target selection through cleanup before adding it to a rotation.

## Read the attack in order

Follow the start gate and target selection through warning, release, resolution, and recovery. Locate the cleanup path for each pending effect, then compare it with the normal path. Use the [attack worksheet](attack-composition.md#attack-worksheet) to record the parts you want to reuse or change.

## Wire the gameplay and warning

1. **GUI selects the attack and target.** A map trigger checks the active phase and target, saves any point or direction that must stay fixed, and issues a point, unit or no-target Ability command. Use an order when the attack should participate in cast restrictions and the order queue. For arena hazards placed by the map, create the root Effect on the chosen point and provide the caster if the chain uses caster-relative searches or validators. Sample a new target only where the design deliberately retargets.
2. **Catalog owns the hit sequence.** Follow the Ability's command and effect links to the root Effect. Use a `CEffectCreatePersistent` for a delay or repeated pulses, a `CEffectEnumArea` for a footprint and target filters, and a `CEffectDamage` or Apply Behavior leaf for the result. A `CEffectLaunchMissile` can add travel time before its Impact Effect or sweep along its path via a Search Effect. Note whether a search uses the caster, the sampled target point, a tracked unit or the projectile path. Record separate times for warning start, projectile release, first damage and last damage.
3. **Actor events present the mechanic.** Use an Ability prep event for a cue on the caster, an Effect event for a cue created by the same effect tree as the hit, or Behavior On/Off for a cue tied to a windup on a unit. Check actual event names in the target dependencies. Use a ground marker, line or arc to show where to move when direction matters. Keep Actor hosting and rotation aligned with the effect context. Match the warning boundary to the damage footprint and state any intentional margin. Add animation or sound where it helps the player pick out the cue. Use the [SC2 Actor System](../../sc2-actor-system/SKILL.md) for host, site operations and event-term details.
4. **Give every warning a cleanup path.** For a persistent Actor, use the corresponding completion or stop event, or a bounded one-shot for a cue with a fixed lifetime. Match the scope to the cast instance so one cast finishing leaves other warnings intact. Stopping a GUI rotation and clearing its orders are separate from handling effects already launched. For each committed cast, choose whether it finishes or is canceled. If it must cancel, verify the relevant validators and removal events at the damage stage as well as the warning's stop path. Actor messages and visual timers control presentation. Gameplay resolves independently.

## Choose a pattern

Use the patterns as starting recipes. When an attack uses several shapes or delivery methods, define how each part connects with the [composition guide](attack-composition.md).

| Pattern | Implementation | What to verify |
|---|---|---|
| Delayed ground circle | Save one point. A Persistent creates a warning at that point, then runs a delayed circle Search. For a missile, use its impact point for the damage and show the landing cue until the intended release or impact boundary. | The hero can move out after the cue appears. A unit arriving inside the marked area before impact can be hit. |
| Caster-centered pulse or frontal cone | Start a timed Behavior for a pulse or an Effect chain for a directional strike. Host the cue at the caster and align it to the Search origin and facing. | Rotate the caster during windup. If the cue locks, the hit keeps its original direction. If it tracks, both turn together until lock. |
| Line, sweep or bombing run | Readably wind up on the caster or mark the lane. Store ordered sample points or offsets. Schedule searches along them through a Persistent, or queue point orders when each shot needs its own cast. | Sweep direction, actual width, intervals, and order replacement match what the warning communicates. |
| Tracking beam or targeted hazard | Bind the cue and gameplay to the same target unit while it tracks. If it should become dodgeable, store the final point at lock and use it consistently from that moment. | The cue follows during tracking and stops at the same moment as the hit location. Handle target death, replacement and movement across the arena boundary. |
| Repeated or staggered hazards | Use a parent Persistent to create pulses or child effects at defined offsets. Each child can own its warning and its delay before damage. | Every damaging child has a readable first cue, overlapping children clean up independently, and the last hit agrees with the intended phase exit policy. |

### Reference encounters

- [Supreme Boss attack case studies](supreme-case-studies.md) covers Yagdra's delayed fireballs, Zurvan's lightning sector and slam, Slivan's projectile and persistent puddle, and Kraith's charge and spine volley.
- [前路渺茫 and 旧日阴影 V4.5 case studies](rwdr-sotp-case-studies.md) covers a projectile that searches during flight, individual missile landing cues, staggered frost hazards, and timed pulse and cone warnings.

## Worked example

**Delayed arena strike.** The design gives the hero a chance to leave a marked circle. Example values are a 2-second windup and a radius of 2.5 map units. Measure the timing in the target map.

1. In GUI, create an attack action with caster and target inputs. Verify the phase is active and the target is valid. Read the target's position once, then issue a point-targeted Ability at the saved point.
2. In the Data Editor, link the Ability's execute command to a Persistent centered on the target point. Configure one delayed pulse at 2 seconds. Point it at a Search that uses the same target point, a 2.5 radius and the intended ground enemy filters. Link the Search to Damage. If the design cancels when the caster dies or is stunned, use a validator that enforces that policy before the Search.
3. Attach a ground ring Actor to the root Effect's start at the saved point. Scale the ring to the Search radius and tie removal to the effect's end. On cancellation, clear the ring and prevent the Search from applying damage. Play the impact flash where the strike resolves, including when the hero has dodged.
4. Let the rotation issue its next order after the intended cast and recovery. If the Ability can be rejected or its queue delayed, verify which event starts its warning and how the scheduler proceeds. A submitted order may wait in the queue before the cast starts.

### Calibrate a circular boundary

- Keep one locked center and one radius for the damage Search and the visible edge. With a scaled splat, measure the visible edge in the player camera. Its asset scale and transparent border affect what the player can read. A radius-driven Actor such as `CActorRange` can provide the edge. Check inherited host size, cliff behavior, and cleanup in the map.
- Decide whether a target's center or its footprint can enter the danger zone. Check effective search flags and unit radii, then verify the actual hit rule in the game. Use a small target and a large one if both can participate.
- If a center-based Search admits targets beyond the intended radius, a `CValidatorLocationCompareRange` on the Damage leaf can compare the candidate's `TargetPoint` against the ancestor Search's `TargetPoint`. Validate that context with edge probes. Keep the explosion linked to the committed impact so it still shows when every target is outside.
- Calibrate on flat ground with a single real impact. Place stationary targets just inside and outside the intended edge in several directions, using separate casts when targets would displace each other. Log actual center distances and life loss. Capture the warning before impact with these targets visible, then check the same cue at the intended zoom and terrain in the arena.
- For multi-point attacks, issue ordinary movement orders from representative starting positions near cliffs and choke points. Confirm the player can reach safety before the first impact. A gap between warning circles can be hard to see or inaccessible on the navigation grid.

## Resolve and cancel projectile attacks

- For each strike, retain the locked point or target and the warning handle. Distinguish the projectile release, resolved impact, and damage to a unit. Give a resolved ground impact its own Actor cue so a successful dodge still produces a visible explosion.
- If the warning unit doubles as the missile destination, preserve it while a valid projectile is in flight. On impact, get the world point before clearing the warning unit. Use the impact point for the explosion Actor and the damage Search. Add a bounded cleanup for shots that never resolve, with enough time for the longest supported flight.
- Define what happens before release, in flight, and after each impact. For a cancelable strike, invalidate only its pending impacts and clear its warnings. Check validity at the impact stage as well as before firing. Decide whether the fired missile disappears, visibly loses power, or completes its flight. Match its presentation to the remaining threat.

During a read-only analysis, record the GUI trigger ID, command or root Effect, Actor event and host, configured timing, final damage leaf, and remaining runtime questions. For an authored attack, use the [isolated playtest and acceptance procedure](playtest-acceptance.md).
