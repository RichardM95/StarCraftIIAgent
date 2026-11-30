# Frost attacks without projectiles

The frost encounter in the Boss Mechanics Laboratory demonstrates staggered ground damage and a direct cone search. Both begin with a locked footprint. The cast owns its warnings and release schedule. A frost slow applied to a victim has its own lifetime.

| Part | Fracture | Cold Wave |
|---|---|---|
| Lock | Sample the player position once and save three ground centers | Save the caster origin and the facing toward the player |
| Cue | Reveal each 1.35-unit circle in the order it will erupt | Use one ground-projected `CActorArc` with a 90-degree angle and radius 7. The warning Behavior owns its lifetime |
| Resolve | Resolve each saved circle 1.5 game seconds after its own warning. Separate impacts by 0.5 game seconds | At 1.5 game seconds enumerate candidates, then check each unit center against the saved sector |
| Harm | Deal 14 damage per circle. Run the ground visual from the eruption event | Deal 18 damage once. Apply a 2.5-second Behavior with a 0.70 movement multiplier |
| Stop | Clear remaining warnings and prevent later eruptions. Preserve damage that has resolved | Clear the sector and pending search. Allow an applied slow to expire, and remove it during arena reset |

For a 90-degree cone, let forward be the vector from the saved origin to a marker on the saved axis. Let offset point from the origin to a candidate's current position. Accept the candidate when the length of offset is within the radius and its dot product with forward is at least the absolute cross product. This also excludes units behind the caster. Use the same origin and facing for the displayed boundary.

Keep the slow as one Behavior stack. Refresh its duration on reapplication and test the actual movement speed before, during and after it. Release can leave a visible effect on empty ground. The hit and movement penalty depend on actual eligibility. For the source designs, see [Nightling's staggered frost](rwdr-sotp-case-studies.md#nightling-separates-the-fireball-from-staggered-frost) and [Zurvan's locked sector](supreme-case-studies.md#zurvan).

Zurvan's ground-projected arc provides a continuous silhouette that can be tinted for frost. Use a separate release Actor and cold mist to show the hit. Review the tint in game for the chosen source Model because textures can tint or suppress individual channels.

For Fracture, share the cracked-ground model between warning and eruption. At eruption, keep the cold ground spread visible and scale the ice horizontally to reach that footprint. The raised ice and its height can vary independently of the damage radius.

When verifying a staggered cast, time the warning for the specific segment that deals the first damage. Probe both the angular edge and the far edge of a cone. Exercise a normal movement order in the faster phase, a partial interrupt and a reset followed by immediate recast. Record Bank time separately from the actual rendered cue and health transition. [Playtest and acceptance](playtest-acceptance.md)
