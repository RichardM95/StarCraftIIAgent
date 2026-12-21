---
name: sc2-map-triggers
description: Read, create and modify editable SC2 GUI events, conditions, actions, variables and mission objectives, including existing regions and map-to-mod calls. Use for mission behavior and GUI organization. 用于可编辑 GUI 触发器、事件条件动作、变量、任务目标与地图调用模组动作。
---

# SC2 GUI triggers

For cross-file GUI references or a static call chain, use [sc2-graph](../sc2-graph/SKILL.md) to locate candidates. Verify editable nodes in trigger context before authoring.

Check [Catalog coverage](../sc2-catalog-xml/SKILL.md#implementation-choice) first. Keep reliable data effects in the Data Editor and explain the remaining need for triggers. Production maps, mods and their candidates require editable GUI. [Isolated test maps](references/gui-first.md#test-maps) may use Custom Script directly.

For every implementation, repair or conversion use [GUI-first conversion and audit](references/gui-first.md). Inspect existing definitions before creating nodes. Keep additions in the existing business groups and localize their editor names. Review `gui_audit` for both author and write. Use `gui_mode="pure"` when the entire target must be script-free.

## Daily workflow

Read [Galaxy validation](../../wiki/guides/trigger-pipeline.md) on the current build. Use GUI locations from compiler diagnostics to inspect editable nodes. Preserve the distinction between compile-only prototypes and the packaged entry.

For duplicate Element IDs, preview `python tools/sc2.py trigger-ids PATH --id HEX`. Select `--library` for cross-library matches. Only export to a fresh standalone candidate with `--apply --output FILE`. Check the whole candidate with `check --rule trigger.ids --target FILE`, then validate the independent Components copy. Same-type ambiguity needs evidence about the intended owner.

The explicit map or mod is the target. Follow the project entry's task routing, then open that target through the shared CLI/MCP. Query-only work uses a read-only project. Choose its actual configured editing source for authorized changes.

For routine GUI authoring, build and preview changes with the offline candidate pipeline. Follow [offline testing](../../wiki/guides/offline-testing.md#何时使用编辑器) to route an explicit native request or diagnose whether a generation failure needs an Editor handoff.

When editing a trigger's name, grammar, hint, player message or dialogue, check the consuming field and the [localization table rules](../../wiki/implementation/localization.md#choose-the-file-by-use).
Write GUI text arguments keyed by `Param/Value/...` to `GameStrings.txt`.
Write `ParamDef/Name/...` and other Trigger Editor labels to `TriggerStrings.txt`.

1. Read `sc2_trigger_context` with project_id and a bounded selection or query. Confirm the category, parent, role, execution order, active definitions, resources and fingerprint. Read existing initialization before adding another entry.
2. For queries, answer from that context. For new functionality, describe events, conditions, ordered actions and declarations using `sc2_trigger_author`. For modifications, select exact existing nodes and use insert, replace, replace_branch, reorder, move or delete.
3. Bind definitions, slots and presets by `Library/Type/Id`. Bind the actual named region uniquely. Use request-local names for new nodes. Preset declarations resolve `TypeElement` to the exact Preset's `BaseType`.
   For each touched call tree, check parent references to mutable `FunctionCall` and `Param` instances. Clone the nested instances for a second use, keeping shared definitions intact. Trace orphan warnings back to their intended parent, including disabled branches, before reconnecting or removing anything. Confirm group placement and localized labels. Compare the regenerated arguments, boolean operators and action order with the baseline. An Editor cleanup warning requires checking what survived the save. See [XML wiring](references/xml-and-wiring.md#parameter--subfunctiontype-caveats).

4. Preview the behavior differences and impacts. Verify positive and negative cases, scope and ID preservation. Candidate mode validates the actual bytes in isolation through GUI references, offline generation and SC2Compiler static checks. Review candidate_fingerprint, then use the existing changes transaction to apply or roll back. Refresh context after source, resource or dependency changes.
5. Record `static validation passed`, `Editor accepted` and `packaged runtime passed` only with their corresponding artifact and observations. Use the supplied target and locale for anchor restoration after capturing raw Editor differences.

The [behavior authoring contract](../../wiki/guides/trigger-author.md) owns the versioned spec, examples, edits and diagnostics. The [shared tools guide](../../wiki/guides/shared-tools.md) owns CLI invocation and state. Use current tool schemas for arguments.

## Resources and mixed tasks

For existing regions or placed units, inspect and bind them before planning changes. A missing or ambiguous region reports the requested name, target and actual candidates. Whole-map defaults are appropriate only when requested.

When terrain work moves a spawn point or creates or moves a region/object, continue on the handed-off working copy. Read fresh trigger context there and rebind its actual IDs. For [first-entry events](references/map-adaptation.md#check-first-entry-after-placement-changes), check spawn position, region and trigger timing together. For optional objective design, physical rescue interactions and category organization, read [map adaptation](references/map-adaptation.md).

## Definitions and extensions

Context supplies available libraries and definition details. Use the [dependency query workflow](../../wiki/reference/trigger-knowledge.md) and its libraries/find/show/examples tools for additional lookup. Missing active dependencies block writing. Define exported GUI actions in the mod and call them through GUI actions in production maps.

Check the low-level `sc2_trigger_write` contract when authoring lacks a required shape. Read [XML and wiring](references/xml-and-wiring.md) for that work. Preserve unknown source and independent call/parameter instances. Generated MapScript.galaxy and Lib*.galaxy are read-only build evidence. Diagnose and repair generator gaps. If still blocked, report the unsupported operation. Use [Galaxy guidance](../sc2-galaxy-scripting/SKILL.md) for diagnosis or test-map scripting.

For speech, Conversation data, dialogs and cinematics, load [reviewed dialogue mechanisms](../../wiki/reference/trigger-dialogue-examples.md). Battle-wave conversion uses sc2-attack-wave-scaling. Examples and historical library IDs require rebinding to the actual target.

## Offline-first routing

Follow [offline testing](../../wiki/guides/offline-testing.md) before Editor handoff. Prefer `sc2_validate_run_test` for map runtime tests; ordinary static checks launch no application. Editor acceptance is optional and requires its own observed evidence.
