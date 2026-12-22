---
name: sc2-tools-validation
description: Choose and verify StarCraft II validation for an explicit component. Use for static checks, offline packaging and runtime tests, playtest evidence and acceptance status. 用于静态校验、离线打包直启测试、游戏日志提取与验收门禁判定。
---

# SC2 Tools & Validation

Check the repository’s bundled SC2Compiler core with `python tools/sc2.py compiler --ui-language en`. For missing or damaged source, use `--repair` in a Git checkout or follow [workspace recovery](../../setup.en.md#environment-recovery) before retrying Galaxy validation.

Preserve [restricted test evidence](../../wiki/guides/offline-testing.md) across retries and recovered sessions. A restricted package can provide observations only. Require a fresh validated package before recording full acceptance.

Use `python tools/sc2.py rules --json` to discover checkers and required inputs, and run `check --rule ID` with the indicated inputs. Review results require interpretation and manual rules require external evidence. Language selection follows [AGENTS.md](../../AGENTS.md).

For disposable validation copies, follow [task storage](../../docs/agents/project-data.en.md#temporary-copies). Reuse the registered task, check automatic maintenance results on start and completion, and renew external readers. Keep unresolved probes and uncertain references. Only release a snapshot for deferred archival after verifying all use has ended.

## When to Use

Choose the validation route based on the evidence needed:

| Request | Validation route |
|---|---|
| Change player text and check its keys | Verify the selected component and locale statically. |
| Verify gameplay in an isolated map | Run the packaged scenario through `sc2_validate_run_test` and check its assertions. |
| Open or re-save native Components, or verify an Editor operation | Use [sc2-editor-handoff](../sc2-editor-handoff/SKILL.md) for the required native steps. |

For project selection, use [project-initialization.en.md](../../wiki/guides/project-initialization.en.md). For field values and dependencies, use [sc2-catalog-xml](../sc2-catalog-xml/SKILL.md) and the [Catalog CLI reference](../../tools/README.en.md#catalog-and-gui-queries). For deployment, see [editor-handoff.en.md](../../wiki/guides/editor-handoff.en.md) and [deployment CLI](../../tools/README.md#3-部署与游戏测试错误提取).

## Quick Decision Guide

Compare Components or MPQ files with `diff-dep --semantic --baseline A --current B`. After a rename, run `ref-check` against the backup before marking the mapping done ([SC2 CLI](../../tools/README.en.md#dependency-conflicts-and-renames)).

| If you need to... | Run this command |
|---|---|
| **Verify target mod edits** | `python tools/test-suite.py [--mod-dir <path>] [--primary-only]` |
| **Check only tools, docs, or mod** | `python tools/test-suite.py --scope tools|docs|mod` |
| **Validate GameData XML & Galaxy** | `python tools/validate-mod.py` |
| **Inspect recursive mod dependencies** | `python tools/inspect-mod-dependencies.py` |
| **Diagnose / preview unpack a packed component** | `python tools/sc2-archive.py probe "<packed>"` · `unpack "<src>" --output "<new>"` |
| **Check / restore GameStrings anchors** | `python tools/audit-gamestrings-anchors.py` (add `--fill` only after read-only confirmation) |
| **Check terrain operation coverage** | `python tools/sc2-terrain.py --ui-language <language> capabilities` |
| **Check offline GUI generation coverage** | `sc2_trigger_coverage` with `check_static=true` or `python tools/sc2.py coverage --ui-language <language> --target "<map-or-mod>" --check-static --compact`. Static checks use the resident service automatically on Windows. Use `--stats` to inspect reuse and `--no-cache` for an independent rebuild ([coverage guide](../../wiki/guides/trigger-pipeline.md#b98370-覆盖诊断与扩展边界)) |
| **Audit command cards** | `python tools/audit-actor-and-card-integrity.py` |
| **Extract playtest errors & logs** | `python tools/extract-playtest-bugreport.py` |
| **Check documentation links** | `python tools/check-doc-links.py` |
| **Audit issue lifecycle labels/evidence** | `python tools/sc2.py issues` |

## Focused readback

- **One existing text entry:** Verify target component, locale, string table, and actual consumer. Edit and read back that key, check the diff, preserve placeholders/markup, and report before/after text.
- **One basic unit field:** Verify unit, current effective value, and source. Edit target override, parse changed XML, query new effective value, and report before/after values.
- **Shared key or parent:** Trace affected consumers before editing the shared source and check only the extra scope that matters.

Focused readback completes a local source-only change. Broader static checks, packaging, Editor, game runs, and separate acceptance reports are reserved for requests or impacts that warrant them. Follow [workspace execution levels](../../AGENTS.md#独立工作区与按需执行).

### `audit-actor-and-card-integrity.py`

Use `--mode quick` for local XML checks (empty pages, coordinate-only additions, cleared Undefined buttons, slot collisions, attack button displacement) and `--mode effective` for inherited cards and dependency-backed observations (add `--json` for structured output). `confirmed_conflict` returns exit code 1 even without `--strict`; `needs_runtime` also fails under `--strict`; `intentional_overlap` still does not prove reverse transitions. Follow [Catalog workflow](../sc2-catalog-xml/SKILL.md#production--command-card-workflow) and [command-card evidence](../../wiki/guides/offline-testing.en.md#command-card-evidence). Full effective-mode rules are in [references/validator-tools-reference.md](references/validator-tools-reference.md).

## Target selection and evidence

For commands and transformations, separate order acceptance, resulting state, and visible UI ([runtime evidence checklist](../../wiki/guides/offline-testing.md#实机证据边界)). Leave user-controlled test windows untouched until handed back.

For [isolated test maps](../sc2-map-triggers/references/gui-first.md#test-maps), Custom Script may drive inputs and collect results without separate approval. Distinguish test-driver calls from production GUI/data paths actually executed; verify the clean candidate excludes the driver before delivery. A scripted simulation alone cannot validate its production replacement.

### Multi-item delivery

Keep a short working list keyed to user requests; apply corrections to the relevant item. On “continue”, recover pending work and last valid evidence, then finish authorized steps. Recheck only evidence invalidated by changed inputs. A new finding can justify reassessing a deferred item, but never reinstates permission for a cancelled action.

For each item, distinguish these facts (group identical outcomes):
- **Candidate** — isolated copy and what changed there.
- **Source** — readback of the requested change in the configured editable component (a passing candidate alone leaves integration open).
- **Deployment** — for `workspace_copy`, verify deployed target members; for `in_place`, report edited source and mark separate deployment inapplicable unless required.
- **Acceptance** — match observations to scenario and artifact; keep exact [issue stages](../../docs/agents/issue-tracker.en.md) and report gaps or blockers.

For injected navigation or setup, apply [command card evidence](../../wiki/guides/offline-testing.en.md#command-card-evidence) and [archived scenario checks](../../docs/agents/retrospective.en.md#scenario-checks).

## Offline-first routing

Follow [offline testing](../../wiki/guides/offline-testing.md) for packaging, runtime evidence, and generator failures. Default to offline generation, static checks, and task-required runtime acceptance. On `trigger_generation_unsupported`, confirm file, node, and active definition, then attempt an evidence-backed generator extension with a minimal failing regression before falling back to Editor handoff (`agent-desktop` → `computer-use`). Explicit native requests and specific Editor acceptance go directly to handoff; stop once offline evidence suffices.

## Specialist Reference Guides (load on demand)

- **Static validators, scope caveats, packed archives & XSD:** [references/validator-tools-reference.md](references/validator-tools-reference.md) — `test-suite.py` step breakdown and scope caveats, `validate-mod.py`, `inspect-mod-dependencies.py`, packed MPQ archive conversion rules, detailed `audit-actor-and-card-integrity.py` classification, `audit-gamestrings-anchors.py`, and XSD schemas.
- **Offline probes, playtest logs, issue checkpoints & failure recovery:** [references/offline-probes-and-playtest.md](references/offline-probes-and-playtest.md) — `sc2_probe_run` / `sc2_probe_result`, `ui_requirements`, gameplay assertions, `extract-playtest-bugreport.py`, `Resume Checkpoint` ledger triage, and `os error 206` patch recovery.
