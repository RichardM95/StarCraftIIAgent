# Galaxy Scripting – AI & Tech Tree

## Tech Tree – Unit Counts

```galaxy
// How many of a unit type does player have?
int lv_count = TechTreeUnitCount(lv_player, "Marine", c_techCountBoth);

// Count constants
c_techCountAny   // counting training + alive
c_techCountBoth  // both alive and in training
c_techCountMade  // how many have ever been trained
c_techCountLost  // how many have been killed
```

---

## Tech Tree – Restrictions

```galaxy
// Stop a player from training/building something
TechTreeRestrictionsEnable(lv_player, "Banshee", true);  // restrict
TechTreeRestrictionsEnable(lv_player, "Banshee", false); // allow

// Check if restricted
bool lv_restr = TechTreeRestrictionsEnabled(lv_player, "Banshee");

// Requirements (prerequisite check)
TechTreeRequirementsEnable(lv_player, false); // disable all requirements checks
```

---

## Tech Tree – Production

```galaxy
// Set production cap (max simultaneous training of a type)
TechTreeProductionCapSet(lv_player, "Marine", 5);

// Reset
TechTreeProductionCapSet(lv_player, "Marine", c_techTreeProductionCapUnlimited);
```

---

## Wave Upgrade Pattern

Apply upgrades per wave to scale enemy difficulty. Track waves with a counter and apply upgrade levels on each wave transition:

```galaxy
void AddUpgradeForWave(int lp_player, string lp_upgrade) {
    TechTreeUpgradeAddLevel(lp_player, lp_upgrade, 1);
}

void RemoveUpgradeForWave(int lp_player, string lp_upgrade) {
    TechTreeUpgradeAddLevel(lp_player, lp_upgrade, -1);
}

// Called at start of each new wave:
void ApplyWaveUpgrades(int lp_waveNumber, int lp_enemyPlayer) {
    if (lp_waveNumber == 3) {
        AddUpgradeForWave(lp_enemyPlayer, "InflictedDamageIncrease");
    }
    if (lp_waveNumber == 5) {
        AddUpgradeForWave(lp_enemyPlayer, "ArmorIncrease");
    }
}
```

---
