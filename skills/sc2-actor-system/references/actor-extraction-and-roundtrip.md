# Extracting Actors, Inheritance & Editor Round-Trip

Checklists for extracting actors from inactive XML dependencies, managing named-parent inheritance, and avoiding Editor save regressions.

## Extracting Actors From Inactive XML

1. **Full vs patch:** Distinguish a full unit definition from a patch overlay; reuse active dependency base data and copy only the minimal complete chain required by design.
2. **Trace gameplay then presentation:** Trace `Unit → Abilities / Weapons → Effects (to terminator) → Behaviors / Validators / Requirements → Production & Command Card / Mover / Turret / Footprint`, then primary `CActorUnit` (live/build/placement/portrait models, wireframes, icons, death models, voices, footprint/morph/hosted actors) and `CActorAction` (`effectAttack`/`effectLaunch`/`effectImpact` + referenced launch/impact models and sounds).
3. **Inventory before copying:** List source IDs, target IDs, reused active definitions, copied definitions, and excluded systems.
4. **Strip Co-op-only hooks:** Remove or rewrite `ValidatePlayer Is...CoopCommander`, `CommanderPrestige*`, mutator IDs, top-bar signals, and commander-only morph/revive hooks unless explicitly required.
5. **Audit string event terms after renames:** Plain XML link replacement misses event strings — manually verify `UnitBirth.X`, `Effect.X.Start`, `Abil.X.Start`, `MorphTo X`, `MorphFrom X`, and `ValidateUnit X`.
6. **Verify asset existence:** Inactive exports (`XMLFromDependenciesWeDontUse/`) are reference material only; confirm paths exist and trace models/sounds to actual assets rather than stopping at scale/radius-only stub rows.

## Inheritance & Beam Caveats

- When inheriting from a named unit Actor, changing only `unitName` does not redirect all ancestor events (`##unitName##` resolves to the nearest ancestor defining `unitName`). Override unit-specific events by their actual parent-chain index instead of blindly appending a new birth listener.
- A custom Beam actor must be actively referenced by a `CActorAction` to render — an unbound Beam edits nothing.

## Editor Round-Trip Pitfalls

- **Canonical rows:** Editor saves may migrate mixed catalog entries into typed files. Scan `GameData/` for duplicate `(catalog type, id)` pairs across `GameData.xml` and typed side catalogs; keep one canonical row per ID and preserve effective fields and localization anchors.
- **Incomplete graph signals:** Treat Editor warnings, blank editor names, blank command-card icons/text, and preload churn as real extraction-graph defects, not cosmetic output.
- **Child command cards:** Recheck indexed `LayoutButtons` overrides on child units; Editor saves can expand inherited fields into local elements and reintroduce unwanted inherited requirements.
- **Unsupported custom status frames:** If the active dependency/UI context lacks the referenced file desc, trace and handle:
  - `CustomUnitStatusFrame` (`Coop_UnitStatus_.../...`, `HotS_UnitStatus/...`, `LotV_UnitStatus/...`)
  - `StatusBarOn index="Custom" value="1"`
  - `UnitFlags index="SuppressDefaultStatusBar" value="1"`
  Prefer a direct safe parent (`GenericUnitStandard` + copied visual fields) over an inherited broken custom UI chain, without blindly clearing valid UI. Verify training, warp, morph, death/revive, attack, and audio afterward.

## Source Caveats

- **Actor index conflict:** `wiki/implementation/xml-patterns/catalog-rules.md`'s Ravager table disagrees with `editor-roundtrip-and-actors.md`'s Start/Finish rules. Always inspect the live parent Actor's `On` array instead of copying a fixed index table.
- **Sound export conflict:** `catalog-rules.md` claims no active sound dumps exist, but `DataEditorXML/` contains layered `Sounds.txt`. Verify actual files and active dependency enablement as ground truth.
