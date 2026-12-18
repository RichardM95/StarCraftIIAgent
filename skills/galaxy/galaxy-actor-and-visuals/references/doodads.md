# Galaxy Scripting – Actors & Visual Effects

## Doodads

```galaxy
// Show/hide doodads by region — (bool showHide, region, string doodadType)
// doodadType is the doodad type string; empty string = all doodads
libNtve_gf_ShowHideDoodadsInRegion(true,  lv_region, "");  // show all doodads
libNtve_gf_ShowHideDoodadsInRegion(false, lv_region, "SomeDoodadType");  // hide specific type
// NOTE: NO playergroup parameter — this affects doodads globally on the map

// Remove doodads by type in region
libNtve_gf_RemoveDoodadsinRegion(lv_region, "");  // (region, doodadType)

// Remove death models from a region (cleanup)
libNtve_gf_RemoveDeathModelsinRegion(lv_region);
libNtve_gf_RemoveDeathModelsinRegionImmediately(lv_region);

// Send actor message to all actors in a game region
libNtve_gf_SendActorMessageToGameRegion(lv_region, "Destroy");
// With class/term filters:
libNtve_gf_SendActorMessageToGameRegionWithFilters(
    lv_region,
    c_actorIntersectAgainstCenter,  // intersect type
    "Destroy",                      // message
    "",                             // class filters
    ""                              // terms
);
```

---

## Portrait

```galaxy
// Get the game portrait (bottom-left)
portrait lv_p = PortraitGetGame();

// Set portrait to a unit
PortraitSetUnit(lv_p, lv_unit, 0.0, "", false);

// Portrait actors are accessed via ActorScopeFromPortrait / ActorFromPortrait:
actorscope lv_pScope = ActorScopeFromPortrait(lv_portraitIndex);
actor      lv_pActor = ActorFromPortrait(lv_portraitIndex);
```

## Actor Refs & Scope Access

```galaxy
// Get a named actor within a scope or actor
actor lv_child = ActorRefGet(lv_a, "::Main");
actor lv_child2 = ActorScopeRefGet(lv_scope, "::Main");

// Set a named ref
ActorRefSet(lv_a, "::Target", lv_targetActor);
ActorScopeRefSet(lv_scope, "::Target", lv_targetActor);

// Get scope from a unit
actorscope lv_unitScope = ActorScopeFromUnit(lv_unit);

// Get actor from a scope by name
actor lv_named = ActorFromScope(lv_scope, "SomeActorInScope");

// Get actor from parent actor by name
actor lv_sub = ActorFromActor(lv_a, "SubActorName");
```

## Task routing refinement

Actor animation and messages during a cinematic stay here; load `galaxy-sound-camera-environment` for camera moves, fades, cinematic mode and audio. One cinematic may use both skills.
