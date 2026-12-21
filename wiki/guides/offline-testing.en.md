# Offline-first builds and tests

[中文](offline-testing.md)

Packaging attempts one recovery from the verified local ZIP if the Galaxy compiler cannot run. Failed recovery, compiler errors, stale inputs and confirmed failures of enforced rules block packaging. Only a successful base check with incomplete additional required checks can produce a restricted test package. Preserve `validation.restricted` in the package and `galaxy_validation.restricted` in runtime records, including recovered sessions. An observed marker cannot grant full acceptance. After recovery, check, package and test again while retaining the original evidence. See the [validation guide](trigger-pipeline.md).

Default order: **offline generation, checks and task-required runtime acceptance → agent-desktop → computer-use**. The desktop controllers are fallbacks for required native steps, not mandatory acceptance stages. Finish when offline evidence satisfies the task. Explicit native requests and specific Editor acceptance may enter the corresponding branch directly.

Tool, documentation and static-check tasks do not launch the Editor or game. For map runtime verification, prefer `sc2_validate_run_test(project_id, installation, product="s2_cn", sample_seconds=5, startup_timeout=120, probe_timeout=120)`. It returns a background job ID. Query `sc2_job_status`, then use the returned `probe_id` with `sc2_probe_result` for recovery.

The operation checks the explicit map and dependencies, generates Galaxy from GUI sources, checks types, packages and reads back an independent MPQ, then starts the game directly. Source and generated source files remain read-only. Mods support offline checking; runtime tests require an explicit map that uses the Mod. Never select a production map implicitly. Legacy `sc2_validate_launch_test` exports existing files and launches them; it does not rebuild scripts.

For isolated Catalog gameplay probes, set `catalog_only: true` on `sc2_validate_run_test` or the GUI authoring request. The map loads its declared data dependencies and compiles its own GUI with engine-native definitions. Evidence reports `script_scope: catalog_only`.

This option does not regenerate dependency GUI and does not guarantee that the game will skip published dependency triggers. For an explicit GUI reference to a dependency trigger handle, the generator checks its GUI identity against the published `Lib*_h.galaxy` declaration and supplies that declaration only to static checking. It does not duplicate the declaration or initialization in the runtime package. Missing headers or mismatched names fail closed; the header hash participates in freshness checks. This support is limited to trigger handles, not arbitrary dependency GUI function calls. Runtime evidence must still establish the actual enabled state and event behavior.

Full GUI generation records the libraries it regenerates and checks the effective `CGame/Dflt/TriggerLibs` registry. Packaging removes the autoload entries for those libraries from `Base.SC2Data/GameData/GameData.xml` in the isolated runtime copy, preventing duplicate definitions from existing `Lib*.galaxy` files. Official external libraries, libraries outside the regenerated set and Catalog-only dependencies retain their entries. The registry and relevant Catalog files participate in build freshness checks. The original mod and its initialization order are preserved. In the B98370 comparison, adding a separate manifest Catalog still caused duplicate definitions when typed GameData existed. Applying the removal entries to the existing typed GameData passed that case. [Library packaging regression](../../integrations/sc2-editor-mcp/tests/test_trigger_runtime_libraries.py)

The generator initializes GUI callback locals before evaluating conditions and `runActions` checks, matching the native order. Assignments made by loops or caches inside actions stay at their original position. If a condition reads an empty unit, compare the initialization order with the native callback first. [Local initializer order regression](../../integrations/sc2-editor-mcp/tests/test_trigger_local_initializer_order.py)

Each smoke test uses a unique Bank recording run identity, the map initialization event and a heartbeat after the specified game time, while retaining the offline execution message. Evidence binds source fingerprints, build and archive hashes, Bank and incremental logs. Existing clients or Editors block tests. Cancellation, timeout, old Banks, unknown identity and changed inputs cannot pass. Stop only verified test-owned processes.

`packaged_runtime_passed=true` applies to the returned `scope`. The default `map_smoke` covers code execution, brief game advancement and relevant script errors. Gameplay probes cover their configured assertions. Mission objectives, visuals, save compatibility and complex gameplay require focused observations.

## UI resources in isolated maps

For command card and UI tests, pass optional `ui_requirements` to `sc2_validate_run_test`. Each field can be used independently.

```json
{
  "buttons": {"PassiveList": "Assets/Textures/PassiveList.dds"},
  "icons": ["Assets/Textures/NextPage.dds"],
  "layouts": ["Base.SC2Data/UI/Layout/PassiveList.SC2Layout"]
}
```

