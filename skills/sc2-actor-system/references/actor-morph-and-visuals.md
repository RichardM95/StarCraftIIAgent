# Actor Fields, Missiles, Textures, Construction & Morph Visuals

Detailed reference for actor properties, missile bindings, texture swaps, indexed construction events, and morph transition presentation.

## Common Actor Fields

| Field | Description |
|---|---|
| Aliases | Alternate reference names (`_Unit` is the standard unit-actor alias). |
| Copy Source | Proxy parent; child inherits properties listed in source `Accepted Property Transfers` and child `Inherited Properties`. |
| Filter / Filter Player | Visibility restriction by Ally/Enemy/Neutral/Self or per-player override. |
| Flags — Suppress Creation Errors | Silences missing-asset errors when creation failure is intentional. |
| Fog Visibility | `Dimmed` / `Hidden` / `Snapshot` / `Visible` under fog of war. |
| Events / Macros / Remove | Event triples, reusable event macros, and explicit inherited-event removals. |
| Terms | Short-circuit creation condition (overwrites creation event term if both set). |
| Host Supporter | Supporting actor; death sends `SupporterDestruction` to host. |
| Accepted Property Transfers / Inherit Type / Inherited Properties | Property inheritance (`Once`, `Continuous`, `None`) for scale, opacity, team color, visibility, decal, textures, fog color, position, rotation. |

## Action Actor Missile Defaults

For a `CActorAction` based on `GenericAttack`, a missile actor named `<ActionActorId>Missile` is the default missile binding. The SC2 Editor can prune explicit `<Missile value="..."/>` on save because the preload token already resolves to `##id##Missile`. Treat pruning as normal only when:
- The action actor uses `parent="GenericAttack"` (or another parent resolving to `##id##Missile`),
- The intended missile actor ID is exactly `<ActionActorId>Missile`, and
- `PreloadAssetDB.txt` still resolves the missile slot through `##id##Missile`.

Do **not** generalize to parents that bind a specific named missile (e.g. `MarauderAttackBase` inherits `MarauderAttackMissile` — keep an explicit `<Missile value="..."/>` override when targeting `<CustomActionId>Missile`). Project-specific projectiles can inherit `GenericAttackMissile` and copy required attach points, models, impact maps, physics, flags, and animations.

## Texture Declarations and Inherited Swaps

`TextureDeclares` on a model map prefixes/adaptations to slots; actor messages (`TextureSelectById`, `TextureSelectByMatch`, `TextureSelectBySlot`) perform the swap. Copied models can look corrupted when retained declarations are targeted by inherited campaign upgrade events (`DarkProtoss`, `PurifierProtoss`, etc.).

Prefer removing or overriding the inherited actor events (or preventing their enabling upgrade) when the variant still needs dynamic texture selection. Omit `TextureDeclares` only when the model is intentionally self-contained and no retained event should swap its textures.

## Indexed Unit-Actor Construction Events

`CActorUnit` rows retargeting the inherited `GenericUnitMinimal` event array must preserve inherited index meanings (always inspect the live `GenericUnitMinimal` and named parent `On` array rather than copying an outdated fixed Ravager index table):
- Typical `GenericUnitMinimal` slots: index `4` = `UnitConstruction.<unit>.Start`, index `5` = `UnitConstruction.<unit>.Finish`.
- Do **not** use a bare `UnitConstruction.<unit>` term at either index, and do **not** put `.Start` at index `5` (overwriting finish leaves two persistent models or a fallback warp sphere; `BuildModel` alone cannot fix a shifted event).
- After an Editor round trip, audit project `CActorUnit` rows for these suffixes because the Editor may rematerialize inherited indexed events.

## Morph Transition Presentation Actors

- Check source actor teardown and destination creation against the actual morph event and both unit IDs. Compare world model, hover name, selection panel, wireframe, and portrait independently. Test manual/automatic costs, supply at cap, remaining timed life, ownership, and summon capacity across the transition.
- **Sliding units:** Compare with a working unit sharing the same rig; inspect animation sequences, movement start/stop events, animation groups, and playback rate across `idle → walk → turn → stop`.
- **Root placement:** Follow the command to `PlaceUnit`, effective footprint, and unit actor bound to that preview ID; inspect `Model`, `PlacementModel`, `PlacementActorModel`, and `PlaceholderActorModel` separately, and verify [placement in game](../../../wiki/guides/offline-testing.md#实机证据边界).
- **Visual-only morph transitions:** Prefer `CActorModel parent="ModelAdditionNoAnims"` hosted on `_Selectable`. Create on `AbilMorph.*.Start`, play morph animation on `ActorCreation`, destroy on morph finish, and include `ActorOrphan -> Destroy`.
- **Avoid scope collisions:** Do not import a visual overlay as `CActorUnit parent="GenericUnitBaseMorphTransition"` or `CActorMissile` — creation from a morph event can emit `More than one CActorUnit persisting in the same unit scope` at runtime even though XML saves cleanly.
- **Explicit `.m3` paths:** Verify the referenced `CModel` has an explicit `.m3` asset path in the active dependency chain; reduced rows with only radius/scale metadata can fall back to an invisible or vanilla model.
