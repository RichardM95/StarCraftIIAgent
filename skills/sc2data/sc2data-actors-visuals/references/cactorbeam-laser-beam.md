# SC2 Data Editor – Actors & Visuals

## CActorBeam — Laser Beam

```xml
<CActorBeam id="MyLaserBeam">
    <Model value="MyBeamModel"/>
    <!-- Beam connects ::Creator (source) to ::Target -->
</CActorBeam>
```

---

## CActorMissile — Projectile Actor

**Important:** CActorMissile does **NOT** have an `<On>` array for event wiring. It is purely a visual projectile with no event system. Use CActorAction or other actors for event handling around missile launches/impacts.

```xml
<CActorMissile id="MyMissileActor">
    <Model value="MyMissileModel"/>
    <!-- Missile follows its mover/physics, no events -->
</CActorMissile>
```

---

## Advanced Event Patterns

### Timer Pattern — per-actor delays and loops

A timer lives entirely on the actor. Set it on creation and respond to its expiry:

```xml
<!-- Start a 3-second timer (with up to 1 second random variance) on creation -->
<On Terms="ActorCreation" Send="TimerSet MyTimer 3 1"/>

<!-- Respond when that timer fires, identified by the TimerName term -->
<On Terms="TimerExpired; TimerName MyTimer" Send="AnimPlay Attack"/>
```

`TimerSet <Name> <BaseDuration> <RandomRange>` — adds a random 0–RandomRange seconds on top. Use `TimerStop MyTimer` to cancel before expiry.

### Signal Pattern — cross-actor events

Signals send an artificial event from one actor to another via a reference alias:

```xml
<!-- From a buff actor: tell the host unit actor to play a flash -->
<On Terms="ActorCreation" Send="Signal AbilityFlash ::Host"/>

<!-- In the main unit CActorUnit: listen for that signal -->
<On Terms="Signal AbilityFlash" Send="AnimPlay Flash"/>
```

Signals bypass the normal game event system and go directly from sender to receiver.

### Status Set — actor state machine

Use `StatusSet` + `IsStatus` to track internal actor state without needing external data:

```xml
<!-- Track burrow state -->
<On Terms="Abil.BurrowDown.SourceFinish" Send="StatusSet Burrowed 1"/>
<On Terms="Abil.BurrowUp.SourceFinish"   Send="StatusSet Burrowed 0"/>

<!-- Conditionally act only when burrowed -->
<On Terms="WeaponStart.MyWeapon.AttackStart; IsStatus Burrowed 1" Send="AnimPlay BurrowedAttack"/>
```

### Cap — limit event to fire N times per actor lifetime

The `Cap N` term prevents an event from triggering more than N times over the actor's life:

```xml
<!-- Play birth anim only once even if creation somehow fires again -->
<On Terms="ActorCreation; Cap 1" Send="AnimPlay Birth"/>
```

### From Effect Tree Descendant — isolate per-effect-instance actors

When multiple instances of the same effect run simultaneously (e.g. multiple persistent effects), use `FromEffectTreeDescendant` to restrict each actor's response to its **own** effect tree only:

```xml
<On Terms="Effect.TentacleHit; FromEffectTreeDescendant TentacleEffect" Send="AnimPlay Hit"/>
```

Without this term, every active instance of that actor type would respond to every matching event.

### Upgrade Event — Affected Unit Array requirement

The `Upgrade.UpgradeId.Add` actor event **only fires if the unit type is in the upgrade's `Affected Unit Array`** in the Data Editor. If the event never fires in playtesting, add the unit to that array:

```xml
<CUpgrade id="MyUpgrade">
    <AffectedUnitArray value="MyUnit"/>   <!-- required for Upgrade actor event to fire on MyUnit -->
</CUpgrade>
```

### Ability Charge/Cooldown Actor Events

Charge and cooldown actor events only fire if the corresponding flags are set on the ability:

| Ability flag (`Shared Flags`) | Enables actor events |
|---|---|
| `Register Charge Event` | `Abil.MyAbility.ChargeStart`, `.ChargeUse`, `.ChargeExpire` |
| `Register Cooldown Event` | `Abil.MyAbility.CooldownStart`, `.CooldownExpire` |

---

## Best Practices

- Actors **do not affect gameplay** — never use actors to track game state.
- Prefer macros over manual `<On>` events when the unit race/type has matching macros.
- Keep actor ids consistent with unit ids: unit `MyUnit` → actor `MyUnitActor`.
- Use `parent="ModelAnimationStyleOneShot"` for all one-time VFX (explosions, birth effects).
- Always add `<On Terms="ActorOrphan" Send="Destroy"/>` to orphan non-unit actors that should clean up.
- Test animations in the editor with the Actor Viewer (F7 in the editor).
