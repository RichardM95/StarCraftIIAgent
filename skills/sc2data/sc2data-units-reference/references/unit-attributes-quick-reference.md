# SC2 Units Reference

## Unit Attributes Quick Reference

These are the `Attributes` values used in XML and the `c_unitAttribute*` constants in Galaxy.

| Attribute | Typical units | Galaxy constant |
|---|---|---|
| Light | Marines, Zerglings, most basic units | `c_unitAttributeLight` |
| Armored | Roaches, Marauders, Stalkers | `c_unitAttributeArmored` |
| Biological | All organic units (Terran infantry, all Zerg, most Protoss warriors) | `c_unitAttributeBiological` |
| Mechanical | All Terran vehicles/ships, Protoss mechs | `c_unitAttributeMechanical` |
| Massive | Ultralisks, Thors, Carriers, Tempests, Brood Lords | `c_unitAttributeMassive` |
| Psionic | Ghosts, High/Dark Templar, Overseers, Infestors, many Protoss | `c_unitAttributePsionic` |
| Structure | All buildings | `c_unitAttributeStructure` |
| Hover | Hellion (moves over some terrain) | `c_unitAttributeHover` |

## Task routing refinement

Unit IDs in this reference are lookup leads. Verify each ID and morph variant against the actual active dependencies and local overrides; a reference library does not establish target availability.
