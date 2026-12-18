---
name: sc2-tools-validation
description: Choose and verify StarCraft II validation for an explicit component. Use for static checks, offline packaging and runtime tests, playtest evidence and acceptance status.
---

# SC2 Tools & Validation

Use `python tools/sc2.py rules --json` to discover checkers and required inputs. Run `check --rule ID` with the indicated inputs. Review results require interpretation and manual rules require external evidence. Keep scope checks for cross-cutting changes.

## User language

Follow [the shared language policy](../../wiki/guides/agent-language.en.md). Read the personal preference only when needed; explicit user language wins, then a fixed preference, the user's natural language, and system language. Pass the chosen `--ui-language en` or `--ui-language zh-CN` to public tools. Keep skill IDs, commands, object IDs and lifecycle labels unchanged. UI language is independent of SC2 `--locale`; explain original technical references in the user's language. Do not create duplicate translated skills.

## When to Use

Choose the route based on the evidence needed.

| Request | Validation route |
|---|---|
| Change player text and check its keys | Verify the selected component and locale statically. |
| Verify gameplay in an isolated map | Run the packaged scenario through `sc2_validate_run_test` and check its assertions. |
| Open or re-save native Components, or verify an Editor operation | Use [sc2-editor-handoff](../sc2-editor-handoff/SKILL.md) for the required native steps. |