Map button Catalog IDs to expected icons in `buttons`, list other textures in `icons`, and name required layouts in `layouts`. Preflight reads the finished map archive and active dependencies before launch. Results and recovered results record the archive hash, icon values, provider components and members under `ui_preflight`. Missing members, icon mismatches or unresolved dependencies fail in `phase=ui_preflight`. For multiple same-name members in one component, specify the full member with its `.SC2Data` or `.SC2Assets` prefix. After preflight, observe icons, labels, clicks and page navigation in the game.

## Campaign map command card acceptance

When an isolated map and the campaign map disagree, compare the map's declared dependencies, the provider of each affected Catalog field, and what the client renders and executes. After a batch patch, pass each explicit campaign map to the effective card audit.

```powershell
python tools/audit-actor-and-card-integrity.py --mode effective --mod-dir "<first.SC2Map>" --mod-dir "<second.SC2Map>" --mods-dir "<SC2 Mods directory>" --unit "<unit-id>" --strict --json --ui-language en
```

Check the expected provider on every map. Record missing overrides, unconfirmed dependencies and read failures. Select representative maps for each dependency combination and mission exception. Preserve the release entry point's dependency declarations and launch route. Observe the actual page, slot and visibility or disabled state, then issue the command through the player card and check queueing, execution or rejection. Compare locked and unlocked states and the affected unit forms when relevant.

Record the client build, map or archive identity, dependency components, initial state, action and outcome. State the scope of the static batch and the exact maps observed in game.

### Command card evidence

Record the original root card, prerequisites and intended route. Label each screenshot or observation that relies on a borrowed slot, exposed hidden page or scripted order. A debit through a temporary entry establishes only the tested command's behavior. To verify the player interface, remove the overrides, rebuild with the new inputs, then check the original cells, entry and return. Confirm that intentionally hidden routes stay unavailable. Disclose any remaining injected tech or scripted orders.

