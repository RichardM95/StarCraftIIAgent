---
name: sc2-actor-system
description: StarCraft II actor system (events, terms, messages, parents) for the selected project. Use when creating or modifying CActorUnit/CActorAction/CActorModel/CActorBeam/CActorSound actors, troubleshooting VFX/audio/visibility issues, or extracting actors from inactive XML. Covers actor event-driven model, parent actor selection, missile defaults, texture swaps, indexed construction events, and editor round-trip pitfalls. 用于 SC2 Actor 表现事件、模型/特效/音效/光束/弹道接线、贴图切换与不可见排错。
---

# SC2 Actor System

For muzzle drift, rotating attachments, or persistent beam endpoints, check [mount geometry and launch sites](../sc2-m3-modeling/references/mounts.md). For a crash after a model change, use [model triage](../sc2-m3-modeling/references/acceptance.md).

## When to Use

Load this skill for `ActorData.xml` (`CActorUnit`, `CActorAction`, `CActorModel`, beams, sounds, ranges, splats, morph visuals), debugging invisible units, missing VFX/audio, broken texture swaps, duplicate `CActorUnit` scope warnings, or extracting actors from inactive dependency XML.

## How Actors Work

Actor logic is **event-driven** (the reverse of forward-declared gameplay data) and runs asynchronously per local client (not network-synchronized; low graphics settings may omit some actors):

| Element | Trigger Parallel | Description |
|---|---|---|
| Event | Trigger event | What happened (e.g. `UnitBirth.Marine`) |
| Terms | Condition | Extra conditions that must be true |
| Message / Send | Action | What to do (e.g. `Create`, `AnimPlay`, `SetTintColor`) |

Targetless messages go to self; actors address each other by **name**, **alias** (e.g. `_Unit`), or **system reference** (e.g. `::Creator`). Triggers can send actor messages via `Send Actor Message`.

**Editor color coding in Events:** Gray = core game data; Blue = Blizzard dependency; Green = current project; Red = indexed override of inherited parent event (cosmetic, not an error).

## Useful Parent Actors

| Actor Type | Parent Name | When to Use |
|---|---|---|
| Unit | `GenericUnitStandard` | Default for unit actors (birth, death, selection, attack animations). |
| Action | `GenericAttack` | Attack/ability actions (`Attack` for beam/instant, OR `Launch` + `Impact` for missile; never all three). |
| Model | `ModelAddition` | Attach a model to another actor (e.g. buff visual). |
| Model | `ModelAnimationStyleContinuous` | Persistent non-attached model where you control destruction (e.g. Psi Storm). |
| Model | `ModelAnimationStyleOneShot` | Auto-cleans up after animation finishes (explosions, one-shot VFX). |
| ModelMaterial | `BehaviorGlaze` | Glaze/tint while a behavior is active (set `Buff` token and `Model`). |
| Beam | `Beam Simple Animation Style Continuous` / `One Shot` | Persistent or one-shot beams (must be referenced by an Action to take effect). |
| Range | `Range Abil` / `Range Behavior` / `Range Weapon` | Targeting or behavior range rings. |
| Splat | `Cursor Splat` | AOE cursor preview (set `Abil` token and `Model`). |
| Sound | `SoundOneShot` / `SoundContinuous` | One-shot or persistent actor audio. |

> **Known Editor bug (Range/Splat parents):** Setting tokens in the Data Module may generate malformed `<On>` events. Fix via right-click Events → `Reset To Parent Value` (or delete generated `<On>` lines in XML view).

## Checking Apparently Empty Action Actor Links

Use `sc2_graph_explain` on the **concrete action actor** to read the effective field, source layer/parent, and target `reference`. In Core ActorData, `GenericAttackBase` supplies `LaunchAssets.Model="##id##Launch"` and `ImpactMap[None].Model="##id##Impact"` (whereas `LaunchModel` links to an **Actor**). Use `sc2_graph_effective_references` (`mode="direct"` or `full`) on the Model ID; legacy explicit-only XML indexes cannot prove a model is orphaned. Always distinguish cleared/removed slots, absent optional defaults, unresolved parents, and broken links before editing.

## Common Presentation Faults (Priority-Trace Table)

| Symptom | Trace First |
|---|---|
| `GenericUnitFallback` / white sphere | Unit Actor creation event, Model active parent chain & explicit `.m3`, Missile Actor, warp ability |
| Multiple `CActorUnit` in same scope | Inherited birth events targeting vanilla unit, extra morph Actors, duplicate construction events |
| Multiple `CActorAction` per effect | Inherited vanilla effect listener AND custom listener both firing |
| Damage without projectile/beam/sound | Weapon → Launch/Impact Effect → Action → Missile/Beam/Model/Sound |
| Disappears or duplicates after save | Standard catalog migration, duplicate definitions, array-index & parent-field normalization |

## Actors vs Triggers

- **Actor events:** General behavior of a *type* of unit or effect (default visuals, sounds, animations).
- **Triggers (`Send Actor Message`):** Per-instance runtime adjustments (e.g. tint one specific unit during a mission event).

## Specialist Reference Guides (load on demand)

- **Fields, missiles, textures, construction indices & morph visuals:** [references/actor-morph-and-visuals.md](references/actor-morph-and-visuals.md) — `Common Actor Fields`, `##id##Missile` defaults, `TextureDeclares` vs swaps, `GenericUnitMinimal` construction event indices, and visual-only morph transitions (`ModelAdditionNoAnims`).
- **Inactive-XML extraction, inheritance & Editor round-trip:** [references/actor-extraction-and-roundtrip.md](references/actor-extraction-and-roundtrip.md) — unit extraction checklist, stripping Co-op terms & unsupported `CustomUnitStatusFrame` hooks, save round-trip canonicalization, and source caveats.

## Wiki & Tool Reference

- `wiki/reference/actors.md` · `wiki/implementation/xml-patterns/editor-roundtrip-and-actors.md` · `wiki/reference/unit-extraction-from-inactive-xml.md` · `wiki/implementation/xml-patterns.md`
- `tools/audit-actor-and-card-integrity.py` · [sc2-catalog-xml](../sc2-catalog-xml/SKILL.md)
