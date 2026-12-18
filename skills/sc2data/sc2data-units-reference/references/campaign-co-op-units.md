# SC2 Units Reference

## Campaign & Co-op Units

These units exist in the editor's data (available as parents or `UnitCreate` targets) but are not present in standard multiplayer. Many originate from the singleplayer campaigns or co-op commanders. Editor IDs are best-effort — always verify against [ShadowDragon Base.SC2Data](https://github.com/ShadowDragonSC2/Base.SC2Data/blob/main/GameData/UnitData.xml) for the exact catalog ID.

> **Campaign key:** WoL = Wings of Liberty, HotS = Heart of the Swarm, LotV = Legacy of the Void, NCO = Nova Covert Ops (co-op), Co-op = Co-op Missions commander unit

### Terran Campaign Units

| Display Name | Editor ID | Campaign | Role |
|---|---|---|---|
| Firebat | `Firebat` | WoL | Short-range AoE flamethrower infantry; classic SC1 unit |
| Medic | `Medic` | WoL | Heals nearby biological units |
| Goliath | `Goliath` | WoL | Ground walker with cannons + anti-air missiles; classic SC1 unit |
| Vulture | `Vulture` | WoL | Fast hover bike; deploys Spider Mines |
| Spider Mine | `SpiderMine` | WoL | Burrowing proximity mine deployed by Vulture |
| Science Vessel | `ScienceVessel` | WoL | Detector; Irradiate, EMP Shockwave, Defensive Matrix |
| Wraith | `Wraith` | WoL | Cloaking fighter, air-to-air and air-to-ground |
| Spectre | `Spectre` | WoL | Ghost alternative; Psionic Lash, Permanent Cloak |
| Diamondback | `Diamondback` | WoL | Hovertank that can attack while moving |
| Predator | `Predator` | WoL | Fast anti-biological mech; Entropic Field AoE |
| Hercules | `Hercules` | WoL | Massive transport dropship |
| Marauder Commando | `MarauderCommando` | WoL | Enhanced Marauder campaign upgrade variant |
| HERC | `Herc` | NCO | Grappling hook infantry; close-range combat specialist |
| Hellbat Ranger | `HellbatRanger` | NCO | Ranged hellbat variant with extended attack range |
| Raven Type-II | `RavenTypeII` | NCO | Enhanced Raven with additional abilities |
| Assault Galleon | `AssaultGalleon` | Co-op | Massive capital ship (Horner co-op commander) |
| Dusk Wings | `DuskWings` | Co-op | Elite banshee mercenary unit |
| Strike Fighter | `StrikeFighter` | WoL/Co-op | Air strike support craft |

### Zerg Campaign Units

| Display Name | Editor ID | Campaign | Role |
|---|---|---|---|
| Brutalisk | `Brutalisk` | HotS | Massive melee beast; boss-level enemy |
| Aberration | `Aberration` | WoL/HotS | Large melee Zerg variant, tough and slow |
| Guardian | `Guardian` | HotS | Classic SC1 Brood War unit; long-range aerial ground attacker |
| Devourer | `Devourer` | HotS | Classic SC1 Brood War unit; anti-air with acid spores |
| Impaler | `Impaler` | HotS | Burrowed Hydralisk evolution; spike melee siege attacker |
| Swarm Queen | `SwarmQueen` | HotS | Kerrigan-era Queen; more aggressive combat role than standard Queen |
| Hunter Killer | `HunterKiller` | HotS | Named elite Hydralisk |
| Torrasque | `Torrasque` | HotS | Named elite Ultralisk; respawns on death |
| Leviathan | `Leviathan` | HotS | Giant Zerg capital ship (mission objective unit) |
| Primal Zergling | `PrimalZergling` | HotS | Zerus primal zerg variant |
| Primal Roach | `PrimalRoach` | HotS | Zerus primal zerg variant |
| Primal Hydralisk | `PrimalHydralisk` | HotS | Zerus primal zerg variant |
| Primal Mutalisk | `PrimalMutalisk` | HotS | Zerus primal zerg variant |
| Tyrannozor | `Tyrannozor` | HotS | Enormous primal zerg boss creature |
| Raptor | `Raptor` | HotS | Zergling evolution: jumps to higher ground |
| Swarmling | `Swarmling` | HotS | Zergling evolution: spawns three at once |
| Infested Terran (campaign) | `InfestedTerranCampaign` | WoL/HotS | Campaign-version Infested Terran with extended lifespan |

### Protoss Campaign Units

| Display Name | Editor ID | Campaign | Role |
|---|---|---|---|
| Dragoon | `Dragoon` | LotV | Classic SC1 unit; ranged ground walker |
| Dark Archon | `DarkArchon` | LotV | Classic SC1 unit; Maelstrom, Feedback, Mind Control |
| Scout | `Scout` | LotV | Classic SC1 fighter; attacks air and ground |
| Corsair | `Corsair` | LotV | Classic SC1 unit; Disruption Web AoE |
| Arbiter | `Arbiter` | LotV | Classic SC1 unit; cloaks nearby units, Stasis Field, Recall |
| Reaver | `Reaver` | LotV | Classic SC1 unit; launches Scarabs for massive single-hit ground AoE |
| Annihilator | `Annihilator` | LotV/Co-op | Tal'darim Immortal variant; stronger attack vs light |
| Wrathwalker | `Wrathwalker` | LotV/Co-op | Massive walker; sustained beam attack |
| Ascendant | `Ascendant` | LotV/Co-op | Tal'darim High Templar; Psionic Orb, Repeatedly-use HOTS Psionic Transfer |
| Vanguard | `Vanguard` | LotV | Protoss Zealot evolution; AoE beam weapon |
| Centurion | `Centurion` | LotV | Protoss Dark Templar evolution; charges into combat |
| Destroyer | `Destroyer` | LotV | Tal'darim Void Ray variant with Void Slash wave |
| Energizer | `Energizer` | Co-op | Fenix co-op; phased support unit, powers structures remotely |
| Slayer | `Slayer` | Co-op | Alarak co-op; stealthed Dark Templar variant |
| Supplicant | `Supplicant` | Co-op | Alarak co-op; sacrifices shields for damage |
| Havoc | `Havoc` | Co-op | Alarak co-op; buffs nearby units with Target Lock |
| Sentinel | `Sentinel` | LotV/Co-op | Artanis co-op; Zealot variant with Shield Overcharge |
| Corsair (Mirage) | `Mirage` | Co-op | Fenix co-op; enhanced Corsair variant |
| Interdictor | `Interdictor` | Co-op | Karax co-op carrier; spawns defensive fighters |
| Conservator | `Conservator` | Co-op | Karax co-op; armed static defense variant |
| Avenger | `Avenger` | Co-op | Alarak co-op; gains power from nearby deaths |
| Blood Hunter | `BloodHunter` | Co-op | Alarak co-op; heavily armored melee |
| Shadow Guard | `ShadowGuard` | Co-op | Nova co-op; Protoss-tech Ghost variant |
| Void Templar | `VoidTemplar` | LotV | Tal'darim zealot evolution with life-drain |

---
