# Boss attack playtest and acceptance

Use this procedure for a new or changed attack on an explicit map build. Start with one attack in isolation. Use the normal Ability or GUI entry point that the encounter uses.

## Define the test

Start on a level, open map with clear terrain, one test target and space to dodge. Add stationary boundary probes only for the cases that need them. Test climbs, cliffs and obstacles on the intended encounter terrain after the level baseline passes.

- Record the tested map or archive identity, game speed, player camera, unit and starting position. Write the expected warning, launch count, impact count and damage for each case. State what interruption should cancel before release and in flight.
- Start with a stationary target inside the threat so first damage is observable. Use the same build and starting conditions for the corresponding dodge case. If an automatic run orders movement or interrupts the cast, identify that case on screen before the warning and allow a normal cast to be run on its own.
- Record gameplay events in a Bank or runtime log. Record the cue, projectile and impact from the player's view. Record the game clock for gameplay and capture timestamps for screen measurements.

## Run the relevant cases

| Case | Gameplay evidence | Player-view evidence |
|---|---|---|
| Normal cast with a target inside | Planned strikes resolve and the intended target first loses life or shields at impact | The warning is readable, the launch and ground impact are visible when applicable, and the health change is identifiable |
| Dodge or intentionally miss | A normal cast still resolves all planned impacts. The dodging target takes zero damage | An ordinary movement order reaches safety before the first harmful impact. Ground impacts remain visible after the player leaves |
| Just inside and outside the cue | Save actual target distances and damage on both sides, using the attack's center or footprint rule | The main edge communicates the tested boundary at the intended camera and zoom |
| Interrupt before release | No projectile launches or impacts for a fully canceled cast. The cast's warning is cleared | The warning clears when the interrupt is acknowledged |
| Interrupt after release | The planned number of already-fired projectiles is recorded. Count only impacts and damage that the policy permits | Check warning removal and what the fired projectile does on screen |
| Interrupt after an earlier impact, or end a phase with overlapping casts | Previous damage remains recorded. Canceled future effects stop, and cleanup leaves any other valid cast intact | Only warnings and visuals owned by the canceled cast change |

For tracking or direction-lock attacks, move the target or rotate the caster during windup and check that the warning and eventual impact follow the documented lock rule. On cliff-heavy maps, repeat dodge tests at the edge and choke points that players use. For a three-shot volley designed to cancel after the first release, **one launch, zero resolved impacts, and zero damage** can be the expected result. The normal and dodge cases should still show all three impacts.

## Measure and report

1. Log warning creation, release, resolved impact, damage, interruption and marker removal as distinct events. For a multi-point attack, record enough information to identify the threatened point that first damages the player. Report elapsed game time from the log when discussing engine timing.
2. In the capture, find the first frame with the relevant warning and the first frame with a visible health or shield change. For cancellation, find the first visible interrupt indication and the first frame where its warning has cleared. Use timestamps around each transition. If both changes first appear in one sampled frame, say that and report the sampling interval. Capture gaps or occluded cues limit the precision of the result.
3. State which build and cases passed. Use the [offline validation route](../../../wiki/guides/offline-testing.md) for `static validation passed` and `packaged runtime passed`. A packaged run with a Bank supports the gameplay cases observed in that run. Report a visual check only for the presentation observed in that build. Keep editor acceptance scoped to an actual editor run.

## Diagnose what the player saw

| Symptom | First checks |
|---|---|
| Warning appears with no projectile | Check the release event and missile Actor separately. Confirm whether this was a normal or pre-release interruption case |
| Projectile flies with no explosion | Check whether it had a valid destination through impact. Compare the impact event with the ground Actor's point and lifetime. A canceled projectile and a missed target have different expected impact counts |
| A checkerboard sphere appears at a warning or destination | Identify the spawned unit at that location. Check that a unit Actor is explicitly bound to its unit ID, that the Model resolves through the active dependencies, and that the packaged map renders that Actor during the same phase |
| A warning or hazard keeps the base model's color | Check the rendered material after the Actor tint. Use a separately tintable range icon or model when the color communicates a different response or danger |
| An eruption looks smaller than its warning | Compare the same center before and during the hit with a fixed camera. Match the visible ground spread to the tested damage footprint. Adjust the ground art or horizontal scale before changing any damage radius |
| An outside target takes damage | Compare the unit's measured position, search flags and unit radius with the visible edge. Test the damage validator in the actual effect chain |
| An apparent safe opening still leads to damage | Trace the actual movement route and time available, then check height, obstacles and neighboring impact areas |
| A mark or missile remains after interrupt | Trace the interrupt acknowledgement, warning destruction and projectile termination independently. Replay immediately after the canceled cast and check that an old callback cannot affect the new cast |
| A persistent zone still hurts after leaving | Check the tick's actual target position, the center rule, its filter, and whether a separate status with a longer duration applies |

For a moving aim cue, measure both the first visible tracking cue and the first frame showing the final locked direction. Use the latter for the reaction window when only the locked direction tells the player how to dodge.
