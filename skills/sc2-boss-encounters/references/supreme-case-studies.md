# Supreme Boss attack case studies

Source inspection of the official Heart of the Swarm map `Maps/Campaign/swarm/zzerus03.SC2Map` and the Swarm Campaign `AbilData.xml`, `EffectData.xml` and `ActorData.xml`. Use the identifiers to trace the forms and overrides in your active dependencies. The notes describe Catalog and trigger behavior, with declared timing and dimensions. Verify player-visible timing and edges in the map where you use the pattern.

## Yagdra

- **Warning.** Normal and hard fireballs start a point Persistent. `YagdraFireballImpactPointModel` creates and destroys the landing marker on the corresponding Persistent's start and stop. The hard trigger chooses several distinct valid points before issuing the orders.
- **Delivery.** The normal and hard warning Persistents expire at configured delays of 2.5 and 2 game seconds and both invoke `YagdraFireballLaunchMissile`. The missile targets the saved point.
- **Response.** `YagdraFireballDamage` has three splash bands with different damage fractions. The fireball Action binds an impact sound to the hit. Its `Miss` entry suppresses the impact model for that response.
- **Use the pattern.** Design a set of safe openings before committing several delayed shots. When combining visible falloff with a single outer warning, give the player a clear rule for whether the inner bands matter.

## Zurvan

- **Warning.** The lightning-breath trigger chooses an arena region and orders the breath toward it. `ZurvanLightningBreatherIndicatorSplat` appears at ability preparation and is destroyed when preparation ends.
- **Delivery.** The breath Persistent uses a directional Search at the source. It runs an initial Search and two periodic Searches. The effect's start creates the Actor that spawns a beam between the Boss's core and the beam endpoint.
- **Response.** The beam has a stop event and a bounded lifetime. The tentacle slam has its own delayed Persistent, a ground indicator that is replaced when the slam starts, and an impact model driven by `ZurvanTentacleSlamSearchVisible.Start`.
- **Use the pattern.** Separate the sector announcement, the active beam or strike, and the impact feedback. Compare the effective Search shape with the visible cue. The official breath Actor declares an angle of 80 and radius 10, while the Search declares an arc of approximately 80 and radius 12. Those are separate fields to investigate in play.

## Slivan

- **Targeting.** The trigger takes the current position of a chosen player unit when it issues `SlivanPuke`. Trace the point lock and the puddle's first readable frame for the warning budget.
- **Delivery.** The first pulse of `SlivanPukeCP` launches a missile and creates a `PukePuddle` unit around the target point through a separate effect. Later pulses launch more missiles. `SlivanPukeLM` links the ammo unit and resolves `SlivanPukeImpact` at the target point.
- **Response.** The map's reference Catalog gives `SlivanPukeImpact` no explicit damage area. The puddle's Search calls `PukePuddleSet`, which applies damage and slow. The puddle Actor has birth, stand and death visuals. The affected-unit tint follows `PukePuddleSlow` on and off.
- **Use the pattern.** Keep the delivery cue, ongoing ground hazard and unit feedback identifiable. Test leaving the hazard and verify that the slow, tint and periodic damage end according to their respective lifetimes.

## Kraith

- **Warning.** The charge order and `KraithCrashingChargeTargetingUI` use the same destination. The helper chooses from several ground indicator lengths based on the distance. The spine volley uses a separate targeting model attached to its helper unit.
- **Delivery.** During the charge, a Persistent repeatedly checks a forward sector from the moving Boss. The separate spine volley fires missile effects that resolve into `KraithSpineVolleySearch`.
- **Response.** The charge hit resolves damage and knockback, and the knockback Behavior drives a unit animation. The spine volley creates a ground impact on the Search's start and a separate hit effect on the damaged unit.
- **Use the pattern.** A moving unit or an advancing Search can deliver the attack along a warned lane. Test a normal sideways escape. If a projectile volley uses the same arena, let its warning and response tell the player which movement rule applies.
