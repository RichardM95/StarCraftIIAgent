# Production and Command-Card XML Patterns

## Dependency production-command migrations

When an active dependency changes a production ability, command index or unit ID, query the old and new effective chains before editing overrides. Audit producer AbilArray/CardLayouts, train/build InfoArray, requirements, ArmyUnit/ArmyCategory AbilCommandArray, Upgrade references, Actor events and localization together. A correct command card alone does not prove campaign unlock/disable logic uses the new command. Compare inherited Actor event arrays before adding replacements: a dependency may already supply the new event. Missing a new unlock row is a design question, not automatic permission to add it. Evidence: [archive S4](../../../docs/agents/retrospective.md).

## Unit/Structure Cost Modification

`Operation="Multiply"` does **NOT** work for `CostResource` fields. Use `Add`/`Subtract`/`Set`:

```xml
<EffectArray Operation="Subtract" Reference="Unit,Roach,CostResource[Minerals]" Value="38"/>
```

### Batch-trained units (For example Zergling ×2)

Trace the effective unit count, unit cost, ability adjustments and `IgnoreUnitCost` before changing the price of a batch. Measure the total paid per order. A missing `InfoArray.Resource` alone gives no reason to zero a shared unit cost. For an intentional price change, check other producers, discounts, cancellation and refunds.

## Command-Card Cost Display for Train/Build Buttons

### Missing native cost on a working command

When a command spends resources but its hover lacks the mineral or gas icons, **compare the two effective `Requirements` fields first**. A duplicated command-card requirement can suppress the native cost row while the ability still charges correctly.

1. Reproduce on the exact producer, form, page and slot. Record the hover and the resource delta for one successful order, with income and other spending isolated. If the deduction itself is wrong, trace the price sources below.
2. Follow the effective `LayoutButtons.Face` and `AbilCmd` to the producer's `AbilArray`, exact `InfoArray[TrainX]` or `InfoArray[BuildX]`, `Button.DefaultButtonFace` and immediate product. Resolve inherited fields and map overrides. Compare a working command with the same production stages.
3. Compare `LayoutButtons.Requirements` with `InfoArray.Button.Requirements`, including the effective Show and Use conditions. If the card only repeats the ability gate, keep the ability gate and test an explicit `Requirements=""` on that card entry. Omitting the attribute can restore an inherited condition. Preserve the existing index, command, face and position.
4. Keep independent visibility, faction and stacked-slot conditions. When the gates differ, verify what each one controls before changing either. Test locked and unlocked states and check the other buttons sharing the slot. Avoid bulk clearing by button name.
5. If the row is still absent, check effective `CButton.TooltipFlags` for `ShowResources`, `ShowSupply`, `ShowTime` and `ShowCooldown`, plus mismatched faces or overlapping entries. Compare one difference at a time. A missing local flag may already be enabled by inheritance. `Universal` alone does not establish a fix.

Example of an existing slot with a redundant card condition cleared. The original ability and price remain intact.

```xml
<!-- UnitData.xml: existing producer card -->
<LayoutButtons index="4" Face="TrainExample" Type="AbilCmd" AbilCmd="ExampleTrain,Train3" Row="0" Column="0" Requirements=""/>
<!-- AbilData.xml: corresponding entry inside ExampleTrain -->
<InfoArray index="Train3">
    <Button DefaultButtonFace="TrainExample" Requirements="ExampleUnlocked"/>
    <Unit value="ExampleUnit"/>
</InfoArray>
```

### Price sources and multi-stage production

- Inspect the immediate product's `CostResource`, the command's `InfoArray.Resource`, `IgnoreUnitCost`, batch count and active upgrades. Ability resources can add to unit costs. An ability can also charge for a zero-cost cocoon. Keep the working price source and its consumers, including automatic production and refunds.
- Preserve the native resource row. Do not copy the price between catalogs, change `IgnoreUnitCost`, or insert resource icons and numbers into `Tooltip` or `TooltipAppender` to repair a missing row.
- For a train-then-hatch chain, distinguish the paid command, hatch time and charge cooldown. Where supported, use `TooltipTimeOverrideAbilCmd` pointing to the hatch command for the native time. Verify it independently of the cost. Reuse accurate unit descriptions and put shared bonuses in a separate localized `TooltipAppender`. Check old lifetime and ability text against the current production source.

