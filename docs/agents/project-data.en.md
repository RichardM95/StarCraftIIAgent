# Project documentation and runtime data

[中文](project-data.md)
<!-- translation-source: docs/agents/project-data.md; sha256: 32e367977d523245f5882ccb81f6fc27d226859cdd5b5a1bd16d9719054b6fc3 -->

## Temporary copies

Run `python tools/runtime-storage.py <command> --ui-language en` for reproducible work.

- `start "talent review" --purpose development` uses the selected project or an explicit `--source <Components-directory>`. The returned `id` and `path` identify one task by project, purpose, date, sequence and name. Other purposes are `validation`, `offline-test` and `diagnostics`. Keep related copies together. Their integration state lives under the task's `_state` directory.
- Keep deliveries, recovery data and original sources outside the task. Use `pin <id>` for long-term retention and `unpin <id>` to release it. After all readers exit, run `finish <id>` or `finish <id> --failed` for failed or interrupted tasks. Open tasks remain protected.
- Prefer `pin <id> --reason "Keep UI baseline" --reference "External review"`. Repeat `--reference` for additional consumers. If omitted, the reason records manual pinning and purpose. Older pins without a reason show `legacy_unknown`. Access, heartbeat, completion, primary restore and export record timestamps. Observed paths and declared consumers stay separate. Repeated access to the same path can coalesce for five minutes.
- `pin-review` reads task and archive pins, last use, file activity, references, blockers and errors for this project. It checks live routing, project configuration and entry scripts at the workspace, project and runtime roots and one level below runtime. Check external consumers and dynamically assembled paths separately. The first eligible task maintenance pass each week caches results in `.runtime/.storage/pin-reviews`. Review is due after 30 days without activity or a new pin. Times are Unix seconds. Keep unresolved scans, unknown reasons, references and pending probes. Review alone never unpins or deletes anything.
- Keep optional `<project>.history.json` beside the archive pin registry during migration. Review matches `history` by kind and key to distinguish a task from its historical archive with the same ID. Historical evidence leaves usage timestamps unchanged. Review and unpin recheck recorded workspace and project references. Keep entries with missing sources pending investigation.
- `archive-pin <key> --reason "Rollback baseline"` protects one primary snapshot. Migrate the sibling `<workspace>-data/archive-pins/` registry with the workspace. After confirming all readers have stopped and resolving declared references, use `unpin <id>` or `archive-unpin <key>` to release a local pin. Embedded snapshot pins remain immutable. Subsequent task access or primary restore renews released protection. Existing retention and backup checks still apply.
- `list` shows managed records. `usage --inventory` reports historical paths and sources using logical sizes. Links are skipped and incomplete scans are reported in `incomplete`. Historical classifications are for manual review only. Preview with `cleanup --dry-run`. Use `cleanup --apply` to recheck and remove eligible managed directories.
- Cleanup returns the recorded size of all retained entries, including skipped ones, in `projected_bytes`. For current logical sizes, see `measured_bytes` and `measured_over_limit` under `managed.projects` in `usage`. If `measurement_incomplete` is true and known bytes do not exceed the limit, the status is `null`. Measurements inform quota decisions while protected tasks remain ineligible.
- At task start and completion, keep three successes per project and purpose. Above 32 GiB per project, retire older results first, keeping at least the latest success per purpose. Failures stay for seven days. Successful integration fixtures expire immediately. Pinned, busy, modified, recovery and unverified data are protected. Check `projects` and `skipped` for unresolved overages.
- At task start, completion and cleanup, check `quota_bytes`, `pressure` and `excess_bytes` under `cleanup.projects` (directly under `projects` for cleanup). Warnings start at 80%. Above quota, eligible results are reclaimed first. Investigate `quota_incomplete` with `usage --inventory`. Protected work can keep usage above quota.
- In `list` and `usage`, `idle_review` flags unpinned open tasks with no heartbeat or tree changes for at least seven days. Renew long read-only sessions with `heartbeat <id>`. Check processes, script references and recovery needs. Retain or pin uncertain tasks.
- Preview with `archive <id>` and add `--apply` to archive under the sibling `<workspace>-data/archives/<project>/`. Every snapshot has a full manifest. Verified compressed objects under `blobs/` are reused by file SHA-256. Only new contents are stored. Renames, moves and deletions leave other snapshots intact. Keep receipts under `idle/` and manifests under `objects/`. Use `archive-export` for independent backups. A manifest ZIP alone cannot restore the files.
- `archive-compact <new-library>` builds an independent file-deduplicated library from existing archives. Allow space for both copies. The new directory is published after verification, leaving the original library active and unchanged. Check with `archives --library <new-library> --verify` and restore with `restore <key> <new-directory> --library <new-library>`. Compare logical file sizes in `before_bytes` and `after_bytes`.
- The project archive directory is the default library. After migration, reads and writes use its direct child `active-files-v1/` when present. Its `library.json` must match the project directory name and the `files-v1` format. Invalid markers block access. Account for retained ZIPs and independent backups separately. Restore each snapshot and verify the independent backup before switching. Before rollback, reconcile any new snapshots, rebuild and verify the original library, then move the new library intact outside the project archive directory under the storage lock. Never remove just the marker.
- `archives` lists archive keys (`key`), usage and untracked ZIPs for the selected project. `archives --verify` checks ZIPs and their contents. Historical Zstandard archives require Python 3.14+ with Zstandard support. The separate 16 GiB project quota warns at 80%. File sizes include metadata and unknown files, counting shared files once. Task maintenance and `usage` report `archive_usage`. New archives exceeding quota are blocked and the source retained.
- `restore <key> <new-directory>` verifies and restores outside project, runtime and archive roots without overwriting, registering or executing files. New archives restore contents and empty folders. Timestamps do not affect deduplication. Export a complete backup with `archive-export <key> <new-backup-directory>`, preferably on another disk. Restore independently with `restore <key> <new-directory> --backup <backup-directory>`.
- Preview one archive with `archive-cleanup <key> --dry-run`. After checking disuse, external references and backup recovery, run `archive-cleanup <key> --backup <backup-directory> --confirm-unused --apply`. Registered, pinned, still present, unverified and ambiguous items remain protected. Shared manifests and file objects are released only after the last reference is removed.
- Recheck with `retire <id>`. Run `retire <id> --apply --confirm-inactive` only after all readers exit and external references are cleared. Renewed activity, pins, locks, pending probes and verification failures block retirement. Automatic cleanup preserves unconfirmed tasks and all archives.
- Passing a registered task path to `sc2.py`, opening a project inside a task or accessing it through MCP renews the task. Heartbeat writes coalesce for five minutes. Reuse cancels a release immediately. Listing projects does not renew tasks. Pin or manually renew long read-only sessions in external applications.
- Task start, completion and `cleanup --apply` check idle tasks after normal retention, processing at most one per project per pass. At or above 80% usage, archive idle copies and keep unconfirmed originals. Preview `automatic` with `cleanup --dry-run` and inspect `archives`, `removed` and `skipped` after execution.
- Use `finish` for ordinary delivery. For deferred archiving and reclamation, verify all readers, writers, external references and recovery needs are cleared, then use `release <id> --confirm-inactive` instead to record the current snapshot. After seven days since the last activity, maintenance prioritizes archiving, verifying and reclaiming released snapshots even below the warning threshold. Renewal, pinning and unpinning cancel release. Changed content, incomplete checks or insufficient space preserve the original.
- Validated standalone packages release their assembly immediately. Runtime probes retain it until terminal state to support deferred launches. Builds with runtime markers are never reused. Existing project IDs and historical artifact paths remain valid.

