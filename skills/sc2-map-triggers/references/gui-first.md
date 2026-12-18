# GUI-first conversion and audit

Classify the intended use of each change before choosing a tool. For production maps and mods, including candidates, first [check Data Editor coverage](../../sc2-catalog-xml/SKILL.md#implementation-choice). Use editable GUI for every remaining trigger. For a dedicated test map, see [Test maps](#test-maps).

1. Read the selected component's GUI context. Reuse existing actions, functions, variables and presets when their ownership, type and lifetime match.
2. Bind native events, conditions, actions and expressions by active Library/Type/Id. Inspect matching saved examples.
3. Factor repeated or complex logic into editable GUI actions, functions or presets with explicit parameters.
4. When the authoring schema lacks a shape, use the structured writer or [editable XML](xml-and-wiring.md) in an isolated candidate. Bind each call and parameter independently.
5. For tool gaps inspect coverage, extend the relevant writer or generator against a saved example, add a regression and retry. Preserve any stricter workflow rule.
6. If GUI cannot express a required operation, document the gap and attempted alternatives. Complete independent work. Do not ship new or rewritten Custom Script, script expressions, hidden script calls or standalone Galaxy. A tool accepting a reason cannot waive the production rule.

## Test maps

An isolated `.SC2Map` created solely for tests may use Custom Script directly without a separate request or a failed GUI attempt. Examples include setup, simulation, comparison with a baseline, instrumentation and assertions. Respect a request for a script-free test. Follow [Galaxy source rules](../../sc2-galaxy-scripting/SKILL.md) and keep generated files read-only.

- Classify by destination. A test-only copy may host a scripted driver alongside unchanged production GUI. A temporary path, test run or filename never exempts a production candidate, mod or shared dependency.
- Keep the driver separate from the behavior under test. Exercise the actual Catalog or GUI entry point. A scripted substitute proves only the substitute. When a prototype becomes a deliverable, implement it in data or GUI and test that version.
- Audit the test map separately. When using `prefer`, give the test purpose and isolation scope in `gui_reason`. Before merging, select only production changes from the clean candidate. Exclude test actions, includes, variables, resources and dependencies. Compare against the original production baseline without a script exemption and run `pure` on the delivered owners. Preserve unrelated legacy scripts.
- Compare the tested nodes and references with the clean delivery. Recheck affected paths if removing the driver changes behavior or dependencies. Record the test inputs, actual observations and outstanding coverage using the [validation skill](../../sc2-tools-validation/SKILL.md#target-selection-and-evidence).

## Conversion patterns

| Source | Editable representation |
|---|---|
| if / else | Ordered condition branches with original boolean grouping |
| while | Loop with the same guard and increment timing |
| continue / break | Continue or stop the current loop, preserving increments before skips |
| return | Return a value or skip remaining actions in the original caller |
| Arrays and locals | Typed GUI variables and array indices with original bounds and scope |
| Dynamic strings | Combine strings with explicit conversions, retaining exact data keys |
| Unit iteration | Unit group and index loop, preserving direction when removing units |
| Data tables | Typed native read, write, existence and removal actions with original scope |
| Repeated logic | Shared GUI action or function, passing per-call state explicitly |
| Periodic dispatch | Keep the original event and invoke synchronous actions in order |

Keep IDs, identifiers, public signatures, initialization order, event creation and registration, waits and thread boundaries. Returning from a helper does not exit its caller. Keep caller exits in place or propagate an explicit result. Move locals only when all uses move together. Preserve unrelated scripts. Group new definitions by existing responsibility and localize functions, parameters, variables, presets, grammar and hints in TriggerStrings. Keep player text in GameStrings.

Generate a fresh comparison baseline from current Triggers. Compare the actual candidate's generated control flow, registration and affected success, skip, early exit and cleanup paths. Run the [script audit](../../../wiki/guides/trigger-author.md#gui-脚本审计) even for direct XML edits. Review script owners and layout warnings. Use dependency validation and offline generation in addition to the audit.
