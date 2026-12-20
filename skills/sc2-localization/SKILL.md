---
name: sc2-localization
description: Use when adding or changing StarCraft II catalog names, descriptions, or tooltips, editing localization files, or fixing a player UI, Data Editor, or Trigger Editor string. Covers GameStrings.txt, ObjectStrings.txt, TriggerStrings.txt, and string anchor audits. 用于本地化文本键、GameStrings/ObjectStrings/TriggerStrings 锚点维护与热键修复。
---

# SC2 Localization & String Anchors

Use for development-time string keys, references, and file-format diagnostics in the selected project.

## Files and Reference

Localization files live in `<ModName>.SC2Mod/<locale>.SC2Data/LocalizedData/`.

| File | Purpose and key examples |
|---|---|
| `GameStrings.txt` | Player-visible text including unit names, descriptions, tooltips and GUI text parameters such as `Param/Value/lib_<LibraryID>_<ParamID>` |
| `ObjectStrings.txt` | Data Editor metadata (`EditorPrefix`, `EditorSuffix`, `EditorDescription`) and confirmed editor-only labels |
| `TriggerStrings.txt` | Trigger Editor labels, syntax and hints such as `FunctionDef/Grammar/ID` |
| `GameHotkeys.txt` | Actual bindings such as `Button/Hotkey/ID`. Preserve each locale's existing binding. |
| `ConversationStrings.txt` | Text read by the conversation and voice-over systems, including `VoiceOver/...`, conversation groups and comments |

Use [localization.md](../../wiki/implementation/localization.md) for the authoritative file reference and surface-to-anchor mapping. XML authoring belongs to [xml-patterns.md](../../wiki/implementation/xml-patterns.md) and the `sc2-catalog-xml` skill.

A GUI text parameter can resolve an external string through `Param/Value/...`
even when the key is absent from the XML. Keep its value in `GameStrings.txt`.
Keep explicit empty values for parameters that intentionally show no text.
Store the parameter definition's editor label under `ParamDef/Name/...` in
`TriggerStrings.txt`.

Use `sc2_text_set` with an explicit `table` for custom anchors whose prefixes do
not identify a consumer. Specify `move_from` only after confirming the source
entry belongs in the destination and has no independent consumer. Review
cross-table differences before moving or removing a value.

## Catalog Text Workflow

Follow the command card and mounted ability to the effective requirement. Walk nested
`Use` operands for counted behaviors, units and upgrades. A hidden status can still
name an unmet prerequisite. For example, a hidden `RouteKnown` buff referenced by
`CountBehavior` needs its effective name in the runtime locale's `GameStrings.txt`.
An editor label alone cannot supply it. Check the locked button in game. A
`Show`-only filter or an unrelated internal buff alone does not establish a
player-facing name. Check other consumers before moving a key between tables.

