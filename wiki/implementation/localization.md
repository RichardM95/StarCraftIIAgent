# Localization Files

## Choose the File by Use

Trace the effective field and the display that reads it. Catalog types and key segments such as `Unit/Name` or `Behavior/Tooltip` can appear in either string table depending on their use.

| Use | File | Example keys |
|---|---|---|
| Names, descriptions, and tooltips read by the game for display | `GameStrings.txt` | `Unit/Name/ID`, `Abil/Name/ID`, `Upgrade/Name/ID`, `Effect/Name/ID`, `Behavior/Tooltip/ID`, `Button/Tooltip/ID` |
| Data Editor metadata and labels confirmed to be editor-only | `ObjectStrings.txt` | `Type/EditorPrefix/ID`, `Type/EditorSuffix/ID`, `Type/EditorDescription/ID`, editor-only `Type/Name/ID` |
| Trigger Editor function and trigger names | `TriggerStrings.txt` | `FunctionDef/Name/ID`, `Trigger/Name/ID` |

Keep the value in the table its display reads. When project evidence shows that both tables independently need the same key, maintain each value in its own table.

---

## Rule for New XML Entries

For a new player-facing string, set the XML reference in the field the display reads. For an existing string, check the effective reference, including inherited references and same-locale values in active dependencies. Follow the [Catalog text workflow](../../skills/sc2-localization/SKILL.md#catalog-text-workflow) when authoring and checking these entries.

An explicit reference helps preserve a new player-facing entry through Editor saves.

### Examples from CM_Core_Base.SC2Mod

Compare `Base.SC2Data/GameData/UnitData.xml` with the two tables in each locale's `LocalizedData/`.

- The `NovaBoombotBurrowed` unit's `Name` field references `Unit/Name/NovaBoombot`, which is in `GameStrings.txt` in both `enUS` and `zhCN`.
- The unselectable helper unit `AlarakSupplicantWarpTrainCreator` has its `Unit/Name/...` entry only in `ObjectStrings.txt` in both locales.
- The `MutatorTurkey` unit's `Description` references `Button/Tooltip/CritterMutatorTurkey` in `GameStrings.txt` in both locales. Preserve that effective key when editing its text.

For `Unit/Name` keys, the sample has 733 entries in `GameStrings.txt` and 8 in `ObjectStrings.txt` for `enUS`, and 731 and 7 respectively for `zhCN`. The two tables share no keys within either locale.

---

## Automated String Restoration

`audit-gamestrings-anchors.py` accepts `--locale` (default `enUS`). For Niadra, select `--mod-dir "../StarCraft II/Mods/Niadra.SC2Mod" --locale zhCN`. The project's naming contract records its migration status and pre-existing anchor omissions.

Audit the target and locale before handoff. After a Catalog save in the SC2 Editor, run the same read-only check to find any keys that need restoration.

```powershell
python tools/audit-gamestrings-anchors.py --mod-dir "<target>" --locale "<actual-locale>" --ui-language en
```

The audit resolves target Catalog anchors and inherited values using the selected locale and confirmed active dependencies. A Catalog key with a same-locale `ObjectStrings.txt` entry can serve as editor metadata. Effective unit display fields, mounted command-card names and tooltips, requirement hints, and visible status icons still require `GameStrings.txt`. An implicit button tooltip without a known anchor is optional. Scalar overrides supersede earlier fields, and `##id##` expands per concrete object. Custom UI text in triggers or layouts requires a separate consumer check.

`--mods-dir`, `--campaigns-dir` and `--official-cache` select dependency evidence. Missing dependency or locale coverage yields an unconfirmed result. Review the source text before restoring confirmed command-card or status keys, which `--fill` leaves for manual review. Reuse inherited strings in the selected locale. `test-suite.py --locale zhCN` forwards that locale and the dependency roots. Its default is `enUS`.
