# Galaxy Scripting – Language Fundamentals

## Key References

| Resource | URL |
|---|---|
| **SC2-IngameDevTools (community example)** | https://github.com/abrahamYG/SC2-IngameDevTools/tree/main/DevToolsIngame.SC2Mod/Script |
| Native function reference | https://mapster.talv.space/galaxy/reference |
| GalaxyScript guide (when/how to use script vs GUI) | https://s2editor-guides.readthedocs.io/New_Tutorials/03_Trigger_Editor/058_GalaxyScript/ |
| SC2Mapster Galaxy reference | https://sc2mapster.github.io/mkdocs/galaxy/ |
| Galaxy syntax definition | https://github.com/Talv/vscode-sc2-galaxy/blob/master/syntaxes/galaxy.json |
| GalaxyScript beginner guide | https://s2editor-guides.readthedocs.io/New_Tutorials/03_Trigger_Editor/058_GalaxyScript/ |
| Multithreading guide | https://s2editor-guides.readthedocs.io/New_Tutorials/03_Trigger_Editor/057_Multithreading_with_Action_Definitions/ |
| SSF codebase (secondary style reference) | https://github.com/Cristall/SC2-SwarmSpecialForces/tree/main/SwarmSpecialForces.SC2Map/scripts |
| Alcyone Frontlines codebase (secondary reference) | https://github.com/KimPlaybit/Alcyone_Frontlines/tree/master/ProximaFrontlines.SC2Mod/scripts |
| NativeLib helper functions | `TriggerLibs/NativeLib.galaxy` (installed with SC2 editor and the sc2galaxy VS Code extension) |
| SC2Mapster wiki | https://sc2mapster.wiki.gg/ |
| Language Overview (wiki) | https://sc2mapster.wiki.gg/wiki/Language_Overview |
| Types reference (wiki) | https://sc2mapster.wiki.gg/wiki/Types |

---

---

## File Structure & Includes

Code is split across multiple `.galaxy` files using `include`. The following standalone-project example uses an Editor-generated `MapScript.galaxy` bootstrap and a `scripts/main.galaxy` coordinator; inspect the actual target chain before adopting this layout:

> **⚠️ Auto-Generated Files — NEVER write code in these:**
> - `MapScript.galaxy` — rebuilt by the editor on every save.
> - `LibHASH.galaxy` (e.g. `Lib5A1C9904.galaxy`) — the editor-generated library wrapper for an `.SC2Mod`; it wraps calls into `scripts/` via `include`.
> - `LibHASH_h.galaxy` — the auto-generated library header.
>
> Follow [implementation routing](../../../sc2-project-entry/SKILL.md#task-routing). Use Catalog data where reliable and GUI for the remaining logic. Reserve Custom Script for [isolated test maps](../../../sc2-map-triggers/references/gui-first.md#test-maps). Confirm the hand-authored entry in the target Triggers. Generated files remain read-only.

```galaxy
// MapScript.galaxy (editor-managed — do not add logic here)
include "TriggerLibs/NativeLib"
include "TriggerLibs/LibertyLib"
void InitLibs() { libNtve_InitLib(); libLbty_InitLib(); }
include "scripts/main"
void InitCustomScript() { main(); }
void InitMap() { InitLibs(); InitCustomScript(); }
```

```galaxy
// scripts/main.galaxy — coordinator, lists all includes and defines main()
include "scripts/Enums"
include "scripts/GlobalVariables"
include "scripts/Header"
include "scripts/Utilities"
// ... all other files ...
include "scripts/MapInit"

void main() {
    TriggerAddEventMapInit(TriggerCreate("MapInit_Main"));
}
```

- Paths in `include` are **relative to the map root**, no `.galaxy` extension.
- Order matters: a file can only use types/functions declared in earlier includes.
- `Header.galaxy` holds forward declarations so files can call functions defined later in the include chain.
- See `galaxy-code-organization` skill for the full file-splitting pattern.

### Campaign map pattern (WoL / HotS / LotV story missions)
Campaign maps include three engine libraries — NativeLib + LibertyLib + CampaignLib:
```galaxy
include "TriggerLibs/NativeLib"
include "TriggerLibs/LibertyLib"
include "TriggerLibs/CampaignLib"

void InitLibs() {
    libNtve_InitLib();
    libLbty_InitLib();
    libCamp_InitLib();
}
```
This gives access to `libNtve_*` (native helpers), `libLbty_*` (Liberty/WoL helpers), and `libCamp_*` (campaign-specific API: transmissions, objectives, story state, drop pods, etc.).

### Library mod pattern (alternate)
When working inside an `.SC2Mod` library, files use a split header/impl pattern with a hash prefix:
```galaxy
include "TriggerLibs/NativeLib"
include "LibXXXXXXXX_h"  // header: structs, globals, forward decls (replace XXXXXXXX with your mod's hash)
```

### Test map / simple map pattern (alternate)
Some small maps use a no-path include with just the library name:
```galaxy
include "LibHASH"   // no path, no extension — editor resolves from linked dependencies
```

---
