# Development conversation examples

[中文](development-conversations.md)

These 36 scenarios cover units, presentation, triggers, dialogue, persistence and validation. Select a project through the [initialization guide](project-initialization.en.md) first; read-only research can use an explicit target without selecting a project. Replace `<...>` with actual inputs. Names and values are examples.

Usually, send only the request in the code block. The agent should read the [workspace rules](../../AGENTS.en.md) and [entry skill](../../skills/sc2-project-entry/SKILL.md), retrieve facts already in configuration/source, then perform the listed checks and delivery. State when you want design only or read-only investigation. These are request templates, not completed acceptance evidence.

If you do not know an object ID, provide its in-game name and target path so the agent can find candidates for confirmation. Replace example names, IDs, values and rectangle coordinates with actual inputs. Once initialization is complete and the target is unambiguous, “the current project” is enough. The [README request template](../../README.en.md#common-request-examples) explains read-only investigation, previews and actual changes.

For terrain, migration, MCP and model collaboration, see [skill conversations](skill-conversations.en.md) and [terrain conversations](terrain-conversations.en.md).

<a id="saved-map-examples"></a>

## Working with a saved map

These four turns can be used together. First provide the latest saved Components map path; replace example behavior IDs, region names and coordinates with actual inputs. Copy only the request. The agent performs the checks below it.

### Query behavior references after saving

```text
I saved <map-path>, changing <old-behavior-id> to <new-behavior-id>.
Show who still uses each behavior. Read-only this time.
```

Expected reply: List direct users, source fields and missing dependencies for each behavior. Expand the query only when downstream impact is needed.

Verification: Query both Behavior IDs with `direct`; use `full` for downstream impact.

`sc2_catalog_references(project_id,catalog_type,object_id,mode)` <!-- example: saved-map-1 -->

### Preview a one-time evacuation objective

```text
In this map, complete the evacuation objective only when player 1 first enters the existing EvacZone.
Show the proposed changes without writing them.
```

Expected reply: Confirm the unique region and saved objective handle, then show the conditions and completion logic. Other players leave the objective active. On player 1's first qualifying entry, set the completion flag before completing the objective.

Verification: Use `preview`. Test player 2, player 1, then re-entry for completion counts of 0, 1, 1.

`sc2_trigger_context(project_id)` `sc2_trigger_author(project_id,spec,mode)` <!-- example: saved-map-2 -->

### Add a missing region

```text
If EvacZone does not exist, create it at <rectangle-coordinates> and wire the same logic.
Use <working-copy-path>. Show the region placement and plan first.
```

Expected reply: Verify the working copy and coordinates, then show the plan. After an authorized write, bind the entry event to the assigned region ID and return the copy path, region ID and candidate ID.

Verification: Create the rectangle with the terrain plan's `regions` operation, `add` mode and `rect` shape. Check copy registration, coordinates and the assigned ID. Reread the same copy after the edit and use its fresh fingerprint in `candidate` mode.

`sc2_trigger_context(project_id)` `sc2_trigger_author(project_id,spec,mode)` <!-- example: saved-map-3 -->

### Continue after a disconnected apply

```text
The connection dropped while applying candidate <candidate-id>, and I saved the map again in the Editor.
Check whether the previous operation completed before telling me how to continue.
```

Expected reply: Check whether the change landed. If applied, return its original transaction state and commit ID for rollback. If still pending against changed input, reread and show a fresh preview. This commit ID identifies a tool transaction, not a Git commit.

Verification: Find `application.change_id` and `application.state` using the original candidate ID, then inspect that change. Report an existing rollback as such.

`sc2_changes_inspect(project_id,change_id)` <!-- example: saved-map-4 -->

### Author and test a one-time evacuation offline

> **User**: Add a one-time evacuation for Player 1 to `<working-copy-path>`. Show me the diff first.
>
> **Agent**: Bind the region and objective handle. Check GUI references, offline Galaxy generation and static compilation on the isolated candidate. Show one positive case and two negative cases.
>
> **User**: Apply the approved diff to this copy and test Player 2, Player 1 and Player 1 re-entering.
>
> **Agent**: Apply the verified candidate, then package and run this copy offline. Check that the completion counts are 0, 1 and 1 using this run's Bank or assertions. With runtime evidence, report scoped `packaged runtime passed` for the evacuation scenario.

`sc2_trigger_author(project_id,spec,mode)` `sc2_validate_run_test(project_id,installation)`

### Extend the generator first; save natively when still blocked

> **User**: Adjust this existing GUI trigger in `<working-copy-path>`, preserve the existing behavior and save it.
>
> **Agent**: Locate the file, node and active definition, then attempt to extend the offline generator with a regression. If successful, regenerate, check and complete the required runtime acceptance offline. In this example, a native-save sample is missing: identify that evidence gap and the trigger requiring a save, verify the copy's path and existing save authorization, then enter the Editor branch.
>
> **User**: You may edit and save this Components copy in the Editor.
>
> **Agent**: Try `agent-desktop` first, then `computer-use` on the same authorized window if needed. Save, reopen from the original path and inspect components, event registration and official Galaxy. Use the sample to extend the generator and revalidate the offline workflow. Report `Editor accepted` for supported native-save evidence and report runtime results separately from actual observations.

### Continue with the fallback desktop controller

> **User**: `agent-desktop` can see the target map, but the save dialog is inoperable. Finish this save.
>
> **Agent**: Use `computer-use` to reacquire the same authorized Editor window. Verify the active document, dialog, destination and format before continuing. Read back the saved components and verify after reopening. If both controllers are blocked, hand off the specific control and save path.

### Resume the same probe after a launch block

> **User**: The offline archive was built, but launch says an Editor session is busy.
>
> **Agent**: Check the launch phase, busy reason and `resume_available`. Preserve the existing session and record the archive hash and probe ID.
>
> **User**: The blocking session has ended. Continue the test.
>
> **Agent**: Resume launch with the original `probe_id`. Read this run's result and report the observed scope. If the source fingerprint changed, build a new matching artifact.

`sc2_probe_run(probe_id,installation)` `sc2_probe_result(probe_id)`

## A. Units, effective values and abilities

### 1. Read a unit chain

```text
Investigate health, armor, weapons, abilities and production for Unit:<unit-id>. Read-only; do not change files.
```

Agent checks and delivery: Show local overrides, parent and active providers, including upgrade/behavior influences. Read-only. Return effective values/provenance, not reference assumptions.

### 2. Base health

```text
Set unupgraded base health of Unit:<unit-id> to 120, preserving upgrades and behaviors. Do not deploy yet.
```

Agent checks and delivery: Edit actual source, preserve upgrades/behaviors, run relevant checks; no deployment. Report before/after and scope.

### 3. Display mismatch

```text
Unit:<unit-id> has 120 health in the Editor but 150 in game. Find the cause and repair it.
```

Agent checks and delivery: Inspect `Unit:<unit-id>`, parent, upgrades, behaviors, triggers and loaded version. Confirm cause before repairing. Do not counteract an unknown cause with another override.

### 4. New unit variant

```text
Create a project-specific variant of Unit:<base-unit-id>, named <display-name>, costing <resource-cost>, trained by <building-id>.
```

Agent checks and delivery: Reuse assets, check training/card/Actor/text, follow actual project ID conventions. Deliver full production/presentation wiring.

### 5. Blink variant

```text
Add a separate Blink variant to Unit:<unit-id>, cooldown 10 seconds, named “Shadow Blink”. Keep the original.
```

Agent checks and delivery: Keep the original, inspect buttons/requirements/card/Actor and actual project string keys. Names follow the actual data locale; no assumed old prefixes.

### 6. Area damage

```text
Implement radius <radius>, damage <value>, filtering <factions-and-unit-types>.
```

Agent checks and delivery: Query existing ability/effect/search/Actor precedents and reuse active definitions. Explain the actual cast/effect/filter/visual chain and validate XML.

### 7. Temporary buff

```text
Buff <unit-id> for <duration-in-seconds>, changing <attributes-and-values>.
```

Agent checks and delivery: Check stack/refresh/removal and field shapes; provide repeat/early-removal game tests. Deliver lifecycle/scope.

### 8. Validator

```text
Allow <ability-id> only under <specific-condition>.
```

Agent checks and delivery: Check existing dependency validators and field shapes, then implement and validate references. Distinguish cast-entry restrictions from effect validation.

### 9. Upgrade

```text
Add <upgrade-name>, unlocked by <prerequisite-tech>, affecting <units-and-attributes>.
```

Agent checks and delivery: Check Requirement, research ability/button/entry and duplicate unlocks; preserve existing upgrades. Deliver independent IDs and checks.

## B. Actors, command cards and developer strings

### 10. Missing visuals

```text
<weapon-or-ability-id> deals damage but has no projectile/hit effect.
```

Agent checks and delivery: Trace effects, Actor events, models, attachments and creation/destruction; repair from evidence. A disconnected model alone is insufficient.

### 11. Asset replacement

```text
Use existing <model-or-sound-asset> for <object-id> without gameplay changes.
```

Agent checks and delivery: Check path/bindings/animation/audio events; report absent assets. Give birth/attack/death checks.

### 12. Command-card collision

```text
A new button on <unit-id> replaced <button>.
```

Agent checks and delivery: Inspect effective slots, Command indexes and Requirements; preserve positions unless a layout choice is needed. Report cause, final slots and ability binding.

### 13. Text surface

```text
Change <object-id>'s <selection-panel-name / command-card-button-text / tooltip / world-hover-text> in <data-locale>.
```

Agent checks and delivery: Identify field/key first. Do not confuse Editor names with player text or expand into whole-project translation.

### 14. Restore anchors

```text
After the Editor save, some player text shows keys. Restore missing anchors for <data-locale>, preserving existing text.
```

Agent checks and delivery: Inspect `<data-locale>` GameStrings/ObjectStrings, restore missing anchors and check encoding/references; preserve existing text. Never infer missing prose from object names.

## C. Initialization, objectives, timers and attack waves

### 15. Initialization

```text
Call the mod's exported GUI init action from <map.SC2Map>.
```

Agent checks and delivery: Check actual dependencies, Library and existing order; prevent repeats. Edit Triggers only; inspect generated Galaxy read-only. Deliver loading/wiring evidence.

### 16. Objective

```text
Complete ‘<objective-text>’ after destroying <three-building-or-unit-objects>.
```

Agent checks and delivery: Save a dedicated objective handle and count only specified objects; check initial state and duplicate deaths. Never complete another LastCreated objective.

### 17. Victory/defeat

```text
Lose when <base-object> is destroyed and win on <condition>.
```

Agent checks and delivery: Connect existing settlement/progress actions through GUI. Test both paths without bypassing campaign saves.

### 18. Region filter

```text
Trigger once when player <player-number>'s <hero-or-unit-type> enters <existing-region>.
```

Agent checks and delivery: Check real objects and state. Request missing Editor regions; test wrong players/units and reentry.

### 19. Countdown

```text
Show a two-minute timer at mission start, then <action>.
```

Agent checks and delivery: Save the timer and use the correct object for display/start/expiry. Check repeat starts, pause and cleanup; validate GUI.

### 20. Wave scaling

```text
Scale ordinary GUI attack waves in <map.SC2Map> by actual difficulty.
```

Agent checks and delivery: Check AI startup, target points, groups and counts; preserve scheduling and use loaded definitions. Report wrapped/unhandled scope and Editor steps.

### 21. Custom AI migration

```text
Convert Custom AI personality waves in <map.SC2Map> to editable GUI.
```

Agent checks and delivery: Preserve conditions/order/targets/count rules and AI entry. Never edit MapScript.galaxy; report non-equivalent parts and missing references/resources.

## D. Dialogue, dialogs and cinematics

### 22. One-shot dialogue

```text
When player <player-number> enters <region>, play <asset> with <model> portrait and <text-or-string-key> subtitles once.
```

Agent checks and delivery: Confirm send definition/resources/player scope/state. Library compatibility is not audiovisual acceptance.

### 23. Sequential dialogue

```text
Have <character-A>, <character-B>, <character-A> speak sequentially.
```

Agent checks and delivery: Compare Transmission with existing Conversation data and use target-compatible GUI. Save handles/context; explain waits, interruption and absent audio.

### 24. Choices and timeout

```text
Show two choices leading to <branch-A>/<branch-B>; default A after ten seconds.
```

Agent checks and delivery: Save handles and event player; share a single commit path for click/timeout and clean up timer/window. Multiplayer synchronization requires explicit design.

### 25. Skippable cinematic

```text
Run <cinematic-or-dialogue-segment>; normal finish and <key> skip both continue the mission.
```

Agent checks and delivery: Preserve camera/selection/pause/control and share cleanup. Existing objects: `<inputs>`. List missing Editor objects and test each exit.

## E. Banks, scripts and project records

### 26. Bank design only

```text
Design mission, difficulty and unit-unlock Bank storage for this campaign. Design only; no source edits.
```

Agent checks and delivery: Inspect name/format/preload; propose section/key/version/migration. No source edits. Base choices on current evidence; don't default to standalone Galaxy.

### 27. Bank implementation

```text
Implement the confirmed Bank save/load design, using agreed defaults for old files.
```

Agent checks and delivery: Keep old keys and existing GUI/settlement/preload order. Test new/old/missing/repeated saves.

### 28. Hand-written Galaxy

```text
Maintain <confirmed-handwritten-script-entry> with a difficulty multiplier function.
```

Agent checks and delivery: Confirm prefixes/include order from Triggers; edit only hand-written source and validate. Lib*.galaxy and MapScript.galaxy stay read-only.

### 29. Design intake

```text
Ingest <attachment-or-content> into current project data docs/design/ with sources in docs/sources.md.
```

Agent checks and delivery: Separate agreed needs, undecided choices and constraints. Project facts do not enter suite wiki/.

### 30. Cross-session issue

```text
Record <issue>, reproduction, confirmed cause and evidence in the project ledger.
```

Agent checks and delivery: Update current state/necessary decision reasons, linking rules; preserve uncommitted work. No duplicate change diary.

## F. Checks, deployment, troubleshooting and official references

### 31. Check only

```text
Run applicable static checks without edits.
```

Agent checks and delivery: Report actual target, dependency scope and passing/failing checks; use explicit map targets. Without Editor/game evidence the highest state is static validation passed.

### 32. Editor evidence

```text
After external edits, saving causes <disappearing-actions-or-changed-parameters>. Here are the before/after files and Editor version.
```

Agent checks and delivery: Compare GUI ownership/sub-actions/generated calls, then repair source. Keep static and Editor results separate.

### 33. Runtime logs

```text
The package shows <observed-behavior>; steps <steps>, logs/screenshots <path>.
```

Agent checks and delivery: Check loaded version, calls/assets, confirm cause and repair. Give matched retest steps; static success is not runtime success.

### 34. Deployment preview

```text
Preview current source_mode deployment: source, target, overwrite scope; no copy.
```

After reviewing the preview, you can send:

```text
Deploy in that verified direction, retain recovery and verify copying.
```

Agent checks and delivery: For `in_place`, confirm the actual source and whether deployment is needed. Give Editor reload/save steps. Preview alone does not authorize copying; publish/ is never source.

### 35. Reference index

```text
Official Mods are in <directory>; Campaigns are in <directory>. Build an external trigger reference index without selecting a project or editing official sources.
```

Agent checks and delivery: Build an external trigger reference index and list curated mechanisms. No project selection/source edits; report missing metadata. Return fingerprints; target availability still needs target evidence.

### 36. Suite maintenance

```text
Fix <tool-or-documentation-issue> in this workspace, preserve uncommitted work and project selection.
```

Agent checks and delivery: Reuse current paths/implementation and run tools/docs checks. Deliver reasons, scope and untested behavior without modifying projects or official sources.

More setup requests: [installation](../../setup.en.md). Trigger-specific conversations: [44 scenarios and two dialogues](../reference/trigger-agent-dialogue-examples.en.md); underlying mechanisms: [in-game cases](../reference/trigger-dialogue-examples.en.md).

<!-- translation-source: wiki/guides/development-conversations.md; sha256: ea77f4b88ff0db6dd0f80d3d3b8dee3117a23f20ffe2c2d5ffa2b22379b8b381 -->

## Download, edit and verify

<a id="workflow-download"></a>

### W01 First-run check

- **User**　I just extracted the source ZIP. I have no map or project config. Check the basic tools.
- **Agent**　Run the download check from the root. Verify documentation and one target with one pending change in the wave sample.
- **Stop and report**　Report the documentation and read-only preview results and the directory checked.

<a id="workflow-text"></a>

### W02 Edit one text entry

- **User**　Fix one typo in the tooltip; preserve its placeholders.
- **Agent**　Confirm the component, language, key and button consumer. Edit, then read back the key and diff.
- **Stop and report**　Report the verified text and placeholders.

<a id="workflow-stat"></a>

### W03 Edit one unit field

- **User**　Set the base health of <unit ID> to 120 and hold deployment.
- **Agent**　Verify the effective value and inheritance source. Edit the target override, parse XML and read it back.
- **Stop and report**　Report old and new values and the actual source.

<a id="workflow-shared"></a>

### W04 Check a shared string key

- **User**　Two buttons share a key. Change only one.
- **Agent**　Identify both effective consumers. Assign the target a dedicated key using project naming conventions and read back both bindings.
- **Stop and report**　Report the changed binding and the other button's original wording.

<a id="workflow-map"></a>

### W05 Inspect a trigger-only map

- **User**　This Components map only has Triggers. Which unit does it use?
- **Agent**　Trace DocumentInfo, active dependencies and the GUI reference. Resolve the unit from the dependency Catalog.
- **Stop and report**　Report the actual unit ID and source, and mark local Catalog audit as not applicable.

<a id="workflow-cards"></a>

### W06 Trace command cards across forms

- **User**　Standing and burrowed forms share a slot. One release map cannot return from the passive page.
- **Agent**　Trace both IDs through the base mod, target map overrides, entry and return actions.
- **Stop and report**　Report the effective break and the runtime display and transition checks.

<a id="workflow-boss"></a>

### W07 Design a boss encounter

- **User**　Design a boss with a ground warning, a locked cone and phase changes.
- **Agent**　Define warning windows, hit boundaries, cancellation and settlement for the selected map. Use bundled patterns.
- **Stop and report**　Deliver the mechanic and GUI plan. Report gameplay results when observed.

<a id="workflow-waves"></a>

### W08 Preview attack-wave changes

- **User**　Preview a quantity multiplier for hard waves in <map.SC2Map>.
- **Agent**　Check the target Triggers and active library IDs, then use the read-only script to count matches and pending changes.
- **Stop and report**　Return the preview and wait for apply authorization.

<a id="workflow-xlsx"></a>

### W09 Export talents with optional Excel support

- **User**　Inspect talent sources, then export an Excel workbook.
- **Agent**　Run inspect first to confirm the mapping. If export needs openpyxl, show the install command for this Python environment.
- **Stop and report**　Read back the workbook, columns and row count before confirming the export.

<a id="workflow-harness"></a>

### W10 Use English Harness2 tickets

- **User**　Show the English judgment packet locally without calling a model.
- **Agent**　Run `python tools/harness2.py --ui-language en sc2-judgment` and check case IDs, requests and answer instructions.
- **Stop and report**　Report the local packet results. A model run requires separate authorization.

## Follow-up turns

### A shared key is discovered

“It turns out the second button reads the same key.” → “I will trace both consumers and change only the intended reference. I will read back both bindings.”

### An active dependency changes while a probe is blocked

“The launch is unblocked, but I updated the dependency.” → “I will prepare a new candidate from the changed source and dependency identity, then use the new runtime evidence.”

### Reopening an Editor save fails

“Save returned success, but the map will not reopen.” → “I will report the save path and reopen error, preserve the previous candidate, and read back the affected component before trying again.”
