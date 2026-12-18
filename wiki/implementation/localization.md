# Localization Files

## Choose the File by Use

Trace the effective field and the consumer that reads it. Catalog types and key segments such as `Unit/Name` or `Behavior/Tooltip` require evidence of how the object is used.

| Use | File | Example keys |
|---|---|---|
| Names, descriptions, tooltips, objectives and GUI text parameters read by the game | `GameStrings.txt` | `Button/Name/ActivateStasisWard`, `Button/Tooltip/ActivateStasisWard`, `Unit/Name/ID`, `Param/Value/lib_<LibraryID>_<ParamID>` |
| Actual shortcut bindings | `GameHotkeys.txt` | `Button/Hotkey/ActivateStasisWard` |
| Data Editor metadata and labels confirmed to be editor-only | `ObjectStrings.txt` | `Type/EditorPrefix/ID`, `Type/EditorSuffix/ID`, `Type/EditorDescription/ID`, editor-only `Type/Name/ID` |
| Trigger Editor labels, syntax and hints | `TriggerStrings.txt` | `FunctionDef/Name/ID`, `FunctionDef/Grammar/ID`, `FunctionDef/Hint/ID`, `Trigger/Name/ID` |
| Conversation and voice-over entries | `ConversationStrings.txt` | `VoiceOver/Adept/Attack00`, `Conversation/InfantryJumper/Group00001`, `Conversation/MechGunner/Comment00001` |

Keep the value in the table its consumer reads. The zhCN Void reference has three `Conversation/Name/...` keys in both `ConversationStrings.txt` and `ObjectStrings.txt`. Check which consumers use each value before removing a cross-table entry. A message displayed by a trigger through a game-text reference uses `GameStrings.txt`. A line resolved by the voice-over system uses `ConversationStrings.txt`.

Native GUI text parameters can form the `Param/Value/...` key implicitly. A
library parameter uses `Param/Value/lib_<LibraryID>_<ParamID>`. Preserve
deliberate empty values in `GameStrings.txt` for blank labels and tooltips.
The definition's editor name uses `ParamDef/Name/...` in `TriggerStrings.txt`.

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

## TooltipAppender 提示信息附加

在 `Base.SC2Data/GameData/ButtonData.xml` 的 `CButton` 上用 `TooltipAppender` 补充正文。`Text` 指向目标语言 `GameStrings.txt` 中的完整键。先检查继承和本地附加项，确保最终只显示一次。

