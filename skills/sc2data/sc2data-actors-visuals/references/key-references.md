# SC2 Data Editor – Actors & Visuals

## Key References

| Resource | URL |
|---|---|
| Actors guide | https://s2editor-guides.readthedocs.io/New_Tutorials/04_Data_Editor/060_Actors/ |
| Actor Messages Rundown | https://s2editor-guides.readthedocs.io/New_Tutorials/04_Data_Editor/061_Actor_Messages_Rundown/ |
| SC2Mapster wiki | https://sc2mapster.wiki.gg/ |
| Actors (wiki) | https://sc2mapster.wiki.gg/wiki/Data/Actors |
| Actor Events (wiki) | https://sc2mapster.wiki.gg/wiki/Data/Actors/Events |
| Actor Terms (wiki) | https://sc2mapster.wiki.gg/wiki/Data/Actors/Terms |
| Blizzard Tutorials – Actors.md | https://github.com/SC2Mapster/blizzard-tutorials/blob/master/docs/New_Tutorials/04_Data_Editor/060_Actors.md |
| ShadowDragon Base.SC2Data (real GameData XML reference) | https://github.com/ShadowDragonSC2/Base.SC2Data/tree/main/GameData |
| **External schema reference** | https://github.com/ShadowDragonSC2/Base.SC2Data/raw/refs/heads/main/.vscode/schemas/catalogsData.xsd — Always consult this for exact fields, attributes, and structure of each actor type. Do not assume fields exist; verify against the schema. |

## Actor File

File: `Base.SC2Data/GameData/ActorData.xml`

All actor entries are children of `<Catalog>`:

```xml
<?xml version="1.0" encoding="utf-8"?>
<Catalog>
    <CActorUnit id="MyUnitActor" parent="GenericUnitStandard" unitName="MyUnit">
        ...
    </CActorUnit>
</Catalog>
```

---

## Actor Types

| XML Type | Purpose |
|---|---|
| `CActorUnit` | Main visual wrapper for a unit — links model, sounds, animations |
| `CActorModel` | A standalone or attached 3D model |
| `CActorAction` | Powers a weapon's attack animation sequence |
| `CActorSite` | Attachment point / positional anchor |
| `CActorBeam` | Laser/beam line between two points |
| `CActorRange` | Range indicator circle drawn under a unit |
| `CActorSound` | Plays a sound as an actor event |
| `CActorModelMaterial` | Modifies material/shader parameters on a model |
| `CActorTerrain` | Applies terrain effects (squibs, burn marks) |
| `CActorMissile` | Visual projectile (no event system) |
| `CActorDoodad` | Environmental object (tree, rock) |
| `CActorQuad` | 2D sprite/quad overlay |
| `CActorQuery` | Actor that queries game state |
| `CActorRegion` | Region-based actor |
| `CActorSiteOp` | Site operation actor |
| `CActorSplat` | Ground decal/splat |
| `CActorTurret` | Turret actor |
| `CActorVideo` | Video playback actor |

> **Note:** This is not an exhaustive list. Check the bundled schema and active component samples for the complete set of actor types and their exact fields/attributes. The schema is the definitive source of truth for what fields each actor type supports.

---

## Event System — `<On Terms="..." Send="..."/>`

Actors are **event-driven and reversed**: the actor itself declares when it activates, not the thing that triggers it.

```xml
<On Terms="EventName.DataId.SubEvent; AnotherTerm; !NegatedTerm" Send="MessageName [Arg1] [Arg2]"/>
```

### Terms syntax

| Syntax | Meaning |
|---|---|
| `ActorCreation` | Actor has been created |
| `ActorOrphan` | Actor's host unit died |
| `UnitBirth.UnitId` | Unit of this type was born |
| `UnitDeath.UnitId` | Unit of this type died |
| `UnitDeathCustomize` | Unit death triggered (more flexible) |
| `WeaponStart.WeaponId.AttackStart` | Weapon attack began |
| `WeaponStop.WeaponId.AttackStop` | Weapon attack ended |
| `Abil.AbilId.SourcePrepStart` | Ability cast started |
| `Abil.AbilId.SourceFinish` | Ability finished casting |
| `Abil.AbilId.SourceStop` | Ability interrupted |
| `AbilMorph.*.Finish` | Any morph ability completed |
| `Upgrade.UpgradeId.Add` | Player researched this upgrade |
| `Upgrade.UpgradeId.Remove` | Upgrade removed/lost |
| `ValidateUnit UpgradeId` | Test if upgrade is researched |
| `IsStatus DeathSuicide 0` | Negate: unit did NOT suicide |
| `MorphTo UnitId` | Unit morphed into this type |
| `MorphFrom UnitId` | Unit morphed away from this type |

Semicolons `;` are **AND** — all terms must be true.\
`!` prefix negates a term.\
`*` is a wildcard for a single segment.

---
