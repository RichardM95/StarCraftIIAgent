# Command Cards, Production, Costs & Warp

Detailed rules for `CardLayouts`, production chains, native cost display, and `CAbilWarpTrain`.

## Command Card Layout & Indexing Semantics

Before restoring a missing entry, trace the effective `root → destination → return` path for the actual producer and form. Classify each route as normally visible, gated, intentionally hidden, or test-only using project decisions, inherited slots, and runtime gates. A destination page alone cannot establish player access. With unclear intent, preserve the layout and report the missing evidence. Test eligible and ineligible states, then open and return on the original card. See [command card evidence](../../../wiki/guides/offline-testing.en.md#command-card-evidence).

Write simple fields of a new or edited button as attributes on one line, keeping the exact page, button index, field values, and explicit empty overrides:

```xml
<CardLayouts index="0">
    <LayoutButtons index="2" Face="SwarmStimulant" Type="AbilCmd" AbilCmd="SwarmStimulant,Execute" Requirements="" Row="1" Column="0"/>
</CardLayouts>
```

For an inherited button, verify the page and array index against the effective unit first. Remove it with `<LayoutButtons index="8" removed="1"/>`; move it with a coordinate override such as `<LayoutButtons index="8" Row="1" Column="0"/>`. To undo a local addition, delete its declaration and verify the indices of later implicit buttons and pages. Avoid empty pages, unindexed coordinate-only buttons, and deletion by clearing `Face` and setting `Type` to `Undefined`.

### Index and Coordinate Rules

- `Row` is `0-2` and `Column` is `0-4`, both 0-based. Spoken and screenshot coordinates are 1-based: 第2行第5列 is `Row="1" Column="4"`.
- `index="N"` addresses position `N` of the array **below this file in the merge chain** (dependency layers, then `parent=`), not a line number. Resolve it from the merged state; when a parent is rewritten in the same layer, children rebase onto the parent's post-merge array first.
- Overriding or moving an inherited button needs `index` plus the changed fields. Appending a new button may omit `index`; it lands at the end in file order. A coordinate-only entry without `index` adds a second button and leaves the inherited one in place.
- If training charges correctly but the hover omits costs, follow [native cost diagnosis](../../../wiki/implementation/xml-patterns/production.md#missing-native-cost-on-a-working-command) before editing prices or text. Compare card and ability `Requirements` first; keep the ability gate and any distinct visibility rules.
- Unmentioned fields inherit. Override the affected index and only the fields that change. When replacing a command, clear obsolete bindings explicitly where legal (e.g. `Requirements=""`) and preserve those clears when folding. Supply typed values for `Row`, `Column`, and `Type`.
- Recheck the merged page and its descendants after a move or removal. Repack only the affected suffix when an index gap disrupts rendering or an order change is necessary. Preserve unrelated effective bindings and retire stale trailing indices. See [common command-card regressions](../../../wiki/implementation/xml-patterns/catalog-rules.md#common-command-card-regressions).
- A blank button means no `Face` and no `AbilCmd`: a coordinate-only entry or `Face="" Type="Undefined"`. Both render an unreadable empty cell. A `Type="Undefined"` entry that carries a `Face` is a legal display-only button; if it also carries `AbilCmd`, the field is inert, so rewriting it to `AbilCmd` changes gameplay and needs a decision, not a format pass.
- Keep one `CardLayouts` element per card per `CUnit`. A second element with the same `CardId` merges as appended buttons and duplicates the page.
- Card navigation is layout, not an ability: a submenu back button is `Type="CancelSubmenu"` with no `AbilCmd`. Do not add a page-back `CAbilEffectInstant` plus empty `CEffectSet` just to carry the button.
- **Folding rule:** Only fold simple, unique scalar children of the edited button. Preserve mixed or nested content, comments, repeated fields, attribute/child name conflicts, and explicit empty values such as `Requirements=""`.

## Production & Command Card Workflow

- For discrepancies in batch size, fractional supply, time, or refunds, compare the native display with [order and morph measurements](../../../wiki/implementation/xml-patterns/production.md#batch-and-morph-measurements) before editing balance values.
- For an inherited or missing command, run:
  ```powershell
  python tools/audit-actor-and-card-integrity.py --mode effective --mod-dir "<component>" --unit "<UnitID>" --json
  ```
  Repeat `--unit` for alternate forms and supply `--baseline "<earlier component>"` to inspect removed, moved, or unmounted commands. Review field providers, card page, coordinates, and `Show`/`Use` gates. Reproduce unresolved overlaps in the actual player state before changing slots.
- When an isolated map and a campaign map disagree, compare declared dependencies, the Catalog provider for each affected field, and the client's observed result. Repeat `--mod-dir` for explicit campaign maps and use `--strict --json` to find incomplete dependency reports. Follow [campaign-map acceptance workflow](../../../wiki/guides/offline-testing.en.md#campaign-map-command-card-acceptance) for representative native checks.
- Trace `Unit → Ability / Weapon → Effect → Behavior / Validator / Requirement`, then bring producer, button, Actor, Model, Sound, Mover, Turret, and localization into the same change.
- Verify in order: producer `AbilArray`, producing ability `InfoArray`, target `Unit`, button `Face`, `Type="AbilCmd"` with exact `AbilCmd`, actual card layout & inherited slot, then `Show`/`Use` Requirements.
- For faction branches, check effective `Show` gates on card and command, including multiple unlocks. For engine-controlled overlaps, verify each transition and restoration in the client. Preserve inherited `Attack`/`Stop`/`Rally`/morph slots. See [state and shared ability checks](../../../wiki/implementation/xml-patterns/catalog-rules.md#state-transitions-and-shared-abilities).
- Worker sub-menus must match both `CardLayouts index` and `CardId` — appending a same-named sub-card alone is insufficient.
- Units with weapons still need a valid `Attack` ability; movement/warp also require `Move`/`Warpable`.
- When copying abilities, audit `Smart`, `SmartPriority`, and `SmartValidatorArray` so right-click is not unexpectedly intercepted.
- Auto-cast filters handle generic target attributes; use validators for precise unit sets or quantity conditions. For scripted side effects, verify the actual caster and target events.

## Cost & Display Caveats

- Prefer native cost display; do not hardcode upgrade-variable numbers in tooltips.
- Check `IgnoreUnitCost`, the immediate product, and `InfoArray.Resource` together. Preserve working fees even when the intermediate unit is free. Verify native icons and actual spending separately.
- For batch production, query original `Resource` first, then compute total batch cost; morph may involve cost deltas.
- `CostResource` `Multiply` is reported as not applicable — prefer existing `Add`/`Subtract`/`Set` examples and verify against actual data.

## Warp & Production Upgrades

- Multiple `CAbilWarpTrain` on the same building sharing one warp opportunity must share one charge link with `Location=Unit` — otherwise cross-ability cooldown bypass or all-buildings-share-cooldown bugs occur.
- `WarpTrain` repeated `Unit` sub-items are normalized by the Editor on save; multi-unit output needs independent completion-stage logic rather than the standard `Train` batch example.
- Non-Protoss warp units: verify `Warpable`, birth/build Actor, `BuildModel`, and completion stages — successful normal training does not prove successful warp.
- For each form, verify tech-allow state. Weapon/armor per-level upgrades need each level and each form audited; if a shared damage effect is already modified by a vanilla upgrade, do not stack the same number again.
