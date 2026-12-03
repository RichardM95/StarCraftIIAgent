# Editor handoff checklist

[中文](editor-handoff.md)
<!-- translation-source: wiki/guides/editor-handoff.md; sha256: ee528a1d5e5491fff41dfe0e30997046641c068c3279921b49ba76e3bb27f4fd -->
## Offline-first validation

Use this checklist for explicit native requests, required native saves, specific Editor acceptance, and steps still blocked after diagnosing and attempting an offline generator extension or requiring a native sample. Start with task-required offline generation, checks and runtime acceptance; native controller fallback is `agent-desktop` → `computer-use`. Record the target, attempted repair or missing evidence, and concrete reason before launch. Return to offline work after obtaining the required evidence. Choose evidence for routine GUI authoring, static checks and map runtime tests through the [offline workflow](offline-testing.en.md).

`Editor accepted` is an optional branch. An offline run may advance from `static validation passed` directly to scoped `packaged runtime passed`, without claiming Editor acceptance. Ledgers with `Validation Route: offline` require `Offline Validation` and runtime evidence; legacy ledgers default to `editor`.

## Open maps and mods

1. Locate `Support64\SC2Editor_x64.exe` under `paths.sc2_install_dir` in `agent-config.json`. Resolve a `.SC2Map` or `.SC2Mod` archive to its absolute file path. For a Components directory, use the absolute path to its `ComponentList.SC2Components` file. If the target file, descriptor, or editor executable is missing, report its path and stop the open operation.
2. Use the desktop tool discovery steps below to enumerate windows. Match the instance by PID and executable path. In a matching instance authorized for this task, choose **File → Open** and select the file from step 1. Follow the controller handoff below when a switch is needed.
3. When a fresh launch is needed, use `sc2_validate_open_editor` for a registered component map to keep map-shell preflight and session coordination. For other targets, check for session conflicts before using the command below. If preflight blocks launch or another session is busy, report the reason and preserve existing sessions and unsaved documents.
4. After launch or open, observe the target window and current document again and check for load errors. For documents with the same name, check the absolute path selected and this run's open record. Finish an open-only request at verified load. When authorized to save, check the destination and format, read back the affected components and verify after reopening. For trigger changes, inspect official generated scripts and audit affected string anchors.

`$desktopExe` and `$editorExe` are verified absolute executable paths, `$sc2Install` is the installation root, `$targetPath` is the file from step 1, and `$product` is the verified product identifier for that installation.

```powershell
& $desktopExe launch --no-attach --cwd $sc2Install --arg=-loadfile --arg $targetPath --arg=-product --arg SC2 --arg=-uid --arg $product $editorExe
```

### Discover the desktop controller

In the current Windows desktop session, run `Get-Command agent-desktop -CommandType Application -ErrorAction SilentlyContinue`. Use the verified executable path to run `--version`, `skills get desktop`, `skills get platform` and `list-windows --help`. Follow the installed version when enumerating windows. A personal skill can provide supplementary guidance.

### Desktop controller handoff

If `agent-desktop` is unavailable or cannot locate the window, verify focus or operate the required control, check whether the host provides `computer-use` and follow its instructions if available. For an existing window, reacquire the target document in the same authorized session and inspect the actions and dialogs already present. For a registered map that needs a fresh launch, follow step 3 and reacquire the new window. For other targets, use a verified Windows launcher for the same configured Editor and then open the explicit file in the verified window. Carry over launch preflight, session ownership and authorization. Verify input capability and the outcome of the action even when screenshots are available. Resolve a shared lock, occupied session or blocked preflight at its source. If both controllers are blocked, hand off the specific step, target path and required post-save readback.

### Local window inventory notes

A scheduled window inventory task is an optional machine setting. For an existing authorized task, verify its output belongs to this invocation and reacquire the window in the operating session. If desktop control is unavailable, hand off the exact open, save or readback step and the absolute target path.

## Lifecycle gates

