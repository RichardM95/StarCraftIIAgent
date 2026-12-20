# Offline Probes, Playtest Logs, Issue Checkpoints & Recovery

Detailed workflows for offline runtime probe recovery, playtest log extraction, cross-session issue checkpoints, and patch failure recovery.

## Offline Probes & UI Requirements

- **Packaged UI scenarios:** Declare button IDs, expected icons, standalone icons, and layouts through `ui_requirements`, and resolve reported members before runtime. Use the [handoff evidence format](../../../wiki/guides/offline-testing.md#验收记录) to report the exact component tested, observed player action and outcome, and remaining acceptance steps.
- **After fixing a build failure:** Regenerate and validate the affected candidate against the new input fingerprints.
- **Launch-only blocker (`resume_available: true`):** Once the launch environment is ready and source, active dependencies, build manifest, and archive still match, run `sc2_probe_run` with the original `probe_id`. If any identity changed or inputs are reported stale, prepare and validate a fresh candidate.
- **Already-started runs:** Collect evidence via `sc2_probe_result` with the original `probe_id`. Read the reported phase, error code, and reason before choosing recovery.
- **Gameplay assertions:** For reward grants or command effects, record actual counts with the [gameplay probe](../../../wiki/guides/offline-testing.md#玩法断言) and report the resulting assertion scope.

## Playtest Bug Extraction

- **`extract-playtest-bugreport.py` (and `.ps1`):** Extracts alerts and script errors from StarCraft II `GameLogs` into `<project-data>/runtime/reports/bugreport.txt`. Verify the log source path before extraction.

## Issue Lifecycle & Cross-Session Checkpoints

- Follow [testing-feedback-workflow.md](../../../wiki/implementation/testing-feedback-workflow.md) for acceptance gates and [editor-handoff.md](../../../wiki/guides/editor-handoff.md) for Editor/game steps.
- Ledger checks take `--target` for the actual component or explicit `--ledger` (mutually exclusive). Missing project ledgers skip; explicit missing ledger files fail.
- Use `python tools/sc2.py record --query KEY` for source lines and `python tools/sc2.py issues --issue ISSUE-056` for one exact ID; reserve full ledger checks for project-wide acceptance.
- **Cross-session resumption:** Read the active issue's `Resume Checkpoint` before rebuilding or launching. Compare the candidate's relevant members and dependencies with saved evidence, carry forward matching scenarios, recheck affected ones, and record the next required test or exact launch blocker ([issue-tracker.en.md](../../../docs/agents/issue-tracker.en.md)).

## Tool Failure Recovery

If a patch helper or tool reports `os error 206` or string replacement errors:
- Use exact text replacement
- Preserve UTF-8 encoding and line endings
- Run the affected scope (`--scope tools|docs|mod`) or matching regression to verify

## Further Reference

- `tools/README.md` — full tooling guide
- `wiki/implementation/agent-context-efficiency.md` — context efficiency guidelines
- `wiki/guides/multi-pc-setup.md` — multi-PC setup & IDE config
