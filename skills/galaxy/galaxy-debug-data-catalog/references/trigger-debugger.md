# Galaxy Scripting – Debug, Data Table & Catalog

## Trigger Debugger

The Trigger Debugger is the primary runtime analysis tool for Galaxy scripts.

> **Full documentation:** [Trigger Debugger guide](https://s2editor-guides.readthedocs.io/New_Tutorials/03_Trigger_Editor/053_Trigger_Debugger/)

### Launching

| Method | How |
|---|---|
| In-game cheat | Type `trigdebug` in chat during a map test |
| Editor setting | File → Preferences → Test Document → Show Trigger Debugging Window |
| Galaxy code | `TriggerDebugWindowOpen(lv_player, true);` |
| Galaxy breakpoint | Add the keyword `Breakpoint;` in Galaxy code — debugger opens and jumps to that line when executed |

> The game must be in **Windowed** mode for the debug window to appear.

### Recommended initial config

Right-click the bottom subview → uncheck all "Show" options **except** `Show Errors` and `Show User Output`. This dramatically reduces performance overhead from the debugger.

### Key tabs

| Tab | Best used for |
|---|---|
| **Variables** | Browse all global variables and their current values at runtime. Sort by `Total Memory Size` to find memory hogs. Complex types (arrays, structs) show "Double Click to Expand". |
| **Triggers** | List of all triggers, with fire count, fail count, run count, average/total run time. Sort by `Total Time` to find background lag; sort by `Average Run Time` to find latency spikes. |
| **Threads** | All active `Wait`-based threads. Shows which `Wait` type (Real vs Game) each thread is currently blocked on. Right-click → View Script to jump to the function. |
| **Queue** | Triggers currently using `TriggerQueueEnter()`/`TriggerQueueExit()`. |
| **Trigger Profiling** | Detailed profiling of threaded triggers. Shows **Self-Only Time** (pure Galaxy ops, excluding sub-function call time) vs **Self+Children Time** (total including sub-calls). Enable `Show Natives` and `Show SubCalls` for full call-stack detail. |
| **Function Profiling** | Per-function call stats, run count, average/worst/total run time. |
| **Activity** | Visual graph of fired events (green), checked conditions (yellow), executed triggers (red) vs time. Useful for spotting latency spikes. |
| **Script Code** | Full source view with breakpoint support, locals inspection, callstack, and Watch list. |

### Setting breakpoints in Script Code tab

1. Right-click in the Script Code tab → **Add/Remove Breakpoint** on the desired line.
2. When execution hits the breakpoint, the game pauses and the debugger gains focus.
3. Use the dropdown menus in the subviews to switch between **Globals**, **Locals**, **Watch**, **Callstack**, or **Breakpoints** views.
4. The **Locals** view is the most useful — it shows every local variable and event parameter in the currently paused function.

### Profiling workflow (from Optimizing Code guide)

1. Run the map with the debugger open.
2. In **Triggers Tab**, sort by `Total Time` — this reveals which trigger causes the most cumulative lag.
3. In **Trigger Profiling Tab**, enable `Show Natives` and `Show SubCalls` — this exposes exactly which native functions inside the trigger are the hottest.
4. Optimize the inner-loop first: even a small improvement in a hot inner loop compounds multiplicatively.

> **Note:** Unit Custom Values are **not** tracked in the Variables Tab. If you use custom values for debugging, build your own debug UI.

---

## Data Table: Performance & Scope Guidelines

(Expanded from the [Data Tables guide](https://s2editor-guides.readthedocs.io/New_Tutorials/03_Trigger_Editor/041_Data_Tables/))

### Search time comparison

| Structure | Search Time | Notes |
|---|---|---|
| Array | Linear O(n) | Making it 10× bigger increases search time 10×. |
| Data Table | Constant O(1) | Search time does not grow with table size. |

Use arrays for small, typed, well-defined collections. Use Data Tables when the collection is large, dynamic, or mixed-type.

### Scope rules

| Scope | Created by | Lifetime | Access |
|---|---|---|---|
| Global (`c_dataTableScopeGlobal`) | Always exists | Entire game session | Accessible from any trigger |
| Local (`c_dataTableScopeLocal`) | First `DataTableSet*` call inside a trigger | Cleared when the trigger exits | Only the current trigger |

**Memory leak risk:** The Global data table is permanent. Entries added but never removed will accumulate. Always call `DataTableValueRemove(c_dataTableScopeGlobal, "key")` or `DataTableClear(c_dataTableScopeGlobal)` when data is no longer needed. Local tables are cleaned up automatically when their trigger finishes.

## Task routing refinement

Data Table state is session-only. Use the Bank workflow for cross-session persistence. Generic UserData field access belongs here; gameplay reward logic consumes those values in `galaxy-game-systems`.
