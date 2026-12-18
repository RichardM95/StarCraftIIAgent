# Galaxy Code Organization & File Splitting

## Recommended File Include Order in main.galaxy

```galaxy
// 1. Third-party libraries (no dependencies)
include "scripts/Lib/Starcode"

// 2. Pure constants (no dependencies)
include "scripts/Enums"

// 3. Global state (depends on Enums for array sizes)
include "scripts/GlobalVariables"

// 4. Secret/config (if any)
include "scripts/secrets"

// 5. Forward declarations (depends on GlobalVariables for types)
include "scripts/Header"

// 6. Shared utilities (may depend on GlobalVariables)
include "scripts/Utilities"

// 7. Templates/data-only files
include "scripts/AchievementsTemplates"

// 8. Feature files alphabetical (depend on headers + globals)
include "scripts/Achievements"
include "scripts/Bank"
include "scripts/Enemy"

// 9. UI files — panels first, coordinator last
include "scripts/UI/UI-HeroPanel"
include "scripts/UI/UI-PlayerBoard"
include "scripts/UI/UI-Main"

// 10. Part files — individual parts first, coordinator last
include "scripts/PartTerran"
include "scripts/PartProtoss"
include "scripts/PartZerg"
include "scripts/Parts"

// 11. High-level systems that depend on parts
include "scripts/Hive"
include "scripts/HeroAbilities"
include "scripts/Player"
include "scripts/Collectibles"
include "scripts/HeroSelection"
include "scripts/Tutorial"

// 12. Debug and init last
include "scripts/Debug"
include "scripts/MapInit"
```

---

## static Variables for Trigger Parameters

When a trigger needs to pass data to its handler function (since trigger functions take no parameters), use `static` file-scope variables as a parameter register:

```galaxy
// In Utilities.galaxy
static int Utility_DelayedTextTagDestroyer_ParamTextTag;
static trigger Utility_DelayedTextTagDestroyer_Trigger;

void Utility_DelayedTextTagCreate(text inText, color inColor, point position, playergroup pg, fixed offset) {
    Utility_DelayedTextTagDestroyer_ParamTextTag = TextTagCreate(...);
    TriggerExecute(Utility_DelayedTextTagDestroyer_Trigger, false, false);
}

bool Utility_DelayedTextTagDestroyer(bool testCond, bool runActions) {
    int textTag = Utility_DelayedTextTagDestroyer_ParamTextTag;  // capture immediately
    Wait(3.5, c_timeGame);
    TextTagDestroy(textTag);
    return true;
}
```

Capture the static into a local variable at the top of the handler before any `Wait()` calls.

---

## Common Error: "Scri: Script load failed: Function not found"

If the SC2 editor or test map throws:

```
Scri: Script load failed: Function not found
```

and the function clearly exists in your `.galaxy` files, the most common cause is **file encoding**.

**Fix:** Save the offending `.galaxy` file as **UTF-8 without BOM** (not "UTF-8 with BOM").

In VS Code:
1. Open the file.
2. Click the encoding indicator in the bottom-right status bar (e.g. `UTF-8 with BOM`).
3. Select **"Save with Encoding"** -> choose **"UTF-8"** (no BOM).

The SC2 engine cannot parse files saved with a BOM (`EF BB BF`) prefix, which causes it to fail to locate any functions defined in that file, even if the code itself is correct.