For batches and morphs, use [staged measurements](../implementation/xml-patterns/production.md#batch-and-morph-measurements). Compare the hover, effective data and observed deltas under the same tech state. Record the game-time sampling interval and supply precision.

| Evidence | What it establishes |
| --- | --- |
| Effective Catalog audit | Field sources, inheritance, mounted abilities and requirements. See [collision classifications](../../skills/sc2-tools-validation/SKILL.md#audit-actor-and-card-integritypy). |
| Client screenshot | Cell, icon, visibility and disabled state at capture time |
| Scripted order, native events and Bank or incremental logs | Distinguish acceptance, start, completion or interruption and the observed effect |
| Player click and observed result | Cell usability, transition and reuse after restoration. Record hotkeys separately. Scripted orders cannot verify a mouse click. |

- Exercise applicable states from idle through targeting, sustained casting, morphing or carrying cargo. Click cancel or unload, then reuse the cell. For dual cancels, establish a cancellable cast and a pending queue item simultaneously. Check order and queue after each click.
- Reproduce with default autocast settings. After unloading, track caster, target, distance and cargo. Introduce a second eligible target during protection and recheck the original target's eligibility after expiry. For two automatic actions, follow [single-action and overlap controls](../implementation/xml-patterns/catalog-rules.md#state-transitions-and-shared-abilities).
- Keep scenarios pending when the required state or cast window was never observed. Record `packaged runtime passed` only for scenarios with observed expected outcomes.

## Shared concurrency guard

`open_editor` and `launch_test` share one mutex that checks both Editors and games; by default they return `heavy_activity_busy` immediately when it is held, without queueing or waiting.

`sc2_validate_run_test` checks the launch environment before generation. At `phase=launch_preflight`, inspect `heavy_activity_access_denied` for lock access and `heavy_activity_busy.reason` for an active task, game, Editor or client handoff. If blocked after packaging, the result includes `probe_id`, the archive hash and `resume_available`. After restoring the launch environment, use `sc2_probe_run` with that ID. It rechecks source, archive and build manifest. Use `sc2_probe_result` to collect evidence from an already-started run.

On Windows, check the user, lock path and interpreter in the authorized host session. If only the workspace virtual environment launcher gets `heavy_activity_access_denied`, verify the matching base interpreter in the `executable` field of `.venv/pyvenv.cfg`. Set the process-local `PYTHONPATH` to the workspace's `tools`, `integrations/sc2-editor-mcp/src` and the virtual environment's `Lib/site-packages`. Verify acquisition and release with `heavy_activity(..., include_editors=True)`, then use the usual controlled launch. Never delete the lock, change shared permissions or redirect the lock directory. Check desktop accessibility and `state_root_privacy.ok` in `status` separately. If needed, let the controller create a fresh private state directory under the user profile.

Editor B98370 can truncate unindented lines in multiline custom script actions (Ntve 00000123). Offline generation blocks these actions when the block starts with a newline and contains a nonblank line flush left. For standalone test maps, preserve the Editor's 12-space base indentation. Keep production maps in GUI form. Check declared `CustomAI` companion scripts even without a start action. Editor output and instrumented packages can have different entry points and dependencies. Record diagnostics and measurements separately. Neither result establishes native jump or capacity limits.

Internal flows can opt into a bounded wait with `wait_for_activity(task, timeout=..., interval=..., include_editors=True)`. Only lock acquisition is retried; body exceptions propagate unchanged and are never replayed. Other public APIs still decide individually whether to wait.

For a dedicated test Bank, the same lease covers backup, launch, observation and restore, and the waiting phase does not touch the Bank. Stop only verified test-owned processes. A long-running service that loaded old Python modules needs a safe reload before the new code applies; manual or external launchers do not follow this mutex automatically.

## Gameplay assertions

### Basic command review

```powershell
python tools/audit-actor-and-card-integrity.py --mode effective --mod-dir "<component>" --unit "<form ID>" --basic-commands --json --ui-language en
```

Repeat `--unit` for standing, burrowed, rooted and uprooted forms. Check dependencies, parents and map overrides on the production route. Review Move, Stop, Hold Position, Patrol and Attack on the main card. For movers without Attack check AcquireMove. For stop-only forms check Stop. Zero speed alone cannot establish eligibility.

- `basic_commands.checks` infers native commands from ability classes. Distinguish missing abilities, absent buttons, hidden or inactive entries, requirements and declared buttons. Cross-check indices, sources, Show / Use in `buttons` and slot `collisions`. An inherited `unmounted_button` may be intentional. Check `main_index_gaps` and `removed_buttons` for truncated suffixes and old requirements surviving slot reuse.
- Set exceptions with `--basic-policy rules.json`, e.g. `{"DemoBurrowed":{"require":["ReturnHome,Execute"],"ignore":["move,Patrol"]}}`. Ignore wins. Common ability names identify unburrow and uproot. Require custom returns explicitly. Review `review_return_for` and verify both morph targets stay within the same strain.
- Advice is read-only and preserves exit criteria. Check incomplete inheritance, script visibility and tech separately. Test both sides of unlocks and each shared-slot state with clicks, hotkeys and cancellation.

### Runtime evidence boundaries

Record order acceptance, final state and visible UI independently. Poll form, position, cost and effect with a timeout covering cast, travel, morph and animation. Record time and last state on timeout. An early sample cannot establish failure. Script orders cannot establish visibility or clickability.

Check grid, model, cursor tracking, reachable and unreachable feedback, cancellation cleanup and placement independently. After morph, verify world model, hover name, selection panel and portrait. Leave user-controlled windows untouched. Record the scope and source of user confirmation. Reserve `static validation passed` for static checks and `packaged runtime passed` for documented steps and results in a running package. Record Editor evidence separately.

[Isolated test maps](../../skills/sc2-map-triggers/references/gui-first.md#test-maps) may use Custom Script or GUI for setup and observation. To verify production behavior, exercise the actual grant or command entry point with its Catalog or GUI implementation intact. Pass optional `gameplay_probe` to `sc2_validate_run_test` and record measured before and after values as global integers. Set the observed completion value to 1 after capture. At `sample_seconds`, the generator writes the counts and differences to the run-specific Bank.

| `kind` | Observation keys in `globals` | Assertion keys in `expected` |
| --- | --- | --- |
| `reward_grant` | `observed`, `units_before`, `units_after` | `units_granted` |
| `command_effect` | `observed`, `submitted`, `resource_before`, `resource_after`, `charges_before`, `charges_after`, `effects_before`, `effects_after` | `submitted` equal to 1, plus `resource_spent`, `charges_spent`, `effects_applied` |
| `coverage_mask` | `observed`, `matched_mask` | `matched_mask` is a positive signed 32-bit integer compared for exact equality |

Set each `globals` value to the emitted integer `gv_` symbol and each `expected` value to a nonnegative integer. The command scenario verifies actual costs, charges and effects after submission. Pick a sampling window that covers the scenario and record any required in-game interaction.

Prefer one isolated map for a test with several mounts or branches. Assign each case a unique bit, accumulate observed passes from zero, and set `observed=1` when sampling finishes. Nine complete cases have a mask of `511`. A mask of `255` leaves one case unverified. Use the `command_effect` delta assertions for before-and-after values.

For launch tests, observe effect execution, logical birth, the first visible projectile-model transform and impact separately. Compare each muzzle attachment with the projectile model's own origin in the same run and record the case, sample time and error. Bind incremental client logs or screenshots to the run identity and archive hash. Use muzzle markers in the isolated map and retest launch and impact through the normal commands with the release candidate's assets.

## Timing and longer scenarios

Results include `stage_seconds` for dependencies, static checks, generation, packaging and runtime. Errors retain their original code and GUI node location, adding `phase` and `editor_required`; unknown errors do not automatically require Editor fallback.

`sample_seconds` supports 0.25 to 600 game seconds. Increase `probe_timeout` for longer scenarios; the default remains a five-second smoke test. Observing the full duration does not establish gameplay correctness: validate the scenario Bank separately.

Collection first verifies all source content, inventories and dependency resolution. Only when that verification covers every build input and script source does collection reuse it instead of parsing the trigger graph again. Partial coverage uses the original full parsing path. `freshness_validation` identifies the path; no stale cross-run cache is used.

## Editor fallback

Offline generation supports the GUI record shape verified against native output for patrols. It handles global instances and one-dimensional arrays of records, `int/fixed/bool/unit/point` members, one-dimensional member arrays with literal bounds, member defaults and member access. Array lengths use the maximum index plus one. Nested records, struct parameters and executable member initializers are rejected. This coverage applies to generation and static checking. [Struct regression](../../integrations/sc2-editor-mcp/tests/test_trigger_codegen_structures.py)

Some newer engine natives have a GUI definition without a matching Galaxy header declaration. Narrow supplements such as `TransmissionSendForPlayerSelect` provide static signatures and preserve the definition source and fingerprint. The generated game entry omits inferred declarations. Verify the client ABI through a scoped game run.

The offline generator supports a bounded global catalog-link array shape: `gamelink` with a `Unit` or `Weapon` selector, one literal maximum index from 0 to 8191, and the actual `Ntve/C9DCA6C0` None/null initializer. Editor maximum index 20 becomes `string[21]`, preserving the null default without a whole-array assignment. Dynamic dimensions, other catalog selectors, non-null or absent initializers remain rejected. This does not establish that the entire dependency closure compiles. See the [independent regression](../../integrations/sc2-editor-mcp/tests/test_trigger_codegen_global_gamelink_arrays.py) for the verified shapes and rejection boundaries.

For an explicit native request, a required native save or acceptance that needs Editor observations, state the reason and use the [Editor handoff](editor-handoff.en.md#open-maps-and-mods).

For `trigger_generation_unsupported`, follow `next_action=diagnose_offline_generation` and check the working copy, active dependencies, reported file, node and definition. `editor_required=false` leaves the routing decision to the agent. Separate dependency, reference, project-source and environment errors first. For a confirmed generator gap, attempt an extension first: create a minimal failing regression, implement general support or a constrained compatibility rule using active definitions, templates or matching official scripts, validate the current project and existing project fixtures, then regenerate, check and perform task-required runtime acceptance. Follow [project isolation and gap repair](trigger-pipeline.md#新模组接入与多项目隔离) to preserve other projects' mappings and source boundaries.

When semantic evidence is missing, record the unknown structure and required sample. When a repair remains blocked, record the specific failure and remaining step. Use `agent-desktop` → `computer-use` only for a native sample, save or observation needed to proceed, then return to offline extension and validation. A generator gap alone does not trigger immediate Editor fallback. Executable artifacts must retain complete logic, and generated files remain read-only evidence.

Diagnose missing dependencies, invalid references, Galaxy compiler errors and environment failures in their reported phase. Preserve existing sessions when the shared lock or another session is busy. Resume the original `probe_id` after a launch-only block when the source, active dependencies, build manifest and archive still match. After fixing a candidate or dependency, regenerate and validate against the new input fingerprints. Collect evidence from an already-started run using its original probe.

## Evidence

Keep existing status names. The offline route can advance from `static validation passed` directly to a scoped `packaged runtime passed`, without granting `Editor accepted`.

Record `Validation Route: offline`, `Validation`, `Offline Validation` (build, archive and execution proof), and `Runtime Validation` (target, reproduction, observations and scope). The Editor route uses `editor`; old records default to `editor` and still require actual `Editor Validation`. Empty placeholders and skipped labels are not evidence.

In the handoff, identify the component or archive, the entry point used, the observed change and the status supported by the evidence. Link the relevant fingerprint, Bank, incremental log or screenshot. Include deployment progress for a tested candidate. After deployment, verify the relationship between the release and tested candidate using member hashes.

| Evidence | Example handoff |
|---|---|
| Static checks on the release source | The release Catalog contains the command for the burrowed form. `static validation passed`. In-game input is pending. |
| Isolated candidate tested in game | Clicking the target from the burrowed form's original command card spent one of two charges and spawned two units. This cast scenario reached `packaged runtime passed`. Deployment is pending. |
| Release archive matches the tested candidate | The candidate passed the cast test. Relevant release members match the tested candidate by hash. The candidate Bank records the action and observed result. |

<!-- translation-source: wiki/guides/offline-testing.md; sha256: 0bf27228e0e35f6d08e10b6b267a6a0292193a3500ed7a306218834d8bfb74db -->
