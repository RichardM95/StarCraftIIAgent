# Issue tracking

[中文](issue-tracker.md)
<!-- translation-source: docs/agents/issue-tracker.md; sha256: d13de5e5d36e02f840b39d9f17410073b63853cb86eeeda524788c2f0a6c2891 -->
## Offline-first validation

Ordinary checks launch neither the Editor nor the game. Map runtime tests prefer `sc2_validate_run_test`: offline generation, checking, packaging, direct game launch, Bank and incremental-log collection. Use the Editor only for unsupported structures, required native saves or specific Editor acceptance, explaining the reason first. See [offline testing](../../wiki/guides/offline-testing.en.md) for routing and evidence.

`Editor accepted` is an optional branch. An offline run may advance from `static validation passed` directly to scoped `packaged runtime passed`, without claiming Editor acceptance. Ledgers with `Validation Route: offline` require `Offline Validation` and runtime evidence; legacy ledgers default to `editor`.


Track cross-session issues in the active project data's docs/issues.md. Locate it with `python tools/project-paths.py`; use the [issue template (Chinese original)](../../wiki/implementation/bug-reports/latest.md) (English original). Complete small edits directly without mandatory bookkeeping.

For long acceptance tasks, keep one optional `Resume Checkpoint` per issue. Record the candidate identity and relevant member fingerprints, passed scenarios and evidence, the next required test and any current blocker. On resumption compare the target and evidence-bound inputs before reusing a result. Recheck scenarios affected by changes and update the checkpoint.

Use exact stages: reported → root cause confirmed → source fixed → static validation passed → Editor accepted → packaged runtime passed. Record reproduction, cause, repair and validation evidence appropriate to the gate. Static results never substitute for Editor/game evidence.

Before numeric edits check local entry, parent, dependencies and intended override. For UI text identify the effective surface/key. Move durable contracts into project topics instead of a chronological ledger.

Extract game logs when requested/authorized, into runtime/reports/bugreport.txt; without a project pass --output. Original logs remain read-only. Default missing ledgers are skipped; explicit --ledger must exist. --target selects the actual component's data and is mutually exclusive with --ledger. Editing copies retain project ownership. Unified checks pass the actual target. Evidence gates are in [feedback](../../wiki/implementation/testing-feedback-workflow.en.md#required-outcome-wording).