The suite owns reusable rules, tools, skills and references. Project facts follow the project data directory; generated files belong under runtime/.

## Location and initialization

`python tools/project-paths.py` returns documentation, ledger, index, report and temporary paths without creating them. Without a project, project paths are null and reference indexes use the sibling `<suite-name>-data/reference/`.

`python tools/init-project.py "<primary.SC2Mod>"` records a sibling `<mod-name>.agent` by default. Override with --project-data-dir. Relative project.data_dir resolves against the suite; prefer relative paths on the same drive. Initialization writes local configuration without creating empty project data directories.

Reinitializing the same project preserves an explicit data directory; switching project derives a new one. Editing copies retain the selected project's ownership. Data must be outside the suite and SC2Mod/SC2Map Components. Invalid config/write errors stop; do not fall back to suite wiki/.

| Content | Location | Create when |
|---|---|---|
| Project design | docs/design/ | Durable design facts exist |
| Mechanism contracts | docs/implementation/ | Project-specific contracts exist |
| Sources | docs/sources.md | Design material is ingested |
| Cross-session issues | docs/issues.md | Continued tracking is needed |
| Indexes | runtime/catalog/ | An actual build occurs |
| Playtest reports | runtime/reports/bugreport.txt | Extraction is requested |
| Temporary research | runtime/tmp/ | Staging is needed |

Use the [issue template (Chinese original)](../../wiki/implementation/bug-reports/latest.md) (English original). Small edits do not require new ledgers/logs. Topics describe current agreements; Git/chat preserve history. Version project docs, not runtime/.

On first actual creation, tools exclusively create a .gitignore containing runtime/; preserve existing files. Agents saving project docs follow the same convention. If an existing ignore file lacks runtime/, report or supplement it within authorization; do not replace its rules.

Catalog build/query share defaults; --out/--db/--graph remain explicit overrides. Other target indexes belong beside that component; query them explicitly. Legacy suite indexes remain untouched and can be inspected as history; rebuild the new default when needed.

--ledger explicitly checks an existing ledger; --target selects a component's ledger and is mutually exclusive. Missing default ledgers are skipped; missing explicit ledgers fail. Editing copies retain project data ownership. Pure docs scope checks suite docs/skills; mod/all includes the actual target ledger. Do not automatically move/delete historical backups, reports, indexes or unowned material.

## Reviewing local caches

Save the JSON from \`python tools/runtime-storage.py audit\` as UTF-8. Preview with \`cleanup --manifest FILE --dry-run\`. Use \`--apply\` to recheck and remove only unchanged bytecode older than one day with source present under tools or skills. Historical trees and managed tasks are separate totals. Never remove a shared texture from a test map based on a duplicate hash.
