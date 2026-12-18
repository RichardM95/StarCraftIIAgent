# SC2 Data Editor – Wizards

## Key References

| Resource | URL |
|---|---|
| Data Wizard Documentation | https://sc2mapster.wiki.gg/wiki/Data_Wizard_Documentation |
| Wizard Tutorial | https://sc2mapster.wiki.gg/wiki/Data/Wizard_Tutorial |
| SC2Mapster wiki | https://sc2mapster.wiki.gg/ |
| ShadowDragon Base.SC2Data (example wizards) | https://github.com/ShadowDragonSC2/Base.SC2Data/tree/main/EditorWizards |

## Wizard File Structure

File: `MyWizard.BliZWiz`

Root element is `<wizardfile>`, containing one or more `<wizard>` elements:

```xml
<?xml version="1.0" encoding="utf-8"?>
<wizardfile>
    <wizard id="MyWizard">
        <name>My Custom Wizard</name>
        <description>Creates a unit with associated actor and effect.</description>
        <category>Data/Custom</category>
        <objecttypes create="Unit;Actor;Effect"/>
        <!-- inputs, entries, conditions, etc. -->
    </wizard>
</wizardfile>
```

## Core Elements

### Wizard Element

Defines the wizard itself:

- `<name>`: Display name in menu.
- `<description>`: Detailed description.
- `<category>`: Menu path (e.g., "Data/Custom").
- `<objecttypes>`: Supported types for create/load/view (e.g., `create="Unit;Actor"`).
- `<instructions>`: Optional dialog instructions (per page).
- `<hidden>`: Hide from menu (for embedded wizards).

### Input Element

User inputs for the dialog:

- `id`: Unique identifier.
- `type`: Control type (e.g., `WizardText`, `WizardMenu`, `WizardRadio`, or any catalog type like `int32`, `CStringLink`).
- `<name>`: Label.
- `<tooltip>`: Help text.
- `<default value="...">`: Initial value.
- `<item>`: For menus/radios (with `value` and `text`).
- `<condition>`: Visibility conditions.
- Layout: `page`, `column`, etc.

Example:

```xml
<input id="UnitName" type="string">
    <name>Unit Name</name>
    <default value="MyUnit"/>
</input>
```

### Entry Element

Catalog entries to create/modify:

- `catalog`: Type (e.g., "Unit").
- `type`: Entry type (e.g., "CUnit").
- `<id>`: Entry identifier (evaluated).
- `<parentid>`: Parent entry.
- `<field>`: Fields to set (with `<value>`, `<index>`, etc.).
- `<token>`: Tokens to set.
- `<condition>`: When to process.

Example:

```xml
<entry catalog="Unit" type="CUnit">
    <id>^UnitName^</id>
    <field id="LifeMax">
        <value>^HealthValue^</value>
    </field>
</entry>
```

### Condition Element

Boolean logic for UI/data flow:

- `input`: Input to check.
- `value`: Required value.
- `match`: Comparison (equal, begin, end, contain).
- `operator`: Numeric ops (greater, less, etc.).
- `logic`: and/or/not.
- Nested conditions.

Example:

```xml
<condition input="HasShield" value="1"/>
```

### Validate Element

Enforce rules:

- `type`: error/confirm/warning.
- `<condition>`: When to validate.
- `<text>`: Message.

Example:

```xml
<validate type="error">
    <condition input="UnitName" empty="0"/>
    <text>Unit name cannot be empty.</text>
</validate>
```

### Macro Element

Reusable expressions:

- `id`: Identifier.
- `replaceSrc/replaceDst`: Text replacement.
- `truncate`: Max length.

Example:

```xml
<macro id="UnitId">MyMod_^UnitName^</macro>
```

## String Evaluation

Evaluated strings use `^tokens^`:

- `^InputId^`: Input value.
- `^MacroId^`: Macro value.
- `ENTRYINDEX`, `VALUEINDEX`, `ITEMINDEX`: Indices.
- Catalog refs: `ref=TYPE,ENTRYID,FIELDPATH` or `ref=TYPE,ENTRYID,FIELDPATH#` for count.
- Arithmetic: `^Value1^ + ^Value2^`.

Example: `<value>^BaseHP^ * 2 + 10</value>`