### Verification and evidence

Compare before and after with the same dependencies and unlock state. Capture the native icons and values in game and independently measure the debit. Cover a mineral-only and a mixed price where available. For a timing change, measure order to product and check cooldown separately. Exercise relevant price or speed upgrades when claiming coverage. Static checks, a screenshot and a successful order answer different questions. Report which commands were observed and which were only inspected.

For two-stage training with zero-cost cocoons, check whether a redundant card condition hides the native price row. Keep ability fees unchanged while testing that condition. See [common command-card regressions](catalog-rules.md#common-command-card-regressions).

### Batch and morph measurements

Use one identifiable producer or source unit per sample. Record the active tech, current form, effective product count, unit and order costs, adjustments and game-time sampling interval. Keep unrelated income and spawns out of the sample.

- Read the native hover separately from the resource and used-supply deltas. Capture the baseline before creating the source, then sample before the order, during the egg or morph, and after the verified product appears. Preserve fractional precision. Compare the batch total with the per-unit value and distinguish an existing source's supply from the extra supply charged on morph.
- Compare displayed seconds with effective duration and elapsed **game** time from order to product. Separate cooldown and queue delay. A rounded display or a late sample alone cannot justify a balance change.
- For cancellation or discounts, measure the initial debit, subsequent refund and final balance separately. Confirm the order started. A rejected order with zero debit provides no evidence about price. If another unit could have supplied the counted product, repeat with the source isolated.

### Other production checks

- Keep mutually exclusive faction gates on stacked Gateway, Warp Gate, Robotics Facility and Stargate variants. Verify each active page on the normal and warp producers.
- On inherited producer and worker build cards (`PBl1`, `TBl1`, `ZBl1`), edit the intended indexed slot. For utility morph commands such as Gateway to Warp Gate, keep explicit `Type="AbilCmd"`, `Row` and `Column`. Verify the effective card after an Editor save when applicable.
- For campaign-locked commands, check the existing `TechTreeUnitAllow` path and campaign permissions.

### Inherited InfoArray fields and Editor canonicalization

Indexed ability entries inherit unchanged subfields from the same index on their parent ability. A child can replace `InfoArray[Build2].Unit` and its button while retaining the parent's `Time`. When a local field equals the inherited value, the SC2 Editor may remove the redundant serialization on save without changing the effective catalog value.

For example, a child ability may replace `Build2.Unit=Pylon` with a custom structure while `ProtossBuild,Build2` supplies `Time="25"`. The child needs no local time field, and the Editor may remove a repeated child `Time="25"`; this is canonicalization, not a zero-time regression. Before restoring a pruned indexed field, inspect the exact parent index and compare the effective value.

### Split Warp-Train Charges

When a producer needs multiple `CAbilWarpTrain` abilities because one ability cannot reference every produced unit, all split abilities on that producer must use the same unit-local charge link. Do not give each split ability its own self-link, or one structure can warp a unit from ability A and immediately warp another from ability B.

Current live split groups:

| Producer | Split abilities | Shared charge link |
|---|---|---|
| `WarpGate` | `MyWarpGateTrainA`, `MyWarpGateTrainB`, `MyWarpGateTrainC` | `MyWarpGateCharge` |
| `RoboticsFacilityWarp` | `MyRoboticsWarpTrainA`, `MyRoboticsWarpTrainB` | `MyRoboticsWarpCharge` |
| `StargateWarp` | `MyStargateWarpTrainA`, `MyStargateWarpTrainB` | `MyStargateWarpCharge` |

Use `<Location value="Unit"/>` on those charge blocks so cooldown sharing is per structure instance, not global across all structures.

`CAbilWarpTrain` does **not** support batch output the same way `CAbilTrain` does. The SC2 Editor canonicalizes warp train rows back to one `InfoArray.Unit` value and removes repeated child `<Unit value="..."/>` entries. Keep the XML single-unit and implement any required pair/triple output through a project script when the warped unit reaches `c_unitProgressStageComplete`. Do not key this path from the generic unit-created event or `EventUnitCreatedAbil()`; the ability link is not reliable for field-warp construction.

### Warpgate-Produced Non-Protoss Units

When a custom `CAbilWarpTrain` produces a Terran, Zerg, or custom unit through a Protoss Warp Gate / Warp Robotics / Warp Stargate bridge, the produced `CUnit` must have:

```xml
<AbilArray Link="Warpable"/>
```

Normal Gateway/Robotics/Stargate training can work without this, so always test the matching warp producer too. Missing `Warpable` can create the correct custom unit actor plus an extra `GenericUnitFallback` sphere actor, with console warnings like "Unable to create unit actor" and "More than one CActorUnit persisting in the same unit scope."

The unit actor also needs a warp/build visual. In the Data Editor this is shown under the unit actor's visual/build properties; in XML it is `CActorUnit.BuildModel`. For generic non-Protoss bridge units, use:

```xml
<BuildModel value="ProtossGenericWarpInOut"/>
```

Map the produced unit to its actual actor ID before patching this field. Some dependency actors do not match their unit ID; for example, `Spectre` uses `SpecterUnit` and `DuskWing` uses `DuskWingBanshee`.

If the produced unit uses a custom `CActorUnit` that inherits from a named unit actor, also use indexed birth/revive/construction overrides instead of appending new `UnitBirth.CustomUnit` rows. See "Actor Variant from a Named Unit Actor" below.

When creating a local unit actor shim, verify the parent actor's catalog class first. Some Blizzard unit-looking actors, including `HotSHunter` and `Reaper`, are exported as `CActorMissile`; a local `CActorUnit` cannot inherit from them. Use a compatible generic unit parent such as `GenericUnitBase` or `GenericBurrowerStandard`, then copy the needed `Model`, `PlacementModel`, `PortraitModel`, death model, and local unit events explicitly.

### Protoss Warp-Train Visuals

When a custom Protoss unit is produced through `CAbilWarpTrain`, prefer the parent unit's specific one-shot warp-in model on the custom `CActorUnit.BuildModel` instead of the generic bridge model. For example:

| Custom actor | BuildModel |
|---|---|
| `MyZealotVariant` | `ZealotAiurWarpIn` |
| `MySentryVariant` | `SentryAiurWarpIn` |
| `MyImmortalVariant` | `ImmortalAiurWarpIn` |
| `MyDarkTemplarVariant` | `DarkTemplarAiurWarpIn` |

Use active dependency data as the source of truth before choosing a model. Some trainable custom units are based on dependency units that are not normally trained from a warp producer, so they need the closest active Protoss one-shot model.

### Terran Drop Pod Visuals for Field Warp Production

When Terran faction ground units are produced through `CAbilWarpTrain` (Warp Gate / Warp Robotics Facility), use the campaign **Orbital Strike / Barracks drop-train** presentation instead of only the protoss warp sphere.

Reference chain in `DataEditorXML/Liberty Campaign Effects.txt` and `Liberty Campaign Actors.txt`:

| Piece | ID | Role |
|---|---|---|
| Effect set | `DropTrainSet` | `MakePrecursor` hides the unit, then starts `DropTrain` |
| Persistent | `DropTrain` | 2.3s on the produced unit; `FinalEffect` = `RemovePrecursor` |
| Actor | `BarracksDropPod` | Listens for `Effect.DropTrain.Start`; plays falling pod animation |
| Model | `BarracksDropPod` | `DropPodFalling.m3` (same asset family as campaign `TerranDropPod`) |
| Sounds | `BarracksDropPodFall`, `BarracksDropPodUnload` | Fall/unload audio tied to `DropTrain` start/stop |
| Behavior | `Precursor` | `NoDraw` while the pod sequence runs |

**Do not assume `Effect` works on `CAbilWarpTrain`.** The Orbital Strike upgrade patches `CAbilTrain` (`BarracksTrain`) `InfoArray` entries with `Effect="DropTrainSet"`. `CAbilWarpTrain` does not accept that field; the Editor will warn and the attribute is ignored.

**Do not gate drop pods on `ProtossGenericWarpInOut` behavior.** Field warp uses unit construction plus `CActorUnit.BuildModel=ProtossGenericWarpInOut`, which creates the protoss warp actor on `UnitConstruction.{unit}.Start`. That is separate from the `ProtossGenericWarpInOut` behavior buff. A validator that checks the behavior count will fail during warp-train construction.

**Do gate field warp only with `UnderConstruction`.** Gateway `CAbilTrain` production at the structure should keep normal protoss warp-in and must not spawn drop pods. Use `CValidatorUnitFilters` with `Filters value="UnderConstruction;-"`.

Example project wiring:

```xml
<!-- Ground unit: passive trigger behavior -->
<CBehaviorBuff id="MyTerranWarpDropPod">
    <InfoFlags index="Hidden" value="1"/>
    <Requirements value="HaveMyTerranFaction"/>
    <InitialEffect value="MyTerranWarpDropPodSet"/>
</CBehaviorBuff>

<!-- Short delay so construction state exists before the execute step -->
<CEffectSet id="MyTerranWarpDropPodSet">
    <EffectArray value="MyTerranWarpDropPodApplyDelay"/>
</CEffectSet>
<CEffectApplyBehavior id="MyTerranWarpDropPodApplyDelay">
    <Behavior value="MyTerranWarpDropPodDelay"/>
</CEffectApplyBehavior>
<CBehaviorBuff id="MyTerranWarpDropPodDelay">
    <Duration value="0.125"/>
    <ExpireEffect value="MyTerranWarpDropPodExecute"/>
</CBehaviorBuff>
<CEffectSet id="MyTerranWarpDropPodExecute">
    <EffectArray value="DropTrainSet"/>
    <ValidatorArray value="MyTerranWarpFieldWarpIn"/>
</CEffectSet>

<CValidatorUnitFilters id="MyTerranWarpFieldWarpIn">
    <Filters value="UnderConstruction;-"/>
</CValidatorUnitFilters>
```

Attach `MyTerranWarpDropPod` through `BehaviorArray Link` on Terran ground units only and exclude air units. Replace the `My` prefix and requirement with the project's configured equivalents.

**Preload the full drop-pod chain.** Referencing only `Effect=DropTrainSet` in `PreloadAssetDB.txt` is not enough. If `MakePrecursor` runs but `BarracksDropPod` is not preloaded, the unit stays invisible until `RemovePrecursor` and no pod appears. Also preload:

- Actors: `BarracksDropPod`, `BarracksDropPodFall`, `BarracksDropPodUnload`
- Model: `BarracksDropPod`
- Effects: `DropTrain`, `MakePrecursor`, `RemovePrecursor`
- Behavior: `Precursor`

**Failed approaches to avoid:**

- Patching `ProtossGenericWarpInOut` with `InitialEffect` — engine-applied warp construction does not reliably fire that behavior's initial effect.
- `UnitConstruction.*.Start` wildcard actor events on all Terran unit actors — caused overlapping Terran health bars/outlines on protoss structure warp-ins and did not reliably show pods on mercenary warp-ins.
- `DropTrainSet` without actor/model preload — hides the unit via `MakePrecursor` but shows no pod.

Some campaign hire units already have an alternate drop presentation through `MercGroundDrop` and unit-specific `*DropModel` actors (`MercDropModelBase` → `DropPodFalling`). A project can instead use the Barracks / Orbital Strike chain above to give its Terran ground units shared pod visuals without per-unit actor wiring.

### Zerg Unburrow Visuals for Field Warp Production

When Zerg ground units are produced through `CAbilWarpTrain`, use a presentation-only unburrow actor instead of creating a temporary burrowed unit. Creating a real burrowed unit would require issuing its unburrow command and cleaning up duplicate gameplay units; the safer pattern leaves the warp-trained unit authoritative and creates only a transient `CActorModel`.

Example project wiring:

```xml
<CBehaviorBuff id="MyZergWarpUnburrowVisual">
    <InfoFlags index="Hidden" value="1"/>
    <Requirements value="HaveMyZergFaction"/>
    <InitialEffect value="MyZergWarpUnburrowVisualSet"/>
</CBehaviorBuff>

<CEffectApplyBehavior id="MyZergWarpUnburrowVisualExecute">
    <Behavior value="MyZergWarpUnburrowVisualMarker"/>
    <ValidatorArray value="MyTerranWarpFieldWarpIn"/>
</CEffectApplyBehavior>

<CActorModel id="MyZergWarpUnburrowVisualSwarmling" parent="ModelAdditionNoAnims">
    <Model value="HotSSwarmling"/>
    <Inherits index="Opacity" value="0"/>
    <Inherits index="Visibility" value="0"/>
    <On Terms="Behavior.MyZergWarpUnburrowVisualMarker.On; ValidateUnit CasterHotSSwarmling" Send="Create"/>
    <On Terms="ActorCreation" Send="AnimBracketStart Burrow Burrow IGNORE Unburrow ClosingFull,OpeningPlayForever,Instant"/>
    <On Terms="ActorCreation" Send="TimerSet 0.062500 Unburrow"/>
    <On Terms="TimerExpired; TimerName Unburrow" Send="AnimBracketStop Burrow"/>
    <On Terms="TimerExpired; TimerName Unburrow" Send="TimerSet 2.000000 Destroy"/>
    <On Terms="TimerExpired; TimerName Destroy" Send="Destroy"/>
</CActorModel>
```

Attach `MyZergWarpUnburrowVisual` only to ground Zerg units with a known burrowed counterpart and a unit model that supports the Burrow/Unburrow animation bracket. Confirm each selected unit's model supports the Burrow/Unburrow animation bracket.

Keep the `UnderConstruction` validator on the automatic marker application so normal Gateway/Robotics/Stargate train-at-structure production does not show the field-warp unburrow actor. If a map creates a unit through Galaxy and immediately replaces it with a Zerg unit, prefer creating the real burrowed form and issuing its native unburrow order from Galaxy. This matches the engine's normal burrow/unburrow actor path and avoids relying on a presentation-only effect that may fire before the created unit's actor scope is ready.

Confirmed scripted-arrival examples:

- `RoachCorpser` -> create `RoachCorpserBurrowed`, issue `BurrowHotSCorpserUp`.
- A custom roach variant -> create its custom burrowed variant and issue its custom unburrow command.
- A custom hydralisk variant -> create its custom burrowed variant and issue its custom unburrow command.

An explicit scripted delay behavior remains a fallback when a real burrowed form or unburrow command is unavailable. For the actor-marker path, preload the scripted delay/execute/marker rows alongside every actor/model row, and keep `CValidatorUnitType` validators explicit with `WhichUnit Value="Caster"`.

### Static Stacked Campaign Production Buttons

For LotV campaign production structures, prefer static XML button stacks over runtime command-card edits:

- Put each faction's train button on the same Row/Column as its vanilla anchor.
- Give every stacked button a mutually exclusive requirement. Exactly one button in a stack should satisfy `Show`/`Use` for a player.
- Add buttons to the card layer the structure actually opens. Campaign structures often have both `CardLayouts index="0"` and a second campaign card layer; grep the vanilla unit first and patch the same layer as the relevant `*TrainAI` buttons.
- If inherited vanilla buttons conflict with project buttons, hide them with data requirements that become false when the project upgrades are granted. Avoid `CatalogFieldValueSet` command-card rewrites for production UI.
- Keep names/tooltips anchored on real `CButton` and train ability data. Runtime-only strings are vulnerable to SC2 Editor pruning.
- Keep custom `CButton` rows in `ButtonData.xml`, not broad `GameData.xml`. If an Editor save regenerates typed `ButtonData.xml` rows for buttons moved to `GameData.xml`, treat that as a canonicalization signal and remove the duplicate entry.
- Resolve the original button's effective `Name`, `Tooltip` and appenders first. Reuse accurate keys even when they differ from the face ID. Scope corrections to the affected variant. Follow the [training text guidance](../../../skills/sc2-data-naming-and-text/references/writing-patterns.md#训练说明分工) and [localization workflow](../../../skills/sc2-localization/SKILL.md) for per-locale checks and anchor audits.
- If `GameStrings.txt` loses a key that is still referenced by `Name`, `Tooltip`, or `Description` XML, restore the key or remove the stale XML reference. If the lost key is only helper/editor metadata, prefer `ObjectStrings.txt` or no player-facing anchor.

For Drone build submenus, use the vanilla submenu IDs when adding buttons:

```xml
<CardLayouts index="1" CardId="ZBl1">...</CardLayouts>
<CardLayouts index="2" CardId="ZBl2">...</CardLayouts>
```

Use both the inherited submenu index and the vanilla `CardId`. `CardId` is the submenu target (`ZBl1` / `ZBl2`), while `index` ensures the mod patch overrides the inherited Drone submenu instead of appending a duplicate card that the command card may not open.

---
