# Static Validators, Scope Caveats, Packed Archives & XSD

Detailed behavior and caveats for the workspace static validation suite and archive tools.

## `test-suite.py` Breakdown & Scope Caveats

`test-suite.py` reads `agent-config.json`, resolves the configured primary mod, prints both config and exact target, and fails closed if no mod is found. It follows `validation.include_dependencies` and `validation.exclude_mods` with `--primary-only`, `--include-dependencies`, and repeatable `--exclude-mod` overrides. Runs:
- Tool unit tests (`tools/tests/test_*.py`)
- `validate-agent-config.py` — portable config, primary-mod, and recursive component-dependency checks
- `validate-mod.py` — XML schema + Galaxy syntax for primary mod and selected dependencies
- `sc2-trigger-query.py check` — primary GUI definitions and complete active dependency closure (unpruned by catalog exclusions or `--primary-only`; missing evidence fails; targets without GUI definitions report `not_applicable`)
- `sc2_gui_audit.py` — GUI script audit against baseline
- `audit-actor-and-card-integrity.py` — primary-mod command card slot collisions (legacy filename; no Actor binding claim)
- `audit-gamestrings-anchors.py` — primary-mod localization anchor checks
- `audit-issue-lifecycle.py` — issue ledger gate/evidence audit
- `audit-skill-frontmatter.py`, `check-doc-links.py`, `audit-doc-translations.py` — documentation & skill checks

### Targeted Static Checks (PowerShell)
```powershell
python tools/test-suite.py
python tools/validate-mod.py
python tools/audit-actor-and-card-integrity.py
python tools/audit-gamestrings-anchors.py
python tools/check-doc-links.py
```
For a one-off component without switching project selection, pass `--mod-dir "<actual Components path>"`.

### Critical Scope Caveats
- Without a configured `project.primary_mod`, `test-suite.py` fails closed rather than guessing a historical campaign target; `SC2_MODS_PATH` and sibling discovery only supply candidate roots.
- Dependency validation follows `validation.include_dependencies` / `validation.exclude_mods`. Localization and command-card audits remain primary-mod scoped because naive per-dependency checks do not model inherited strings.
- Confirm the printed target and scanned file counts. Never present a zero-exit static run as `Editor accepted` or `packaged runtime passed`.

## Individual Tool Contracts

- **`validate-mod.py`:** Formal W3C XSD validation on GameData XML (`tools/schemas/sc2-xsd/Catalog.xsd` via `lxml` or `xmllint`; missing backends fail); UI layout XML parsing + ASCII/root checks (`SC2Layout.xsd` is reference-only); ASCII-only XML comment/attribute checks and rejection of comment-only catalogs; pattern-based Galaxy checks (variable placement, include paths, ASCII, compatibility policy — does not compile Galaxy).
- **`inspect-mod-dependencies.py`:** Recursively follows registered dependency metadata from the actual target, preserving info source and declaration ordinals. Known SC2 rules confirm Core first and component precedence; XML merge ordering remains separate. Cycles, missing references, and escapes fail. Local components take priority; missing official components may resolve from a verified cache. Pass `--mods-dir`, `--campaigns-dir`, and `--official-cache` for one-off targets ([official-casc-cache.md](../../../wiki/reference/official-casc-cache.md)).
- **`audit-actor-and-card-integrity.py` (effective mode details):** Inspect component errors, dependency coverage, and each collision reason. `confirmed_conflict` means distinct mounted, declared commands with no resolved `Show` gate or recognized state distinction (exit 1 even without `--strict`). Check native slot reasons before editing (attack/search and queue/construction cancel are shared layouts). Progress rally during merge, competing spell cancels, and cancel/burrow priority require runtime evidence (`needs_runtime`, fails under `--strict`). `intentional_overlap` marks a recognized pattern without proving reverse transitions; keep audit results and observed client outcomes separate.
- **`audit-gamestrings-anchors.py`:** Checks active catalog `Name`/`Tooltip`/`Description` references against `GameStrings.txt`. Use `--fill` only after read-only confirmation to restore missing keys from `ObjectStrings.txt` after an Editor save.

## Packed Components (MPQ Archives)

Queries and read-only checks accept MPQ components and Components directories through the shared reader while preserving original archive/member provenance (ordinary queries never convert sources). Editing, deployment, and string `--fill` require a Components directory. Use explicit conversion commands ([archive guide](../../../tools/README.md#打包组件与格式转换)): preview first, add `--apply` to write; `--in-place` retains a verified backup, and `restore` retains the displaced version. Test conversions on disposable copies.

## XSD Schemas & Source Caveats

- Bundled in `tools/schemas/sc2-xsd/`: `Catalog.xsd` (enforced by `validate-mod.py` and bound in `.vscode/settings.json`) and `SC2Layout.xsd` (IDE/reference only).
- **Source caveats:** Always use `audit-gamestrings-anchors.py` (`check-doc-links.py` blocks removed legacy commands). Current tools share `sc2_paths.py`, propagate `--mod-dir`, and fail closed when no target is found.
