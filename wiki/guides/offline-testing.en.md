# Offline-first builds and tests

[中文](offline-testing.md)

Tool, documentation and static-check tasks do not launch the Editor or game. For map runtime verification, prefer `sc2_validate_run_test(project_id, installation, product="s2_cn", sample_seconds=5, startup_timeout=120, probe_timeout=120)`. It returns a background job ID. Query `sc2_job_status`, then use the returned `probe_id` with `sc2_probe_result` for recovery.

The operation checks the explicit map and dependencies, generates Galaxy from GUI sources, checks types, packages and reads back an independent MPQ, then starts the game directly. Source and generated source files remain read-only. Mods support offline checking; runtime tests require an explicit map that uses the Mod. Never select a production map implicitly. Legacy `sc2_validate_launch_test` exports existing files and launches them; it does not rebuild scripts.

For isolated Catalog gameplay probes, set `catalog_only: true` on `sc2_validate_run_test` or the GUI authoring request. The map loads its declared data dependencies and compiles its own GUI with engine-native definitions. Evidence reports `script_scope: catalog_only`.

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

Record the client build, map or archive identity, dependency components, initial state, action and outcome. Use screenshots for rendering and Bank records or incremental logs for gameplay. State the scope of the static batch and the exact maps observed in game.

## Shared concurrency guard

`open_editor` and `launch_test` share one mutex that checks both Editors and games; by default they return `heavy_activity_busy` immediately when it is held, without queueing or waiting.

`sc2_validate_run_test` checks the launch environment before generation. At `phase=launch_preflight`, inspect `heavy_activity_access_denied` for lock access and `heavy_activity_busy.reason` for an active task, game, Editor or client handoff. If blocked after packaging, the result includes `probe_id`, the archive hash and `resume_available`. After restoring the launch environment, use `sc2_probe_run` with that ID. It rechecks source, archive and build manifest. Use `sc2_probe_result` to collect evidence from an already-started run.

Internal flows can opt into a bounded wait with `wait_for_activity(task, timeout=..., interval=..., include_editors=True)`. Only lock acquisition is retried; body exceptions propagate unchanged and are never replayed. Other public APIs still decide individually whether to wait.

For a dedicated test Bank, the same lease covers backup, launch, observation and restore, and the waiting phase does not touch the Bank. Stop only verified test-owned processes. A long-running service that loaded old Python modules needs a safe reload before the new code applies; manual or external launchers do not follow this mutex automatically.

## Gameplay assertions

Pass optional `gameplay_probe` to `sc2_validate_run_test` for an instrumented isolated map. Exercise the normal grant or command entry point in GUI and record measured before and after values as global integers. Set the observed completion value to 1 after capture. At `sample_seconds`, the generator writes the counts and differences to the run-specific Bank.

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

The offline generator supports a bounded global catalog-link array shape: `gamelink` with a `Unit` or `Weapon` selector, one literal maximum index from 0 to 8191, and the actual `Ntve/C9DCA6C0` None/null initializer. Editor maximum index 20 becomes `string[21]`, preserving the null default without a whole-array assignment. Dynamic dimensions, other catalog selectors, non-null or absent initializers remain rejected. This does not establish that the entire dependency closure compiles. See the [independent regression](../../integrations/sc2-editor-mcp/tests/test_trigger_codegen_global_gamelink_arrays.py) for the verified shapes and rejection boundaries.

For an explicit native request, a required native save or acceptance that needs Editor observations, state the reason and use the [Editor handoff](editor-handoff.en.md#open-maps-and-mods).

For `trigger_generation_unsupported`, follow `next_action=diagnose_offline_generation` and check the working copy, active definitions, reported file and node. `editor_required=false` leaves the routing decision to the agent. Once the needed structure is confirmed to exceed current offline coverage, record the gap and required native action, then continue on the verified working copy. Record generator gaps separately for maintenance.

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

<!-- translation-source: wiki/guides/offline-testing.md; sha256: c8ab8cd076842a1d15e523115646d2919372092f65635c311356dd6a934a1628 -->