- **固定附加**。当按钮的全部使用场景都享受该加成时，可直接写 `<TooltipAppender Text="Button/Tooltip/ExampleBonus"/>`。多个按钮可共用一个文本键。若只有部分入口享受加成，先区分按钮或使用能准确区分场景的条件。
- **条件附加**。升级或状态决定是否显示时，用 `Validator` 指向对应验证器。验证器应能在悬停时的上下文中求值。生产建筑和训练完成后的单位可能拥有不同的行为。
- **原生栏**。费用、人口、孵化时间和充能冷却由实际指令提供。参见[费用栏缺失排查](xml-patterns/production.md#missing-native-cost-on-a-working-command)和[训练说明分工](../../skills/sc2-data-naming-and-text/references/writing-patterns.md#训练说明分工)。

### 同一个按钮配置两条附加提示

以下是用户提供的其他模组示例。两个验证器、图标和热键别名沿用来源模组的定义。

```xml
<CButton id="CurrentHeroPassivesGoliathU">
    <TooltipAppender Validator="HaveDrakkenDefense" Text="DrakkenGoliathU"/>
    <TooltipAppender Validator="HaveMasterMechanic" Text="SwannGoliathU"/>
    <Icon value="Assets\Textures\sc2_ui_userprofile_ladderlist_icon_exclamation.dds"/>
    <HotkeyAlias value="CurrentHeroPassivesHERCU"/>
</CButton>
```

`Text="SwannGoliathU"` 对应 `zhCN.SC2Data/LocalizedData/GameStrings.txt` 中等号左侧同名的键。这里沿用来源模组的自定义键。另一条提示的 `DrakkenGoliathU` 文案由来源模组提供，移植时核对目标语言能解析到该键。

```text
SwannGoliathU=墨诺提俄斯武装机器人获得D.vid框架，晶体矿消耗-45，瓦斯消耗-25，建造时间-25%，体型-35%
```

两条验证器各自决定对应文字是否附加。使用下表核对游戏内的预期显示。

| `HaveDrakkenDefense` | `HaveMasterMechanic` | 悬停说明 |
| --- | --- | --- |
| 未满足 | 未满足 | 仅显示已有正文 |
| 满足 | 未满足 | 追加 `DrakkenGoliathU` |
| 未满足 | 满足 | 追加 `SwannGoliathU` |
| 满足 | 满足 | 按配置顺序追加 `DrakkenGoliathU`、`SwannGoliathU` |

要让每条附加提示另起一行，把 `<n/>` 放在各自字符串值的开头，即写成 `键=<n/>提示文字`。仓库内孟斯克按钮示例使用同一个按钮挂接两条独立提示，简中字符串也展示了开头的换行标记。[按钮 XML](../../DataEditorXML/SC2GameDataComponents/CM/CM_Core_Mengsk.SC2Mod/Base.SC2Data/GameData/ButtonData.xml) · [简中字符串](../../DataEditorXML/SC2GameDataComponents/CM/CM_Core_Mengsk.SC2Mod/zhCN.SC2Data/LocalizedData/GameStrings.txt)

### 共用天赋按钮的预期显示

以《肉鸽之心》的「代谢增速」为例，每项升级贡献基础移速的 50%。共用按钮由三处数据共同驱动。

- **显隐**由单位命令卡的 `LayoutButtons.Requirements` 控制。两项升级任一生效时显示同一个按钮。
- **正文**由 `CButton.Tooltip` 引用的字符串提供。若使用动态数据引用，可让两项升级各给同一个仅用于显示的 Catalog 数值加 50，正文引用该玩家的数值。仓库内孟斯克样例展示了用升级改变 `Effect.Amount` 并以 `player="current"` 读取的写法。复用时须核对正文数值和验证器检查的是同一玩家，尤其是查看其他玩家单位时。[升级 XML](../../DataEditorXML/SC2GameDataComponents/CM/CM_Core_Mengsk.SC2Mod/Base.SC2Data/GameData/UpgradeData.xml)
- **附加提示**由两个独立的 `TooltipAppender` 控制。每个验证器只检查对应升级是否生效。

下方是共用按钮内部的字段片段。`HaveMetabolicBoost`、`HaveMetabolicOverdrive` 和 `MetabolicSpeedBonusDisplay` 是待接入的示例 ID。使用前分别绑定目标模组的验证器和总加成数值。

```xml
<Tooltip value="Button/Tooltip/MetabolicSpeedBonus"/>
<TooltipAppender Validator="HaveMetabolicBoost" Text="Button/Tooltip/MetabolicBoostActive"/>
<TooltipAppender Validator="HaveMetabolicOverdrive" Text="Button/Tooltip/MetabolicOverdriveActive"/>
```

```text
Button/Tooltip/MetabolicSpeedBonus=基础移动速度提升<d ref="Effect,MetabolicSpeedBonusDisplay,Amount" player="current" precision="0"/>%。
Button/Tooltip/MetabolicBoostActive=<n/>代谢增速已生效。
Button/Tooltip/MetabolicOverdriveActive=<n/>超级代谢增速已生效。
```

| 已生效的升级 | 命令卡 | 悬停正文 | 提示信息附加 |
| --- | --- | --- | --- |
| 两项都没有 | 隐藏 | — | — |
| 仅代谢增速 | 代谢增速 | 基础移动速度提升50%。 | 代谢增速已生效。 |
| 仅超级代谢增速 | 代谢增速 | 基础移动速度提升50%。 | 超级代谢增速已生效。 |
| 两项都有 | 代谢增速 | 基础移动速度提升100%。 | 代谢增速已生效。<br>超级代谢增速已生效。 |

在目标语言核对正文键、两条附加键和换行标记。用四种状态分别验证按钮数量、百分比和附加行的顺序，双项状态须看到两条独立提示。

---

## Automated String Restoration

`audit-gamestrings-anchors.py` accepts `--locale` (default `enUS`). For Niadra, select `--mod-dir "../StarCraft II/Mods/Niadra.SC2Mod" --locale zhCN`. The project's naming contract records its migration status and pre-existing anchor omissions.

Audit the target and locale before handoff. After a Catalog save in the SC2 Editor, run the same read-only check to find any keys that need restoration.

```powershell
python tools/audit-gamestrings-anchors.py --mod-dir "<target>" --locale "<actual-locale>" --ui-language en
```

The audit resolves target Catalog anchors and inherited values using the selected locale and confirmed active dependencies. A Catalog key with a same-locale `ObjectStrings.txt` entry can serve as editor metadata. Effective unit display fields, mounted command-card names and tooltips, requirement hints, and visible status icons still require `GameStrings.txt`. An implicit button tooltip without a known anchor is optional. Scalar overrides supersede earlier fields, and `##id##` expands per concrete object. Custom UI text in triggers or layouts requires a separate consumer check.

Review the `[TABLE ...]` findings for entries in another table. The diagnostic
names the locale, source, expected table, key and observed consumer where
available. A conventional key without a resolved consumer is a review candidate.
Use read-only audits before cleaning cross-table differences.

`--mods-dir`, `--campaigns-dir` and `--official-cache` select dependency evidence. Missing dependency or locale coverage yields an unconfirmed result. Review the source text before restoring confirmed command-card or status keys, which `--fill` leaves for manual review. Reuse inherited strings in the selected locale. `test-suite.py --locale zhCN` forwards that locale and the dependency roots. Its default is `enUS`.
