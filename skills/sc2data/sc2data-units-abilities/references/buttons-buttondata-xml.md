# SC2 Data Editor – Units & Abilities

## Buttons (`ButtonData.xml`)

File: `Base.SC2Data/GameData/ButtonData.xml`\
Buttons are the command card icon + tooltip. Each ability's `CmdButtonArray` references a button by id.

Before moving buttons between pages, check the selected project's command-card conventions in its design notes. Keep combat abilities on the main card by default. When slots are tight, check which commands can coexist after upgrades and morphs. Share slots only under mutually exclusive visibility conditions. Add an active-ability submenu only when the user requests one.

```xml
<CButton id="MyAbilityButton">
    <Icon value="Assets\Textures\btn-ability-myability.dds"/>   <!-- 76×76 .dds -->
    <Tooltip value="Abil/Tooltip/MyAbilityButton"/>              <!-- GameStrings key -->
    <Name value="Abil/Name/MyAbilityButton"/>
    <Hotkey value="W"/>
</CButton>
```

Button icon naming convention: `btn-` prefix, 76×76 pixels, `.dds` format.

---

## Requirements (`RequirementData.xml` / `RequirementNodeData.xml`)

Requirements gate abilities, units, or research behind conditions.

```xml
<!-- A compound AND requirement -->
<CRequirement id="HaveBarracksAndArmory">
    <NodeArray index="0" value="CountUnitBarracksCompleteOnly"/>
    <NodeArray index="1" value="CountUnitArmoryCompleteOnly"/>
</CRequirement>

<!-- A node that counts completed buildings -->
<CRequirementCountUnit id="CountUnitBarracksCompleteOnly">
    <Link value="Barracks"/>
    <State value="Complete"/>
</CRequirementCountUnit>
```

---

## Naming Conventions

| Item | Convention |
|---|---|
| Unit id | `PascalCase` matching the unit type name (e.g., `MyHeroZealot`) |
| Ability id | `PascalCase`, typically `UnitNameAbilityName` (e.g., `AlarakPsiOrb`) |
| Button id | Same as ability id (e.g., `AlarakPsiOrb`) |
| Effect id | Same as ability id + effect role suffix (e.g., `AlarakPsiOrbDamage`) |
| Name strings | `"Unit/Name/UnitId"` or `"Abil/Name/AbilId"` — resolved via `GameStrings.txt` |
| EditorCategories | `"Race:Terran,AbilityorEffectType:Units"` |

---

## Data Editor Recommended View Settings

From the Data Editor **View** menu — settings that improve navigation and reduce common confusion:

| Setting | Recommended | Notes |
|---|---|---|
| Toggle Easy Mode | Off | Easy mode hides important fields |
| Display Object List As Tree | Off | Flat list is easier to search |
| Show Object Explorer | On | Useful cross-reference panel |
| Table View | On | Has a search bar for field names |
| Detail View | Off | Slows editor significantly |
| Sort Field By Source | On | Groups base vs. overridden fields |
| Combine Structure View | On | Some array fields break without it |
| Show Field Differences | On | Highlights what your mod overrides vs. parent |
| XML Syntax Highlighting | On | Essential for XML view work |

---