For project selection, use the [initialization guide](../../wiki/guides/project-initialization.en.md). For field values and dependencies, use [sc2-catalog-xml](../sc2-catalog-xml/SKILL.md) and the [Catalog CLI reference](../../tools/README.en.md#catalog-and-gui-queries). For deployment, follow the [source and deployment workflow](../../wiki/guides/editor-handoff.en.md) and the [deployment CLI reference](../../tools/README.md#3-部署与游戏测试错误提取).

## Quick Decision Guide

Compare Components or MPQ files with `diff-dep --semantic --baseline A --current B`. Review ordered changes, parse warnings and truncated results. After a rename, run `ref-check` against the backup before marking the mapping done. See [SC2 CLI](../../tools/README.en.md#dependency-conflicts-and-renames).

| If you need to... | Run this command |
|---|---|
| **Verify target mod edits** | `python tools/test-suite.py [--mod-dir <path>] [--primary-only]` |
| **Check only tools, docs, or mod** | `python tools/test-suite.py --scope tools|docs|mod` |
| **Validate GameData XML & Galaxy** | `python tools/validate-mod.py` |
| **Inspect recursive mod dependencies** | `python tools/inspect-mod-dependencies.py` |
| **Diagnose a packed component** | `python tools/sc2-archive.py probe "<packed.SC2Mod>"` |
| **Preview unpacking to Components** | `python tools/sc2-archive.py unpack "<source>" --output "<new target>"` |
| **Check GameStrings / localization anchors (read-only)** | `python tools/audit-gamestrings-anchors.py` |
| **Restore anchors after Editor save (writes files)** | `python tools/audit-gamestrings-anchors.py --fill` |
| **Check terrain operation coverage** | `python tools/sc2-terrain.py --ui-language <language> capabilities`; load [sc2-terrain-editing](../sc2-terrain-editing/SKILL.md) before map writes |
| **Check offline GUI generation coverage** | Run `sc2_trigger_coverage` for a registered project or `python tools/sc2-trigger-coverage.py --ui-language <language> --target "<map-or-mod>"` for explicit targets. Read `input_errors` and `gaps`, then use `--check-static` when the task also requires in-memory static checking. Report acceptance only with the corresponding evidence. [Coverage guide](../../wiki/guides/trigger-pipeline.md#b98370-覆盖诊断与扩展边界) |
| **Audit command cards** | `python tools/audit-actor-and-card-integrity.py` |
| **Extract playtest errors & logs** | `python tools/extract-playtest-bugreport.py` |
| **Check documentation links** | `python tools/check-doc-links.py` |
| **Audit issue lifecycle labels/evidence** | `python tools/sc2.py issues` |

## Focused readback

- **One existing text entry.** Verify the target component, locale, string table and actual consumer of the key. Edit and read back that key, check the diff, and preserve any placeholders or markup. Report the changed text and readback result.
- **One basic unit field.** Verify the unit, current effective field value and source. Edit the target override, parse the changed XML, and query the new effective value. Reuse verified evidence for unchanged inputs. Report the unit, field and before/after values.
- **Shared key or parent.** Trace the affected consumers before changing the shared source. Check only the extra scope that matters to the request.

Focused readback completes a local source-only change. Broader static checks, packaging, Editor, game runs, model evaluations and separate acceptance reports are reserved for a request or impact that warrants them. Use offline runtime for in-game evidence and Editor handoff for a required native operation.

## Pre-Flight Linters & Testing

### `test-suite.py` (select the affected scope)
Unified pre-flight suite. It reads `agent-config.json`, resolves the configured primary mod, prints both the config and exact target, and fails if no mod is found. It follows `validation.include_dependencies` and `validation.exclude_mods`; use `--primary-only`, `--include-dependencies`, or repeatable `--exclude-mod` for one-run overrides. Runs:
- tool unit tests
- `validate-agent-config.py` — portable config, primary-mod, and recursive component-dependency checks
- `validate-mod.py` — XML schema + Galaxy syntax for the primary Mod and selected dependencies
- `sc2-trigger-query.py check` — primary GUI definitions and their complete active dependency closure, without a reference index; pass `--mods-dir` / `--campaigns-dir` for explicit roots. Catalog exclusions and `--primary-only` do not prune this closure. Missing evidence fails; confirmed targets without GUI definitions report `not_applicable`.
- `audit-actor-and-card-integrity.py` — primary-Mod command card slot collisions (legacy filename; no Actor binding claim)
- `audit-gamestrings-anchors.py` — localization anchor checks
- `check-doc-links.py` — broken Markdown links

Use `--scope tools|docs|mod` or a focused regression for local changes. Validate actual component edits before Editor handoff. Cross-module changes and full acceptance follow [workspace execution levels](../../AGENTS.md#独立工作区与按需执行). Read-only queries do not require this suite.

### `validate-mod.py`
Comprehensive static checks:
- Formal W3C XSD schema validation on GameData XML (`tools/schemas/sc2-xsd/Catalog.xsd`) using `lxml` or `xmllint`; missing backends fail validation
- UI layout XML parsing plus engine-compatible root, top-level child, and ASCII checks; `SC2Layout.xsd` is reference-only because it does not cover all Editor output
- ASCII-only XML comment/attribute checks and rejection of comment-only catalogs
- Pattern-based Galaxy checks for variable placement, include paths, non-ASCII characters and workspace compatibility policy; these checks do not compile Galaxy

### `inspect-mod-dependencies.py`
Starts from the actual target and recursively follows registered dependency metadata. Preserve the registered info source and declaration ordinals. Dependency postorder preserves declarations. Known SC2 rules confirm Core first and component dependency precedence; XML field merge ordering remains separate. Includes resolve relative to the including file; cycles, missing references and escapes fail. Local components take priority; missing official components may come from a matching verified cache. Unresolved engine/Battle.net references remain partial. Use `--mods-dir`, `--campaigns-dir` and `--official-cache` for a one-off target; see [dependency and CASC evidence](../../wiki/reference/official-casc-cache.md).

### Packed components

Queries and read-only checks accept MPQ components and Components directories through the shared reader. Preserve original archive/member provenance; ordinary queries do not convert the source. Editing, deployment and string `--fill` require a Components directory. Use explicit conversion commands from the [archive guide](../../tools/README.md#打包组件与格式转换): preview first, add `--apply` for writes; `--in-place` retains a verified backup, and `restore` retains the displaced version. Test conversions on disposable copies.

### `audit-actor-and-card-integrity.py`
Use `--mode quick` for local XML checks on empty pages, coordinate-only additions, cleared Undefined buttons, slot collisions and attack button displacement. Malformed entries fail the default audit. Use `--mode effective` for inherited cards and dependency-backed observations. Add `--json` to either mode for structured output.

In effective mode, check component errors, dependency coverage and each collision's reason. `confirmed_conflict` means distinct mounted, declared commands with no resolved Show gate or recognized state distinction. Check native slot reasons before editing. Attack/search and queue/construction cancel are shared layouts. Progress rally during merge, competing spell cancels and cancel/burrow priority need runtime evidence. Verify the active command, cancellation and restoration on the same slot. It returns exit code 1 even without `--strict`. Native state can still determine the displayed command. `needs_runtime` also fails under `--strict`. `intentional_overlap` identifies a recognized pattern, without proving the reverse transition works. Keep the audit result and the observed client outcome separate.

Follow [the Catalog workflow](../sc2-catalog-xml/SKILL.md#production--command-card-workflow) and [command-card evidence requirements](../../wiki/guides/offline-testing.en.md#command-card-evidence).

### `audit-gamestrings-anchors.py`
Checks active catalog `Name`/`Tooltip`/`Description` string references against `GameStrings.txt`. Use `--fill` to restore missing keys from `ObjectStrings.txt` after an Editor save.

## Playtest Bug Extraction

### `extract-playtest-bugreport.py` (and `.ps1`)
Extracts alerts and script errors from StarCraft II `GameLogs` into a clean report (`<project-data>/runtime/reports/bugreport.txt`). Run after playtesting to triage runtime issues.

## XSD Schemas

Bundled in `tools/schemas/sc2-xsd/`:
- `Catalog.xsd` — GameData XML schema
- `SC2Layout.xsd` — UI layout IDE/reference schema; not enforced by `validate-mod.py`

VS Code workspace settings (`.vscode/settings.json`) bind `Base.SC2Data/GameData/*.xml` to `Catalog.xsd` for real-time diagnostics.

## Tool Failure Recovery

If a patch helper or tool reports `os error 206` or string replacement errors:
- Use exact text replacement
- Preserve encoding/newlines
- Run the affected scope or regression to verify

## Reference

- `tools/README.md` — full tooling guide
- `wiki/implementation/agent-context-efficiency.md` — context efficiency guidelines
- `wiki/guides/multi-pc-setup.md` — multi-PC setup & IDE config

## Target selection and evidence

For commands and transformations, separate order acceptance, resulting state and visible UI. Use the [runtime evidence checklist](../../wiki/guides/offline-testing.md#实机证据边界). Leave a user-controlled test window untouched until the user hands it back.

For [isolated test maps](../sc2-map-triggers/references/gui-first.md#test-maps), Custom Script may drive inputs and collect results without separate approval. Identify which calls belong to the test, which production GUI or data path actually ran, and what was observed. Before delivery, verify that the clean candidate excludes the driver and still matches the tested implementation. A scripted simulation alone cannot validate its production replacement.

### Multi-item delivery

Keep a short working list keyed to the user's requests. Apply corrections to the relevant item. On “continue”, recover pending work and the last valid evidence, then finish authorized steps. Recheck only evidence invalidated by changed inputs. A new finding can justify reassessment of a deferred item. It does not reinstate permission to perform a cancelled action.

For each item, distinguish these facts. Group identical outcomes in the reply.

- **Candidate** — identify the isolated copy and what changed there.
- **Source** — read back the requested change in the configured editable component. A passing candidate alone leaves integration open.
- **Deployment** — for a workspace copy, verify the deployed target against the intended members. For in-place edits, report the actual edited source and mark any separate deployment as inapplicable unless required.
- **Acceptance** — match observations to the requested scenario and artifact. Keep the existing [issue stages](../../docs/agents/issue-tracker.en.md) and report gaps or blockers alongside the affected item. A focused source readback can satisfy a source-only request.

For injected navigation or setup, apply [command card evidence](../../wiki/guides/offline-testing.en.md#command-card-evidence). Use the [archived scenario checks](../../docs/agents/retrospective.en.md#scenario-checks) when revising these workflows.

### Targeted Static Checks (PowerShell)
```powershell
python tools/test-suite.py
python tools/validate-mod.py
python tools/audit-actor-and-card-integrity.py
python tools/audit-gamestrings-anchors.py
python tools/check-doc-links.py
```
These commands use the configured source. For a one-off component, add `--mod-dir "<actual Components path>"`; this does not switch project selection.

### `test-suite.py` Scope Caveats (critical)
- `test-suite.py` accepts `--mod-dir` and otherwise resolves the configured `project.primary_mod`; `SC2_MODS_PATH` and sibling-layout discovery only supply candidate roots. With no configured project name it fails closed instead of guessing an AeonOfIhanrii target. It passes the resolved absolute target to every mod-aware subtool.
- Dependency content validation follows `validation.include_dependencies` and `validation.exclude_mods` in `agent-config.json`, with the documented command-line overrides. Read the printed target and selected scope; do not assume all dependencies are scanned. Localization and command-card audits remain primary-Mod scoped because naive per-dependency localization checks do not model inherited strings.
- The suite now fails when no target mod exists, and `validate-mod.py` reports scanned file counts. Still confirm the printed target is the intended component directory.
- Use [the command-card audit](#audit-actor-and-card-integritypy) for affected forms. Classify findings by mode and reason before deciding whether to change a layout.
- Do not present a zero-exit run as Editor or packaged-runtime acceptance — the suite remains a static rule set.

### Issue Lifecycle & Feedback

Follow the [feedback workflow](../../wiki/implementation/testing-feedback-workflow.md) for gates and evidence, and the [handoff checklist](../../wiki/guides/editor-handoff.md) for Editor/game steps. Ledger checks take `--target` for the actual component, or explicit `--ledger` (mutually exclusive). Missing project ledgers skip; explicit missing ledger files fail. Verify the log source path before extraction.

Use `python tools/sc2.py record --query KEY` for source lines and `python tools/sc2.py issues --issue ISSUE-056` for one exact ID. Keep full ledger checks for project-wide acceptance. When resuming a cross-session acceptance task, read the active issue's `Resume Checkpoint` before rebuilding or launching. Compare the candidate's relevant members and dependencies with the saved evidence. Carry forward matching scenarios, recheck affected ones, and record the next required test or exact launch blocker. Use the [issue tracking workflow](../../docs/agents/issue-tracker.en.md) for the optional field.

### Source Caveats (from `source-caveats.md`)
- **Localization tool:** Use the existing `audit-gamestrings-anchors.py`; documentation tool references are checked automatically by `check-doc-links.py` so removed legacy commands do not reappear unnoticed.
- **Validation scope:** Older tool versions silently passed when no mod was scanned. Current tools share `sc2_paths.py`, accept/propagate `--mod-dir`, and fail closed when discovery finds no target.

## Offline-first routing

Follow [offline testing](../../wiki/guides/offline-testing.md) for packaging, runtime evidence and generator failures. Default to offline generation, checks and task-required runtime acceptance. For `trigger_generation_unsupported`, confirm the file, node and active definition, then attempt an evidence-backed generator extension with a minimal failing regression. Validate the affected project and existing project fixtures before resuming offline generation and acceptance. Keep dependency, reference, source and environment failures in their own diagnostic phase. If evidence is insufficient, the repair remains blocked, or a native sample is required, record the concrete blocker and use the Editor handoff for that step; return to offline work once the gap is resolved. Explicit native requests and specific Editor acceptance may go directly to the handoff. Its controller order is `agent-desktop` → `computer-use`, with no desktop step after sufficient offline acceptance.

For a packaged UI scenario, declare its button IDs and expected icons, standalone icons and layouts through `ui_requirements`. Resolve reported members before runtime. Use the [handoff evidence format](../../wiki/guides/offline-testing.md#验收记录) when reporting the exact component tested, observed player action and outcome, and remaining acceptance steps.

- After fixing a dependency or editable source for a failed build, regenerate and validate the affected candidate against the new input fingerprints.
- If only launch was blocked and `resume_available` is true, use `sc2_probe_run` with the original `probe_id` once the launch environment is ready and the source, active dependencies, build manifest and archive still match. If any identity changed or the tool reports stale inputs, prepare and validate a fresh candidate.
- When the run has already started, collect its evidence with `sc2_probe_result` using the original `probe_id`. Read the reported phase, error code and reason before selecting a recovery action.

For reward grants or command effects, record actual counts with the [gameplay probe](../../wiki/guides/offline-testing.md#玩法断言) and report the resulting assertion scope.
