# Shared local tools, MCP and skills

[中文](shared-tools.md)

Existing tools own established workflows. Local commands and MCP share the added implementation; skills select tools, review candidates and define acceptance. See the [routing skill](../../skills/sc2-shared-tools/SKILL.md), [capability map](../../integrations/CAPABILITIES.json) and [skill merge record](../../integrations/SKILL-MERGE.json).

## Install and diagnose

Use Python 3.12 or newer. The installer creates an isolated SC2 Editor MCP environment and uses locked dependencies; an explicit package index is supported.

```powershell
python tools/sc2-integration.py --ui-language en install --index-url https://pypi.org/simple
python tools/sc2-integration.py --ui-language en configure
python tools/sc2-integration.py --ui-language en diagnose
python tools/sc2-integration.py --ui-language en register
```

`configure` stores local settings. `register` adds the `sc2-editor` MCP and skill entry points. Back up configuration before registration.

## Capability ownership

| Task | Default entry |
|---|---|
| Effective Catalog values, GUI triggers, string anchors | Existing Catalog, trigger and localization tools |
| Terrain and unit migration | Existing terrain and migration tools, with their own evidence boundaries |
| Official skins, models and asset chains | Official-assets skill and shared implementation |
| Map shell, regional environment, editor warnings | Shared diagnostics and candidate tools |
| Candidate review, commit and recovery | One shared transaction entry throughout the change |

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


## Test Bank preloads

After changing a Bank name in an independent test copy, inspect `DocumentInfo/Preload` and `BankList.xml`. `sc2_bank_preload_rename(project_id, old_name, new_name, source_context_id?)` prepares a normal transaction candidate for existing preloads; old and new entries for the same player are deduplicated only when their other attributes and content agree. Review with `sc2_changes_inspect`, then use `sc2_changes_apply` and the existing rollback mechanism.

This operation covers preload metadata only; change actual Bank calls through GUI source. Dependencies, DocumentHeader, other preloads, player Bank files and generated scripts remain intact. Check source calls, preload lists and test-save names before and after committing. Generic candidate import continues to protect these components.

## Long operations and source diagnostics

Inspect current capabilities and the selected backend before concluding that a capability is unavailable. Windows MPQ operations use the bundled, hash-pinned StormLib child-process adapter. Format conversion remains available through `tools/sc2-archive.py`; external toolbox DLLs are not required.

Distinguish missing local files, unverified official provenance and unverified Battle.net identity. A resolved combined local reference does not become a missing dependency because its remote identity is unverified. Source materialization uses per-project partitions outside source/search trees; project reports and transaction backups retain their existing locations. Historical records are not automatically migrated.

Candidate preparation accepts `background=true` and a stable `request_id`; application accepts `background=true`. Synchronous calls remain compatible. Job status exposes the measured stage, processed/total objects, elapsed time and last progress timestamp. The CLI owns asynchronous work until completion; MCP clients poll the original job ID. Losing a client or owner process does not prove commitment.

After an uncertain response, inspect the original candidate application, owner identity and source fingerprints. Resume that candidate only after confirming that the old process exited without committing. Repeated application of a committed candidate returns its existing record. Late cancellation does not imply rollback.

Reference receipts bind complete source and candidate content, loading context and validator implementation. Application still checks structure, permissions, editor occupancy and fingerprints. Matching receipts reuse reference computation; invalid receipts cause recomputation or conflicts. Large unresolved-reference lists are external reports with hashes and an explicit `unresolved_external` flag.

Progress updates report stage changes, measured counts, failures or actionable findings. Diagnose absent progress through job records; CPU activity is not evidence of completion or an ETA. Existing write authorization persists across routine polling.

Project-specific runtime reports, performance measurements and acceptance records stay in local project data. The repository distributes general recovery rules and regression tests.

- [Offline-first map smoke tests](offline-testing.en.md): `sc2_validate_run_test` builds new scripts and collects run-bound results without the Editor.

<!-- translation-source: wiki/guides/shared-tools.md; sha256: ac8afe94bda08a3a2c60d976edd62cd70bdf189a1f2b36f2b97005c9071f3ea9 -->
