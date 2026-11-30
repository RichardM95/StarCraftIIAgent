# Shared local tools, MCP and skills

[中文](shared-tools.md)

Existing tools own established workflows. Local commands and MCP share the added implementation; skills select tools, review candidates and define acceptance. See the [routing skill](../../skills/sc2-shared-tools/SKILL.md), [capability map](../../integrations/CAPABILITIES.json) and [skill merge record](../../integrations/SKILL-MERGE.json).

## Install and diagnose

Use Python 3.12 or newer. The installer creates two isolated environments and uses locked dependencies; an explicit package index is supported.

```powershell
python tools/sc2-integration.py --ui-language en install --index-url https://pypi.org/simple
python tools/sc2-integration.py --ui-language en configure
python tools/sc2-integration.py --ui-language en diagnose
python tools/sc2-integration.py --ui-language en register
```

`configure` discovers Harness or accepts `--harness-exe` and `--harness-cli`. Settings live in `%LOCALAPPDATA%/StarCraftIIAgent/integrations.json`; `SC2_AGENT_INTEGRATION_CONFIG` overrides that location and `DSH_HOME` overrides the Harness home directory. Harness owns credentials. The diagnostic checks file presence without copying or reading credential contents.

`register` adds the global `sc2-editor`, `deepseek-supervisor` and thin skill entry, preserving other settings and backing up the configuration. It writes both Codex `config.toml` and the Harness MCP registry `~/.dsh/skill-mcp-manager/registry.json`; `--clients codex|dsh` on `register`/`unregister` limits the run to one client, and the DSH part is skipped when no Harness install is detected. Identical registration is repeatable; different content under an existing name is a conflict. `unregister` removes only entries still matching the registration record and retains code, environments and runtime evidence. A running Harness rewrites its registry from memory whenever it saves, so entries written by `register` appear only after a Harness restart; a client reconnect is still required, and registration alone does not prove the current chat loaded the tools.

To run the integration suite as a regular Windows user, with an elevated retry for the real directory symlink test, use `python tools/test-suite.py --scope integration --retry-symlink-elevated --ui-language en`. UAC is requested only if that test skips with error 1314 and all others pass. The elevated process checks its own report for that single test. Cancellation or missing pass evidence yields a nonzero exit.

## Capability ownership

| Task | Default entry |
|---|---|
| Effective Catalog values, GUI triggers, string anchors | Existing Catalog, trigger and localization tools |
| Terrain and unit migration | Existing terrain and migration tools, with their own evidence boundaries |
| Official skins, models and asset chains | Official-assets skill and shared implementation |
| Map shell, regional environment, editor warnings | Shared diagnostics and candidate tools |
| Candidate review, commit and recovery | One shared transaction entry throughout the change |
| DeepSeek SC2 sub-tasks | Connected MCP, otherwise a managed CLI process |

Prefer connected MCP for supplementary capabilities; when unavailable use the same implementation through CLI. A business rejection requires diagnosis rather than a transport change. Query uncertain task/transaction submissions before retrying.

## Local calls

The CLI waits for jobs it submits. Successful execution exits with `0`, failed, cancelled or interrupted jobs with `1`, and invalid requests with `2`. Explicit `sc2_job_status` and `sc2_job_cancel` calls return one observation or cancellation response. Check the job’s `state` even when the status query succeeds.

If an apply response is lost, inspect the original candidate ID with `sc2_changes_inspect`. Its `application.change_id` and `application.state` identify the commit and its current state. Reapplying a committed or rolled-back candidate returns the original commit record. Use the commit ID for rollback. Older candidates may have no receipt.

When projects share a state directory, new transactions record the owning map in `owner.json`. Preserve corrupt manifests and check backups using the reported path. A corrupt manifest known to belong to another map does not block the current one. Ambiguous legacy records or conflicting ownership still block changes.

Spatial references retain their type boundaries. In `Objects`, a `Group` and a placed object may share an ID: `UnitFromId(1)` and `UnitGroupFromId(1)` resolve different entities. Do not renumber map objects to silence this false positive. Duplicate IDs within a namespace remain rejected; group members must resolve to actual objects of the expected type, and a group cannot stand in for a missing unit. See the [reference regressions](../../integrations/sc2-editor-mcp/tests/test_cross_validation.py).

