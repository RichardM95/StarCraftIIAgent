---
name: sc2data-units-abilities
description: "SC2 Data Editor — Units, Abilities, Movers, Turrets, Requirements, and Races in XML."
---

# SC2 Data Editor – Units & Abilities

Use [sc2-catalog-xml](../../sc2-catalog-xml/SKILL.md) for project rules. Verify examples against the active project and its dependencies.

For command hotkeys run `python tools/sc2_hotkeys.py "<component>" --unit "<unit>" --locale zhCN --ui-language zh-CN`. Compare commands on the same active page only. A submenu trigger belongs to its source page. When an export flattens a submenu, record verified ability ownership in the sibling `<project>.agent/docs/design/command-pages.json` as `{"UnitId":{"SubmenuCardId":["AbilityId"]}}`. Explicit destination layouts take precedence. Treat `page_unknown` as insufficient evidence and `same_page_candidates` as a request to check simultaneous availability in game. Never remap keys from static candidates alone.
Use local schemas in `tools/schemas/sc2-xsd/` and `python tools/validate-mod.py --help` for component validation.

For missing native training costs, trace the producer slot to the paid command and its immediate product. Check duplicate card and ability requirements before changing unit or ability costs. See [native cost diagnosis](../../../wiki/implementation/xml-patterns/production.md#missing-native-cost-on-a-working-command) for inherited gates, stacked slots and two-stage training.

## Topics

<a id="key-references"></a><a id="file-organization-pattern--one-file-per-unit"></a><a id="xml-basics"></a>
- [Key References](references/key-references.md) — File Organization Pattern — One File Per Unit, XML Basics
<a id="units-unitdataxml"></a>
- [Units (`UnitData.xml`)](references/units-unitdata-xml.md)
<a id="abilities-abildataxml"></a>
- [Abilities (`AbilData.xml`)](references/abilities-abildata-xml.md)
<a id="ability-subtypes-reference"></a><a id="ability-fields-reference"></a><a id="movers-moverdataxml"></a><a id="turrets-turretdataxml"></a>
- [Ability Subtypes Reference](references/ability-subtypes-reference.md) — Ability Fields Reference, Movers (`MoverData.xml`), Turrets (`TurretData.xml`)
<a id="buttons-buttondataxml"></a><a id="requirements-requirementdataxml--requirementnodedataxml"></a><a id="naming-conventions"></a><a id="data-editor-recommended-view-settings"></a>
- [Buttons (`ButtonData.xml`)](references/buttons-buttondata-xml.md) — Requirements (`RequirementData.xml` / `RequirementNodeData.xml`), Naming Conventions, Data Editor Recommended View Settings
<a id="best-practices"></a><a id="task-routing-refinement"></a>
- [Best Practices](references/best-practices.md) — Task routing refinement
