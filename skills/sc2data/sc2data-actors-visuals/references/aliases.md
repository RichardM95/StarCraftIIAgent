# SC2 Data Editor – Actors & Visuals

## Aliases

Aliases let other actors address this actor by a shorthand type name:

```xml
<Aliases value="_UnitMedium"/>
```

Common system aliases used in `Terms`:
- `::Creator` — the actor that created this actor
- `::Host` — the unit this actor is attached to
- `::Target` — the target of an action
- `::Main` — the main actor of the host unit
- `_Unit` — any unit actor (generic)
- `_Structure` — any structure actor
- `_UnitSmall` / `_UnitMedium` / `_UnitLarge` — by size class

---

## Macros

Macros expand into a set of `<On>` entries at runtime. Defined in a `CActorMacro` entry, referenced by name:

```xml
<Macros value="ZergBurrowStandardAnimMacro"/>
```

Blizzard provides many reusable macros for common patterns (burrow/unburrow, death, cloak, etc.). Check existing units of the same race/type for applicable macros before writing manual `<On>` events.

---

## CActorModel — Standalone or Attached Model

```xml
<!-- Birth VFX: one-shot model, auto-destroys after animation plays -->
<CActorModel id="MyBirthEffectActor" parent="ModelAnimationStyleOneShot">
    <Model value="MyBirthModel"/>
    <On Terms="ActorCreation" Send="AnimPlay Birth"/>
    <On Terms="AnimDone" Send="Destroy"/>
</CActorModel>

<!-- Persistent looping area model -->
<CActorModel id="MyAuraModel" parent="ModelAnimationStyleContinuous">
    <Model value="MyAuraModel"/>
</CActorModel>
```

---

## CActorSound

```xml
<CActorSound id="MyReadySound" parent="SoundOneShot">
    <Sound value="MyUnit_Ready"/>
    <On Terms="ActorCreation" Send="AnimPlay"/>
    <On Terms="ActorOrphan" Send="Destroy"/>
</CActorSound>
```

---