Large results return a `report_name` and a body length in characters (`characters`). Start `sc2_report_read` at `offset=0` and pass each `next_offset` to the next call until it is `null`.

```powershell
python tools/sc2-local.py --ui-language en capabilities
python tools/sc2-local.py --ui-language en tools
python tools/sc2-local.py --ui-language en call sc2_project_open --arguments-file open.json
```

`open.json` identifies an explicit target and never silently selects another project's LoyalWOL:

```json
{"path":"<absolute-components-path>","writable":false,"search_roots":["<absolute-sc2-installation>"]}
```

Use the returned project_id for `sc2_official_assets_search`, `sc2_validate_map_shell`, `sc2_validate_data_warnings` and other investigations. `tools --operation <operation>` emits one current parameter schema. Use JSON files for multiline or shell-sensitive input.

CLI and MCP share business functions and parameter validation and return `ok/result`. CLI failures return `ok:false/error`; exit codes are 0 for success, 1 for business rejection and 2 for invalid requests. A CLI process owns and waits for its long jobs and can run in a managed exec session; MCP exposes job IDs for polling. Business results and acceptance rules are shared while delivery timing may differ.

Global runtime indexes and process slots live under the suite's `.runtime/integrations/`, avoiding Windows packaged-app AppData write redirection. Project candidates, reports, transactions and DeepSeek tasks live under `runtime/integrations/` in project data resolved by `sc2_paths`. Independent test maps inside the workspace use a target-fingerprinted project directory in suite data. Explicit CLI `--state` or the testing override `SC2_AGENT_RUNTIME_ROOT` isolates state without migrating historical records.

## Test Bank preloads

After changing a Bank name in an independent test copy, inspect `DocumentInfo/Preload` and `BankList.xml`. `sc2_bank_preload_rename(project_id, old_name, new_name, source_context_id?)` prepares a normal transaction candidate for existing preloads; old and new entries for the same player are deduplicated only when their other attributes and content agree. Review with `sc2_changes_inspect`, then use `sc2_changes_apply` and the existing rollback mechanism.

This operation covers preload metadata only; change actual Bank calls through GUI source. Dependencies, DocumentHeader, other preloads, player Bank files and generated scripts remain intact. Check source calls, preload lists and test-save names before and after committing. Generic candidate import continues to protect these components.

## DeepSeek

```powershell
python tools/deepseek-task.py --ui-language en diagnose
python tools/deepseek-task.py --ui-language en capabilities
python tools/deepseek-task.py --ui-language en models
python tools/deepseek-task.py --ui-language en run --packet task.json
python tools/deepseek-task.py --ui-language en status <task-id>
python tools/deepseek-task.py --ui-language en result <task-id>
python tools/deepseek-task.py --ui-language en cancel <task-id>
```

Packets specify a stable request_id, explicit workspace, input_files, allowed_files, goal, constraints, acceptance and `profile:"sc2"`. Models are selected from saved Harness provider settings, with at most four tasks across entry points and a 1200-second task timeout. CLI and MCP share the project task index, request deduplication, cancellation and process-slot locks. Exiting does not automatically resubmit work.

The primary agent establishes root cause, target and acceptance. The primary agent handles the task by default. Explicit user permission for subagents in the current task is required before delegating a bounded sub-task to a native subagent, CLI process or MCP worker. Workers modify isolated candidates only. The file bridge reads selected data or plans candidates but cannot commit source changes. Actual diffs, conflicts, bridge events and candidate hashes require independent review.

Prefer importing SC2 source changes through `sc2_changes_prepare`. Other explicitly allowed files can use `integrate --review-note` or `integrate_task`. Generated Galaxy, publish paths, changed sources and competing integration are rejected. Deletion candidates require a separate plan and are not automatically integrated.

Historical capability evaluations are versioned references. A local diagnostic does not establish Harness login, model availability or map acceptance; real tasks and application evidence are checked separately.

## Acceptance and maintenance

