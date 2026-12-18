# Galaxy Scripting – Actors & Visual Effects

## Key References

| Resource | URL |
|---|---|
| Native function reference | https://mapster.talv.space/galaxy/reference |
| Galaxy syntax definition | https://github.com/Talv/vscode-sc2-galaxy/blob/master/syntaxes/galaxy.json |
| **SC2-IngameDevTools (community example)** | https://github.com/abrahamYG/SC2-IngameDevTools/tree/main/DevToolsIngame.SC2Mod/Script |
| SSF codebase (secondary style) | https://github.com/Cristall/SC2-SwarmSpecialForces/tree/main/SwarmSpecialForces.SC2Map/scripts |
| NativeLib actor helpers | `TriggerLibs/NativeLib.galaxy` — all `libNtve_gf_Attach*`, `libNtve_gf_Create*`, `libNtve_gf_PlayAnimation*`, `libNtve_gf_Set*`, `libNtve_gf_SendActorMessage*` functions |
| SC2 editor guides | https://s2editor-guides.readthedocs.io |
| SC2Mapster wiki | https://sc2mapster.wiki.gg/ |
| Actor Events (wiki) | https://sc2mapster.wiki.gg/wiki/Data/Actors/Events |
| Actor Terms (wiki) | https://sc2mapster.wiki.gg/wiki/Data/Actors/Terms |

---

## What is an Actor?

An **Actor** is the visual/audio representation of something in-game — a model, an attachment, a beam effect, etc. Actors are separate from the simulation (units, regions) and communicate via **messages**.

Most visual scripting goes through `ActorSend` (send a message to an actor) or by spawning actors directly with `ActorCreate`.

---

## Actor Types and Handles

```galaxy
actor lv_a;            // model/effect actor
actorscope lv_scope;   // actor scope (groups related actors)
```

---

## Creating Actors

```galaxy
// Spawn a named actor within a scope (name defined in data)
// ActorCreate(actorscope, actorName, content1, content2, content3)
lv_a = ActorCreate(lv_scope, "MyEffectActor", "", "", "");

// Simple: create model actor at a point (returns actor)
lv_a = libNtve_gf_CreateModelAtPoint(
    "Assets\\Units\\Zerg\\Hydralisk\\Hydralisk.m3",
    lv_point
);

// Attach model to unit — 3 params: (unit, modelPath, attachPoint)
lv_a = libNtve_gf_AttachModelToUnit(
    lv_unit,
    "Assets\\Units\\Zerg\\Hydralisk\\Hydralisk.m3",
    "Chest"     // attach point
);

// Attach model and inherit unit visibility (same params, separate function)
lv_a = libNtve_gf_AttachModelToUnitInheritVisibility(
    lv_unit,
    "Assets\\Effects\\SomeGlow.m3",
    "Origin"
);

// Attach an existing named actor (from data) to a unit at an attach point
// (unit, actorName, attachPoint) — returns actor
lv_a = libNtve_gf_AttachActorToUnit(lv_unit, "TalkIcon",         "Ref_Origin");
lv_a = libNtve_gf_AttachActorToUnit(lv_unit, "BriefingUnitSelectRed", "Ref_Center");

// Attach named actor from data to another actor
lv_a = libNtve_gf_AttachActorToActor(lv_hostingActor, "SomeEffectActor", "Ref_Center");
// (hostingActor, attachingActorName, attachPoint)

// Get the last actor created by any actor operation
actor lv_last = libNtve_gf_ActorLastCreated();
// Thread-safe variant (uses LastCreatedSend)
actor lv_lastSend = libNtve_gf_ActorLastCreatedSend();

// Get the last created actor scope
actorscope lv_scope2 = libNtve_gf_ActorScopeLastCreated();
ActorScopeKill(lv_scope2);   // destroy all actors in the scope

// Attach model to another actor (actor as host)
lv_a = libNtve_gf_AttachModelToActor2(
    lv_hostActor,
    "Assets\\Effects\\SomeEffect.m3",
    "Origin"
);
// (hostActor, modelPath, attachPoint)

// Create named actor (from data) at a point
lv_a = libNtve_gf_CreateActorAtPoint("SomeActorName", lv_point);
// Create a model (raw path) at a point
lv_a = libNtve_gf_CreateModelAtPoint("Assets\\Effects\\Explosion.m3", lv_point);

// Scope — ActorScopeCreate takes ONE optional actor name, not two params
lv_scope = ActorScopeCreate("");           // empty scope
lv_scope = libNtve_gf_ActorScopeLastCreated();
actorscope lv_scopeSend = libNtve_gf_ActorScopeLastCreatedSend();

// Get the main visible actor of a unit (use this instead of ActorFrom(unit))
actor lv_unitActor = libNtve_gf_MainActorofUnit(lv_unit);
```

---