After source changes and before playtesting, provide steps relevant to the change. Use exact [lifecycle gates](../implementation/testing-feedback-workflow.en.md): reported → root cause confirmed → source fixed → static validation passed → Editor accepted → packaged runtime passed. Static success cannot cross the Editor gate. The operator checks the right dependencies, warnings, compilation and Components save, and records scenario/results. State the highest actual gate, such as “static validation passed; awaiting Editor accepted”.

## Source and deployment mode

Read project.source_mode. in_place uses configured paths.mods_dir/primary_mod as the only source; no extra editable copy or deployment is needed. workspace_copy uses project.source_mod (workspace-relative or absolute); missing source stops writes. Preview tools/deploy-mod.py --dry-run, then deploy in the verified direction. Never copy the deployed version back over the editing source. Automatic deployment preserves primary_mod subdirectories; explicit --source deploys by folder name. Never find another same-name source when the configured one is missing.

## Galaxy changes

1. Save hand-written source; deploy only in workspace_copy after preview.
2. Open `<ModName>.SC2Mod` in the Editor and confirm the Custom Script block/include targets.
3. Compile and File → Save as Components. Let the Editor regenerate Lib*.galaxy; never paste code into generated libraries.

### Force a full recompile from the trigger tree

When a full native recompile is needed, use the verified desktop controller to confirm that the target document's trigger tree has focus, then select a trigger in the target library. Perform one action at a time and check its result.

1. Press `Ctrl+W` and verify that a temporary element appears in the tree.
2. Press `Ctrl+Z` and verify that the new element is gone.
3. Press `Ctrl+S` to save, then check the generated scripts as described in [Source-to-runtime verification](#source-to-runtime-verification).

If the window or selection changes, find the target again. If `Ctrl+W` creates no element, check the current context and menu command before proceeding.

## XML and GUI changes

Open the affected mod, inspect XML warnings, resolve Catalog type/ID problems and save as Components. For map Triggers changes, reopen the affected .SC2Map and save to regenerate MapScript.galaxy.

For maps, follow [Open maps and mods](#open-maps-and-mods) to select the Components descriptor in `paths.campaign_maps_dir/<Category>/<MapName>.SC2Map/`. Confirm Modules → Dependencies contains `<ModName>.SC2Mod`, and save. Never open Blizzard maps while the project mod is active as an external override.

## Run a map from the Editor

For an Editor-launched playtest, confirm that the target map is the active document and press `Ctrl+F9` for **Test Document**. To validate mod changes, run the target map that depends on the mod. Confirm that the game client loads the map, then run the test scenario. For routine map runtime checks, follow [Offline-first validation](#offline-first-validation).

## Source-to-runtime verification

For command-line loading, follow [Open maps and mods](#open-maps-and-mods). In an isolated B98370 mod experiment, the directory argument selected archive saving and an ordinary save replaced it with a failed MPQ. The explicit descriptor preserved the directory. Validate a new entry point on a complete independent copy first. Save As alone may also preserve stale generated libraries, so inspect the actual code as described below.

Before external edits close affected Editor documents and back up; reuse a still-valid confirmation of closure. When dependencies need regeneration, reload/compile/save them before the primary mod/map.

After saving inspect generated calls, global declarations, event registrations and initialization order read-only. Timestamps alone prove nothing. Old loops, missing actions or undeclared lv_ mean new source has not reached the tested runtime. Fix generation before stacking candidate repairs. Empty GUI Custom Script actions do not prove cleanup executes. See [archived evidence](../../docs/agents/retrospective.en.md).

Recheck changed Triggers references/structure after Editor normalization, then audit string anchors for the actual target/data locale; --fill is a separate write. Distinguish fresh starts, old saves, ordinary loads and victory transitions. A passing idle/display scenario covers only that scenario.

After playtests, extract logs with tools/extract-playtest-bugreport.py when authorized, triage with [feedback](../implementation/testing-feedback-workflow.en.md), and maintain the project ledger using the [template (Chinese original)](../implementation/bug-reports/latest.md) (English original).
