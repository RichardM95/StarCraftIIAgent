# Galaxy Code Organization & File Splitting

## UI Subdirectory Pattern

Each UI panel gets its own file. A coordinator file (`UI-Main.galaxy`) initializes all of them:

```galaxy
// scripts/UI/UI-Main.galaxy
void SSFCustomUI_Init() {
    gv_UI_MasterFrame = DialogControlHookupStandard(c_triggerControlTypePanel, "UIContainer/...");
    StatsInterface_Init();
    Votekick_Init();
    Options_Init();
    HeroPanel_Init();
    PlayerBoard_Init();
    // ...
}
```

In `main.galaxy`, include individual UI files **before** `UI-Main.galaxy`:

```galaxy
include "scripts/UI/UI-HeroPanel"
include "scripts/UI/UI-PlayerBoard"
include "scripts/UI/UI-Options"
// ... all panels first ...
include "scripts/UI/UI-Main"     // coordinator last, so it can call the others
```

---

## Parts Pattern — Per-Content Modularity

When content is split by campaign mission / chapter / faction, use a coordinator + per-part files:

```galaxy
// In main.galaxy — include individual parts BEFORE coordinator
include "scripts/PartTerran"
include "scripts/PartProtoss"
include "scripts/PartZerg"
include "scripts/Parts"        // coordinator included last
```

Each `Part*.galaxy` owns its content and exposes a `TriggerCreate()` function:

```galaxy
// PartTerran.galaxy
void PartTerran_AreaJunker_Second_Open() { ... }
void PartTerran_TriggerCreate() {
    TriggerAddEventXxx(TriggerCreate("PartTerran_SomeHandler"), ...);
}
```

`Parts.galaxy` coordinates between parts (handles part transitions, shared state):

```galaxy
// Parts.galaxy
static const int observer_AmountWaypoints = 11;
static point[observer_AmountWaypoints] observer_Waypoints;

void Part_InitVariables() { ... }
void Part_PartFinished() {
    PartTerran_TriggerCreate();   // calls into part files
}
```

---

## Lib Subdirectory — Third-Party Code

Put external/library code in `scripts/Lib/`:

```galaxy
include "scripts/Lib/Starcode"    // third-party utility library
```

This keeps library code clearly separated from your own code.

---

## Function Naming Convention

All functions follow a `SystemName_ActionName` pattern:
- `MapInit_ActivePlayers()` — belongs to MapInit system
- `Bank_Save_RequestSave(int playerID)` — belongs to Bank system, Save subsystem
- `PlayerBoard_UpdatePlayer(int playerID)` — belongs to PlayerBoard UI
- `Utility_IsNumber(string input)` — belongs to Utilities
- `PartTerran_AreaJunker_Second_Open()` — Part + Area + Action

This makes it immediately obvious which file a function lives in.

---