Shared Dispatcher/Manager code owns parameters, protections and results for both transports. Global skills locate this workspace without changing existing Hub ownership. Run affected tests when changing implementation, plus the existing tools/docs scopes for tooling and documentation.

On Windows, a path returned by `TemporaryDirectory()` and the result of `Path.resolve()` can identify the same location with different casing. Assert the identity of structured paths by comparing `Path` objects. Test string keys in migration manifests with the resolved source path specified by that format. For diagnostics, assert the resolved path the tool reports. Seventeen tool tests failed when their assertions treated the two spellings as different paths, including lookups in archive and migration manifests. After the fix, the 17 focused tests and the full `python tools/test-suite.py --scope tools --ui-language zh-CN` suite passed with the default sandbox temporary directory. A direct probe still reproduced the casing difference.

Shared transactions and worker integration protect generated MapScript/Lib Galaxy and publish edits. Report static validation, Editor save/reopen, packaged runtime and visual results according to evidence. Without Editor or game evidence, the highest applicable conclusion is `static validation passed`.

## Custom and local models

Use `models` to list saved route/model IDs. This changes the supervisor default without editing the Harness Models page:

```powershell
python tools/sc2-integration.py --ui-language en configure --provider <provider-id> --model <model-id>
```

Task JSON `provider` and `model` override defaults. Submission persists the effective selection so continuation cannot silently switch when defaults change. The SDK reads the corresponding `llm-pi-ai` definition from the saved desktop provider patch, including its configured protocol. Use `--provider-config` for another profile and `--credentials-file` for another credential store. Credential values are not read by the integration; endpoints stay out of repository files and model task packets. Only custom models advertising reasoning receive an effort parameter.

The integration lock pins NumPy 2.5.4 and retains the original upstream lock as provenance. Run `python tools/sc2-integration.py --ui-language en smoke` for a real connection check; `--with-deepseek` submits an isolated fixture task and consumes the selected model's allowance.

The launcher uses the normal interpreter with `-E -S` and the selected environment's site-packages, preserving dependency isolation while avoiding Windows venv-redirector directory restrictions. CLI, MCP and the file bridge share this launcher.

<!-- translation-source: wiki/guides/shared-tools.md; sha256: 800df430ca7bdeac04a6491bfae03b5f1f770cf54fdcf2c7a65475a984bf65f5 -->

## Long operations and source diagnostics

Inspect current capabilities and the selected backend before concluding that a capability is unavailable. Windows MPQ operations use the bundled, hash-pinned StormLib child-process adapter. Format conversion remains available through `tools/sc2-archive.py`; external toolbox DLLs are not required.

Distinguish missing local files, unverified official provenance and unverified Battle.net identity. A resolved combined local reference does not become a missing dependency because its remote identity is unverified. Source materialization uses per-project partitions outside source/search trees; project reports and transaction backups retain their existing locations. Historical records are not automatically migrated.

Candidate preparation accepts `background=true` and a stable `request_id`; application accepts `background=true`. Synchronous calls remain compatible. Job status exposes the measured stage, processed/total objects, elapsed time and last progress timestamp. The CLI owns asynchronous work until completion; MCP clients poll the original job ID. Losing a client or owner process does not prove commitment.

After an uncertain response, inspect the original candidate application, owner identity and source fingerprints. Resume that candidate only after confirming that the old process exited without committing. Repeated application of a committed candidate returns its existing record. Late cancellation does not imply rollback.

Reference receipts bind complete source and candidate content, loading context and validator implementation. Application still checks structure, permissions, editor occupancy and fingerprints. Matching receipts reuse reference computation; invalid receipts cause recomputation or conflicts. Large unresolved-reference lists are external reports with hashes and an explicit `unresolved_external` flag.

Progress updates report stage changes, measured counts, failures or actionable findings. Diagnose absent progress through job records; CPU activity is not evidence of completion or an ETA. Existing write authorization persists across routine polling.

Project-specific runtime reports, performance measurements and acceptance records stay in local project data. The repository distributes general recovery rules and regression tests.

- [Offline-first map smoke tests](offline-testing.en.md): `sc2_validate_run_test` builds new scripts and collects run-bound results without the Editor.