If the button description renders but native resource icons or prices are missing, start with [the command and its requirements](../../wiki/implementation/xml-patterns/production.md#missing-native-cost-on-a-working-command). Keep `TooltipAppender` for supplemental text such as bonuses. Leave native fees out of the description.

1. For each new or changed unit, ability, upgrade, effect, behavior, or button text, identify where it appears. Check the world hover, selection panel, command-card button, tooltip, or Data Editor as applicable. Confirm the effective field and key against the object and its active dependencies. Use that evidence to decide which table supplies the text.
2. Inspect the target mod's existing locale folders and project convention. Use the requested runtime locale; if it is unresolved, confirm it with the user before writing. Neither an `enUS` example nor the user's language selects the locale or authorizes migration.
3. Write player-facing values, including displayed `Unit/Name/ID` values, to `GameStrings.txt`. Write editor metadata and confirmed editor-only names to `ObjectStrings.txt`. Maintain the same key in both files only when project evidence establishes that each table independently needs it. When adding a player-facing string, set the reference in the XML field that consumes it. Reuse valid existing references and same-locale values from active dependencies as applicable.
4. Before handoff, verify that each affected player display's effective key resolves to the intended value in the target locale. Check indirect references separately. Run the read-only anchor audit against the actual target.

   ```powershell
   python tools/audit-gamestrings-anchors.py --mod-dir "<target>" --locale "<actual-locale>" --ui-language en
   ```

5. After an Editor save that touches Catalog XML, run the read-only audit again. Confirm that reported keys need restoration for a player display before copying values from `ObjectStrings.txt`. Use `--fill` when all entries it would restore are confirmed. For a mixed report, restore the confirmed entries individually. Review the restored `GameStrings.txt` and rerun the read-only audit. Use the evidence stages defined in [AGENTS.md](../../AGENTS.md) when reporting validation.

## Catalog Changes and Anchors

Use the field the display actually reads. A unit's `Description` can reference a `Unit/Tooltip` key or an existing `Button/Tooltip` key.

```xml
<CUnit id="MyUnit">
    <Description value="Unit/Tooltip/MyUnit"/>
</CUnit>
```

```text
Unit/Tooltip/MyUnit=Player-facing unit description here.
```

An explicit reference helps preserve a new player-facing entry through Editor saves.

## Write Catalog References and Player Text Together

With `sc2_catalog_patch`, include `game_strings` in a `set` or `create` operation to preview the XML reference and its text in the same candidate. Supply the string key as the Catalog field value and the text for each registered GameText locale.

```json
{
  "operation": "set",
  "catalog": "Unit",
  "object_id": "MyUnit",
  "field_path": "Name",
  "value": "Unit/Name/MyUnit",
  "game_strings": {
    "Name": {"zhCN": "巡逻无人机", "enUS": "Patrol Drone"}
  }
}
```

For `create`, use the same field names in `fields` and `game_strings`. Supported fields are `Name`, `Tooltip`, and `Description`. The tool uses the actual key from the field, including a `Button/Tooltip/...` key in a unit description. Review the candidate and apply it through the normal Catalog transaction.

For a button's `Hotkey` field, use `game_hotkeys` with the same field-to-locale
mapping. The candidate updates `GameHotkeys.txt` together with the Catalog
reference and any `game_strings` supplied by the operation.

## Optional KSP Diagnostics

[Localization Editor SC2 KSP](https://github.com/VoVanRusLvSC2/Localization-Editor-SC2-KSP) is an optional existing desktop diagnostic, not a replacement for anchor restoration. CLI installation is documented in [PR #1](https://github.com/VoVanRusLvSC2/Localization-Editor-SC2-KSP/pull/1/files).

When the CLI is available:

```powershell
sc2loc check-missing "<target>/<locale>.SC2Data/LocalizedData/GameStrings.txt" --json
```

`--json` is optional. Diagnostics cover missing sibling locale files, cross-language missing keys, blank or `null`-like values, malformed lines without `=`, duplicate keys and read errors. Exit codes: `0` clean; `1` warnings/errors; `2` usage/input error; `3` unexpected runtime failure.

For localization-error fixes, perform the workflow end-to-end: inspect categories, correct their causes in the text files, and rerun after corrections until resolved. If the CLI is unavailable, manually inspect sibling locale files and preserve key parity across languages.

When fixing lines, split at the first `=` and preserve subsequent `=` characters in the value. Keep one canonical entry per key when removing duplicates.

## Text Preservation and Writing

- Preserve source meaning, placeholders, markup and tone when translating existing text. Keep terminology consistent across localization files and UI-facing strings.
- When writing or revising player-facing descriptions, follow the [data naming and player text skill](../sc2-data-naming-and-text/SKILL.md).
- Before creating new text, ask for project templates or reference examples such as nearby keys, faction voice, UI wording, or comparable strings. If none are available, identify the text as a best-effort draft in the handoff.

A Components map can inherit all Catalog data. When the local Catalog audit reports that no local GameData applies, check the actual changed string table and consumer (for example, the trigger ID and its TriggerStrings key). Do not create a GameData directory to satisfy the audit.
