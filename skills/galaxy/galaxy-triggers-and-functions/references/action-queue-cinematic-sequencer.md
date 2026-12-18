# Galaxy Scripting – Triggers & Functions

## Action Queue / Cinematic Sequencer

The trigger queue serializes long-running cinematic triggers so they don't overlap.

```galaxy
// Enter the queue at the START of a cinematic trigger
TriggerQueueEnter();
// ... all cinematic steps ...
TriggerQueueExit();   // release queue at END

// Pause / resume the queue
TriggerQueuePause(true);   // block next trigger from starting
TriggerQueuePause(false);  // resume

// Discard pending items
TriggerQueueClear(c_triggerQueueRemove);

// Check if the queue is empty (useful in victory checks)
bool lv_empty = TriggerQueueIsEmpty();
```

---

## Scope / Visibility

```galaxy
// File-private (not callable from outside)
static bool HelperFunc() { return true; }

// Public (callable from any file that is compiled together)
bool PublicFunc() { return HelperFunc(); }
```

> Functions can be declared before they are defined (forward declarations).\
> As long as files are all included into `MapScript.galaxy`, you can call any function from any file without a local `include`.

---

## Multithreading / Async Execution

### How Galaxy "multithreading" works (time-slicing)

Galaxy does **not** have true parallel execution. The editor implements **cooperative multithreading** via time-slicing:

1. A threaded trigger/action-def runs normally until it hits a `Wait()`.
2. At `Wait()`, control returns to the parent thread (or the next pending event).
3. When the wait resolves, control returns to the suspended thread.

This "fakes" parallelism by rapidly switching linear control around `Wait()` boundaries. It is **not** faster than sequential code — in fact, threaded code runs slower due to the overhead of managing thread state.

> **Source:** [Multithreading With Action Definitions](https://s2editor-guides.readthedocs.io/New_Tutorials/03_Trigger_Editor/057_Multithreading_with_Action_Definitions/)

### TriggerExecute — fire a trigger in its own thread

```galaxy
// Run trigger NOW in the SAME thread (blocks until done)
TriggerExecute(myTrigger, false, false);

// Run trigger in its OWN thread (returns immediately; trigger runs concurrently)
TriggerExecute(myTrigger, false, true);   // third arg = separate thread
```

The static-param pattern (see the Async section above) is the correct way to pass parameters into a trigger-based async function.

### Auto-generated implementation of threaded action definitions

When the GUI editor creates a threaded action definition, it generates:

```galaxy
// 1. Global parameter registers (one per action-def parameter)
int auto_gf_MyActionDef_lp_param;

// 2. Global trigger variable (created once, reused)
trigger auto_gf_MyActionDef_Trigger = null;

// 3. The trigger function body — captures params into locals BEFORE any Wait
bool auto_gf_MyActionDef_TriggerFunc(bool testConds, bool runActions) {
    int lp_param = auto_gf_MyActionDef_lp_param; // capture to local immediately
    Wait(5.0, c_timeGame);
    // use lp_param here safely
    return true;
}

// 4. Wrapper called at each invocation — copies args into global registers, fires trigger
void gf_MyActionDef(int lp_param) {
    auto_gf_MyActionDef_lp_param = lp_param;       // write to global register
    if (auto_gf_MyActionDef_Trigger == null) {
        auto_gf_MyActionDef_Trigger = TriggerCreate("auto_gf_MyActionDef_TriggerFunc");
    }
    TriggerExecute(auto_gf_MyActionDef_Trigger, false, true); // run in new thread
}
```

**Key rule:** Capture the global parameter register into a local variable **at the very first line** of the thread function, before any `Wait()`. Otherwise a new call can overwrite the global before the thread reads it.

### Performance notes

- Multithreaded action definitions run noticeably slower than non-threaded equivalents.
- Use threading only when you genuinely need concurrent `Wait()`-based timelines (e.g., five marines each on a 5-second lifecycle running in parallel).
- For one-off delays, a `Timer`-based trigger is usually simpler and cheaper.

## Task routing refinement

Use this page for trigger/function mechanics and confirmed API references. New trigger authoring is routed through `sc2-map-triggers` for editable GUI events, conditions and actions; existing Galaxy diagnostics retain the actual initialization order.
