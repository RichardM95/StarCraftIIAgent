# Galaxy Scripting – Game Systems

## Death & Revive System

### Hero unit revive (`UnitRevive`)

`UnitRevive` only works on `CUnitHero` type units. It preserves XP and level and revives the unit in place.

```galaxy
void HeroRevive_Init() {
    trigger lv_t = TriggerCreate("HeroRevive_Handler");
    TriggerAddEventUnitDied(lv_t, null);
}

bool HeroRevive_Handler(bool testConds, bool runActions) {
    unit lv_dead = EventUnit();  // capture BEFORE any Wait

    if (!UnitIsHero(lv_dead)) { return true; }

    Wait(10.0, c_timeGame);

    UnitRevive(lv_dead);  // revives in place; XP and level preserved
    return true;
}
```

### Regular unit respawn (`UnitCreate`)

For non-hero units, capture all needed state before `Wait`, then recreate:

```galaxy
bool UnitRespawn_Handler(bool testConds, bool runActions) {
    unit   lv_dead   = EventUnit();            // capture BEFORE Wait
    string lv_type   = UnitGetType(lv_dead);
    int    lv_player = UnitGetOwner(lv_dead);
    point  lv_pos    = UnitGetPosition(lv_dead);
    fixed  lv_face   = UnitGetFacing(lv_dead);

    Wait(10.0, c_timeGame);

    UnitCreate(1, lv_type, c_unitCreateIgnorePlacement,
        lv_player, lv_pos, lv_face);
    return true;
}
```

> **Always capture `EventUnit()` and all derived state as the very first actions, before any `Wait`.** After a `Wait` the trigger event context may have been reused by a later death event.

---

## Game Attributes (Mode Detection)

```galaxy
// Read lobby options (set at game creation)
string lv_attr = GameAttributeGameValue("attrId");
// Example:
bool isHardMode = (GameAttributeGameValue("Difficulty") == "Hard");
```

---

## Game Time

```galaxy
fixed lv_elapsed  = GameGetMissionTime();   // seconds since map start
fixed lv_timeGame = TimerGetElapsed(lv_timer);

// Async delay in a trigger function
Wait(5.0, c_timeGame);     // 5 game seconds
Wait(1.0, c_timeReal);     // 1 real second
```

## Task routing refinement

This skill consumes already selected lobby modes and UserData configuration. Read lobby attributes through `galaxy-players-and-alliances` and generic UserData through `galaxy-debug-data-catalog`. AI decisions about targets or production belong to `galaxy-ai-and-techtree`.
