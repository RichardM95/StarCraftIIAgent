# SC2 Units Reference

## Zerg

### Units

| Display Name | Editor ID | Exp | Type | Attributes | Role |
|---|---|---|---|---|---|
| Drone | `Drone` | WoL | Worker | Light · Biological | Builder/harvester; morphs into structures |
| Zergling | `Zergling` | WoL | Infantry | Light · Biological | Fast cheap melee swarm unit |
| Baneling | `Baneling` | WoL | Infantry | Light · Biological | Zergling morph; explodes for AoE acid damage |
| Roach | `Roach` | WoL | Infantry | Armored · Biological | Tough short-range unit with fast burrow regen |
| Hydralisk | `Hydralisk` | WoL | Infantry | Light · Biological | Ranged anti-air/ground attacker |
| Infestor | `Infestor` | WoL | Infantry | Light · Biological · Psionic | Fungal Growth, Infested Terran, Neural Parasite |
| Corruptor | `Corruptor` | WoL | Ship | Light · Biological · Psionic | Anti-air; mutates into Brood Lord |
| Mutalisk | `Mutalisk` | WoL | Ship | Light · Biological | Fast harassment flier with bouncing attack |
| Brood Lord | `BroodLord` | WoL | Ship | Armored · Biological · Massive · Psionic | Aerial siege; rains Broodlings |
| Broodling | `Broodling` | WoL | Infantry | Light · Biological | Short-lived melee unit spawned by Brood Lords |
| Ultralisk | `Ultralisk` | WoL | Infantry | Armored · Biological · Massive · Psionic | Massive melee with Kaiser Blades AoE |
| Queen | `Queen` | WoL | Infantry | Armored · Biological · Psionic | Transfuse, Creep Tumor, Spawn Larva; base defender |
| Overlord | `Overlord` | WoL | Ship | Armored · Biological · Massive · Psionic | Supply provider; upgrades to transport/Overseer |
| Overseer | `Overseer` | WoL | Ship | Armored · Biological · Massive · Psionic | Overlord morph: detector/scouting support |
| Infested Terran | `InfestedTerran` | WoL | Infantry | Light · Biological | Infestor-spawned limited-life attacker |
| Changeling | `Changeling` | WoL | Infantry | Light · Biological | Overseer-spawned spy; mimics enemy units |
| Nydus Worm | `NydusCanal` | WoL | Structure | Armored · Biological · Massive · Structure | Exit point of Nydus Network tunnel |
| Swarm Host | `SwarmHost` | HotS | Infantry | Armored · Biological | Siege unit; burrows and periodically spawns Locusts |
| Swarm Host (Burrowed) | `SwarmHostBurrowed` | HotS | Infantry | Armored · Biological | Active burrowed state spawning Locusts |
| Locust | `Locust` | HotS | Infantry | Light · Biological | Timed-life melee unit spawned by Swarm Host |
| Viper | `Viper` | HotS | Ship | Light · Biological · Psionic | Abduct, Blinding Cloud, Parasitic Bomb aerial support |
| Lurker | `Lurker` | LotV | Infantry | Armored · Biological · Psionic | Hydralisk morph; burrows to attack in a line |
| Lurker (Burrowed) | `LurkerBurrowed` | LotV | Infantry | Armored · Biological · Psionic | Burrowed/active state of Lurker |
| Ravager | `Ravager` | LotV | Infantry | Armored · Biological | Roach morph; artillery with Corrosive Bile |

### Structures

| Display Name | Editor ID | Exp | Notes |
|---|---|---|---|
| Hatchery | `Hatchery` | WoL | Main base (tier 1); spawns Larva |
| Lair | `Lair` | WoL | Hatchery morph (tier 2) |
| Hive | `Hive` | WoL | Lair morph (tier 3) |
| Extractor | `Extractor` | WoL | Gas harvesting building |
| Spawning Pool | `SpawningPool` | WoL | Enables Zerglings; produces Queens |
| Evolution Chamber | `EvolutionChamber` | WoL | Upgrades ground melee/missile/carapace |
| Baneling Nest | `BanelingNest` | WoL | Enables Baneling morph |
| Roach Warren | `RoachWarren` | WoL | Enables Roach; burrow upgrades |
| Hydralisk Den | `HydraliskDen` | WoL | Enables Hydralisk |
| Infestation Pit | `InfestationPit` | WoL | Required for Infestor, Hive |
| Spire | `Spire` | WoL | Enables Mutalisk, Corruptor, Overlord morph |
| Greater Spire | `GreaterSpire` | WoL | Spire morph; enables Brood Lord |
| Ultralisk Cavern | `UltraliskCavern` | WoL | Enables Ultralisk |
| Nydus Network | `NydusNetwork` | WoL | Creates Nydus Canal tunnels anywhere on creep |
| Spine Crawler | `SpineCrawler` | WoL | Ground-only defensive structure; can uproot and move — uprooted form: `SpineCrawlerUprooted` |
| Spore Crawler | `SporeCrawler` | WoL | Anti-air detector structure; can uproot and move — uprooted form: `SporeCrawlerUprooted` |
| Creep Tumor | `CreepTumor` | WoL | Spreads creep; placed by Queen (burrowed) |
| Creep Tumor (Burrowed) | `CreepTumorBurrowed` | WoL | Active spread state |
| Lurker Den | `LurkerDen` | LotV | Enables Lurker morph from Hydralisk |

> **Cost override pitfall — uprooted/burrowed variants:** Spine Crawler and Spore Crawler have separate uprooted CUnit entries (`SpineCrawlerUprooted`, `SporeCrawlerUprooted`). Most burrowed Zerg units also have a distinct CUnit catalog entry. If the variant's inherited cost is higher than the override on the primary unit, SC2 will charge the difference when transitioning. Always override both. If the variant catalog ID is not known, confirm it with the user before writing the override. See `sc2data-units-abilities` skill for the full pitfall table.

---
