# Custom campaign tools

[中文](README.md)

For asset providers, cross-file references, change impact and Galaxy calls, run `python tools/sc2-local.py --ui-language en graph --help`. See the [SC2Graph guide (Chinese)](../wiki/guides/sc2graph.md) and use per-action help such as `graph search --help`.

Maintenance helpers, static checks, bounded Catalog/GUI queries and test entry points. Paths come from agent-config.json and resolve relative to the workspace. Explicit targets win; SC2_MODS_PATH is a fallback only without a configured primary. Missing configured sources never fall back to same-name copies. workspace_copy requires source_mod. Dependency source-lint scope follows validation.include_dependencies/exclude_mods or explicit overrides; loading resolution is separate.

Terrain Module tools: `python tools/sc2-terrain.py --ui-language en capabilities` shows basic drawing requirements, optional extensions and current coverage. See the [terrain guide](../wiki/guides/sc2-terrain-editing.en.md) for scan, inspect, render, plan, apply, diff, undo, redo and controlled Editor experiments. Implemented operations edit isolated Components copies; Editor and game acceptance are reported separately.

## Interface language

All public Python CLIs accept --ui-language auto|zh-CN|en. See [selection and preferences](../wiki/guides/agent-language.en.md). Explicit flags override environment, preference and automatic locale. Ordinary tools never save preferences; only tools/agent-language.py --set does. Pass the chosen language to agent-invoked tools. JSON/XML, canonical diagnostics, identifiers/statuses and exit codes are stable. UTF-8 is used for CLI/child output. Raw platform diagnostics retain original text with localized human context. SC2 --locale selects data, independent of UI language/preferences; changing UI alone neither changes config nor rebuilds an index.

## Quick decisions

| Task | Command | Boundary |
|---|---|---|
| Show/save language | `python tools/agent-language.py` / `--set en` | Only --set writes personal preference |
| Initialize/select | `python tools/init-project.py "<primary.SC2Mod>"` | Derive paths, check recursively, then safely write local config |
| Preflight | `python tools/test-suite.py --scope tools` / `--scope docs` / `--scope mod` | Report actual scope; all is comprehensive |
| Ledger | `python tools/audit-issue-lifecycle.py` | --target and --ledger are mutually exclusive; explicit missing fails |
| Source validation | `python tools/validate-mod.py` | Formal Catalog XSD plus layout/Galaxy static patterns |
| Dependencies | `python tools/inspect-mod-dependencies.py --json` | Actual component declarations/rules, recursive by default |
| Offline GUI generation coverage | `python tools/sc2-trigger-coverage.py --ui-language en --target "<map-or-mod>"` | Repeat `--target` to scan multiple components for the first generation failure per declaration. Use `--check-static` to check the complete dependency closure in memory. [Coverage guide (Chinese)](../wiki/guides/trigger-pipeline.md#b98370-覆盖诊断与扩展边界) |
| CASC | `python tools/sc2-official-cache.py probe --ui-language en` | Bundled x64 CascLib for probe, single-file extract and sync. Sync previews until --apply |
| Unit data-chain migration | `python tools/sc2-migrate.py plan --source "<Source.SC2Mod>" --target "<Target.SC2Mod>"` | [Analysis, selection, packages and transactional import](../wiki/guides/unit-migration.en.md); explicit --apply writes |
| Catalog | `python tools/sc2.py graph query <cmd>` | Bounded objects/references/chains; auto-reuses Windows read-only worker ([SC2Graph guide](SC2GRAPH.md)) |
| Raw example | `python tools/sc2-reference-query.py object Unit:Marine --component liberty` | --max-chars bounds XML |
| Sample search | `python tools/sc2-reference-query.py find <term> --family <Family> --component <name> --limit 20` | Reference only, not active loading |
| Refresh samples | `python tools/refresh-sc2-reference.py --mods <directory> --campaigns <directory> --cm <directory>` | Verify only; --apply replaces verified snapshot with backup |
| SQLite refresh | `python tools/sc2.py graph index --sqlite-only` | Omit flag for JSON/GraphML/reports |
| Deployment preview | `python tools/deploy-mod.py --dry-run` | Copy only after authorization/direction verification |
| String anchors | `python tools/audit-gamestrings-anchors.py` | Read-only audit |
| Restore string anchors | `python tools/audit-gamestrings-anchors.py --fill` | Separate write after Editor save, using actual data locale |
| Local command card checks | `python tools/audit-actor-and-card-integrity.py --mode quick` | Default mode. High-confidence errors fail. `--strict` also fails unresolved candidates. |
| Effective command card | `python tools/audit-actor-and-card-integrity.py --mode effective --unit "<UnitID>"` | Inspect pages, slots, mounts, Show/Use gates and field sources. Repeat `--unit` for forms. Use `--baseline` to find lost, moved or unmounted commands and `--mods-dir` to locate dependencies for an isolated copy. |
| Project paths | `python tools/project-paths.py` | JSON only; creates nothing |
| Playtest report | `python tools/extract-playtest-bugreport.py` | Authorized log extraction into project runtime/reports |
| Documentation | `python tools/check-doc-links.py` | Local links/anchors/tool references, no network |
| Translations | `python tools/audit-doc-translations.py` | Required pairs/source fingerprints/scenario counts |

Add --ui-language en or zh-CN to examples as desired. Tool --help/source owns exact interfaces; do not invent flags for historical scripts.

## Validation

Add `--json` to either command card audit mode for structured output. Existing calls with `--unit`, `--baseline` or `--mods-dir` still select effective mode implicitly. Scripts that used only `--json` for full effective analysis should add `--mode effective`.

Initialization is Components-only, with --dry-run preview and atomic config write after checks. Config validation confirms schema/required paths/readable source and recursive active dependencies; cross-drive paths/optional missing maps may warn. Missing/corrupt source stops.

Unified tools scope runs unit tests; docs scope checks skill frontmatter, local links and translation freshness. mod/all includes actual-target configuration/dependency checks, source validation, GUI dependency/structure, command card, strings and ledger. Current configured source (including editing copy) gets config validation; other explicit targets get their own dependency check, roots and recursion policy. --primary-only/--include-dependencies/--exclude-mod control source scanning, not trigger loading. No selected project is needed for tools/docs.

validate-mod uses lxml or xmllint for formal Catalog/GameData XSD; neither available means failure. SC2Layout.xsd remains an IDE/reference aid; runtime-compatible layout root/children/ASCII checks are separate. XML comments/attributes use ASCII and Catalog cannot be comment-only. Galaxy checks are static patterns (locals/include/operator/ASCII), not an AST compiler. Generated Galaxy remains read-only.

The command-card auditor's historical filename does not imply complete Actor binding validation. Intentional shared slots may depend on Requirements, so candidates summarize unless --show-warnings/--strict is requested. String audits check explicit target Name/Tooltip/Description anchors, target default templates and explicit parent inheritance against active same-locale GameStrings. They expand `##id##`, never create a literal placeholder key, and do not expand scope to all implicit dependency editor names. Missing dependency or locale evidence reports unconfirmed and fails. The auditor accepts --mods-dir/--campaigns-dir/--official-cache; preflight forwards these and --locale (still enUS by default). --fill restores truly missing keys from target ObjectStrings without copying strings already supplied by dependencies.

Frontmatter checks one SKILL.md per skill: matching name, nonempty single-line description/body. Translation pages do not duplicate skills. Documentation checks skip generated/cache/backup/temp/publish directories, ignore fenced Markdown example links but still validate tool references, and support Chinese/duplicate headings, HTML anchors and complex local paths. Translation checks detect missing/stale pairs; they do not prove semantic equivalence.

## Catalog and GUI queries

GUI uses tools/sc2-trigger-query.py build/libraries/find/show/examples/check. Build from explicit original Mods/Campaigns roots; use --reference without a target. See [trigger workflow](../wiki/reference/trigger-knowledge.en.md). Trigger JSON includes provenance/compatibility and searches identifier/zhCN/enUS names. Index v2 rebuilds from original roots; templates are fragments, not accepted maps.

Catalog examples:

```text
python tools/sc2.py graph query --ui-language en find <term> --source-class local_mod
python tools/sc2.py graph query --ui-language en unit-chain <Unit:Id>
python tools/sc2.py graph query --ui-language en production-chain <Unit:Id>
python tools/sc2.py graph query --ui-language en actor-chain <Actor:Id>
python tools/sc2.py graph query --ui-language en show <Family:Id> --limit 30 --depth 2
python tools/sc2.py graph query --ui-language en unresolved --contains <term>
```

On Windows, ordinary `graph query` calls reuse a read-only background worker (300s idle exit; inspect/stop via `python tools/sc2.py graph service status|stop`, bypass with `--no-service`). Use `python tools/sc2.py graph serve` for explicit JSON Lines batches; see [SC2Graph guide (Chinese)](SC2GRAPH.md).

Defaults: project runtime/catalog/catalog.sqlite (or explicit graph). Inputs track additions/deletions, size/mtime; --verify-input-hashes detects restored timestamps. Original MPQ hash always participates, even unchanged size/mtime. Default selected-project SQLite queries refresh missing/stale/upgradable indexes once then retry. Valid indexes do not rebuild. Explicit --db/--graph, no-project reference indexes, --no-auto-rebuild and --allow-stale stay read-only. --allow-stale marks history and never grants independent partial-dependency/cache permission.

Identity conflict, malformed manifest, missing source or invalid config stops with specific recovery/build command; no automatic overwrite. --locale enUS|zhCN overrides data language; otherwise reuse the same project's recorded locale or enUS initially. Rebuilds reuse only matching same-project Campaigns/cache scope, with explicit overrides first. Never borrow another project's installation/cache.

Builders retain local_mod, active_component_dependency and reference_export. TXT/non-active examples never prove loaded values. --official-research opens verified loading-uncertain official sources only; it does not waive corrupt XML, custom missing deps or disabled recursion. Other partial investigations require --allow-incomplete-dependencies on both build and query; --allow-partial-official-cache has independent requirements. Index inventory remains v8: info files, relationship/order/rule evidence, dependencies, roots, selected data locale and archive/member provenance. UI preferences are excluded. See [CASC](../wiki/reference/official-casc-cache.en.md).

Declaration postorder is distinct from proven component loading order and unproven XML field merging. Local sources win; peer differences stay ambiguous. Localization nodes retain all text/providers/CASC/MPQ provenance. show `loc:<string-key>` and providers `loc:<string-key>` show candidates; reference_only cannot become a current value. Recursive false is explicitly partial investigation, not complete loading.

## Packed components and conversion

Dependency/GUI/Catalog/static read-only tools accept Components directories and MPQ .SC2Mod/.SC2Map/.SC2Campaign in mixed chains. Read members directly, preserving original absolute archive path/hash, member path/locale/hash; no permanent Components copies. Corrupt local archives cannot be hidden by cache. Initialization, editing, deployment and string --fill require Components and give an explicit unpack command.

```powershell
python tools/sc2-archive.py --ui-language en probe "<packed.SC2Mod>"
python tools/sc2-archive.py --ui-language en unpack "<packed.SC2Mod>" --output "<new Components.SC2Mod>"
python tools/sc2-archive.py --ui-language en unpack "<packed.SC2Mod>" --output "<new Components.SC2Mod>" --apply
python tools/sc2-archive.py --ui-language en pack "<Components.SC2Mod>" --output "<new packed.SC2Mod>" --apply
python tools/sc2-archive.py --ui-language en unpack "<packed.SC2Mod>" --in-place --apply
python tools/sc2-archive.py --ui-language en restore "<backup path from result>"
python tools/sc2-archive.py --ui-language en restore "<backup path from result>" --apply
```

Default conversion is preview; --apply writes. Output must not exist, must be separate, and retain component extension. --in-place explicitly swaps file/directory with a sibling tool-owned .sc2-backup-<id>. Restore verifies ownership/original target and backs up the current version, never deleting unknown contents.

Stage, compare member sets/sizes/hashes, recheck source and publish. Recheck backup after moving an in-place source; failure rolls back. Preserve/report evidence paths if recovery fails. Reject publish/, links/junctions, collisions, incomplete enumeration and ambiguous locales. A single nonneutral locale can be queried but cannot be losslessly represented in Components, so conversion refuses it.

Keep all ordinary binary/assets; exclude root MPQ indexes/attributes/signature and .git/.hg/.svn/.sc2editortool. Preview lists exclusions. Rebuild MPQ indexes/attributes; no promise of byte identity, signature or empty directories, Editor save equivalence or deprotection.

Fixed DLL/license/provenance: [vendor/stormlib](vendor/stormlib/). No PATH search. Native ABI/calls isolated in children: 60-second read default, 1800-second conversion, --timeout override. Limits: 200,000 members, 2 GiB/file, 16 GiB total reads; exceedance fails. CASC remains separate explicit CascLib extraction. Content equivalence is static evidence only.

## Indexes and publication

SQLite/JSON each embed build_id bound to their own manifest. Every index checks recorded workspace/primary/roots/recursion; explicit targets need not be selected projects. Missing/mismatched current build identity cannot be bypassed with --allow-stale. Old histories keep independent partial permissions.

Full outputs stage beside the destination, recheck unchanged inputs then switch. --sqlite-only preserves old JSON/reports; full builds preserve unrelated files. Parse/publication failure keeps previous database+manifest paired.

Automatic refresh closes readers, locks the same target and rechecks after acquiring the lock. Others wait up to 30 seconds; unknown locks are not deleted. The 300-second build child writes only staging; parent validates and publishes. On failure/timeout retain old index and report diagnostics, executable rebuild command and leftover paths; never silently return old data. Progress goes to stderr, query format stays on stdout. At most one rebuild per query; no CASC/network/automatic partial permissions.

Deployment verifies direction/containment even in dry-run. Equal in-place source/target is a safe no-op. Ordinary deployment copies current target then overlays source; --clean stages only source. Recheck unchanged source, verify copied files and switch. Retain one owned prior version; rotate only verified ownership, reject links/manual collisions. Roll back on switch failure; keep/report recovery paths if rollback fails. Lock cleanup cannot mask the primary error. Do not hand-edit copied generated libraries; compile/save in the Editor.

Extract playtest logs only when authorized, using project reports or explicit --output without a project. Raw logs stay read-only. Static tools justify only static validation passed, never Editor accepted or packaged runtime passed without their respective evidence.

## Shared local tools and MCP

[SC2 CLI/MCP](../wiki/guides/shared-tools.en.md)

## SC2 CLI

`python tools/sc2.py --help`

### Resume work and check IDs

`start --query PassiveBack` shows up to five matching issues from the end of the active ledger. `record --query PassiveBack --status "static validation passed"` searches headings and text, returning source lines, routes and scope. Use `--ledger PATH` with `record` to inspect another ledger. Neither command creates records.

`issues --issue ISSUE-056` audits one exact ID. Omit `--issue` for the full ledger, including named IDs and Chinese colons. A single passing issue says nothing about the rest of the project.

`find-id Zergling Roach --family Unit --json` looks up several case-sensitive IDs in a single dependency scan. Default target is the configured editing source. Use `--target PATH --mods-dir PATH` to inspect a separate Components tree. Layer and ordinal are zero-based. Results are declarations, including removal markers. Check effective fields separately. A partial result (exit 1) cannot establish absence. `unmatched` is relative to the selected family and scanned sources.

Use `python tools/sc2.py graph trace --help` for Galaxy call chains through the shared CLI. The `python tools/sc2.py graph index --help` command builds the Catalog graph. Even without an issue ledger, `start --query "Galaxy call chain"` suggests a tool and reports missing evidence. Other direct routes include `validate`, `links`, `map-deps` and `bugreport`.

Use `python tools/sc2.py graph prepare --target PATH` to register a read-only target and queue a background job. Check `sc2_job_status` separately from dependency completeness. Use `python tools/sc2.py graph query stats` to inspect declarations. An explicit `--out` produces a standalone snapshot unless `--shared-base` is used. Keep the matching base or rebuild.

`python tools/sc2.py graph mechanism --target PATH --ability ID --range 12` predicts independent upgrades. Bind observations to the generated cases on an isolated map before claiming runtime evidence. Use `python tools/release.py --apply --verify` to export the current commit. See [migration notes](SC2GRAPH.md).


`where` / `start` show source and project records. `doctor --scope workspace|project|deliverable` checks local evidence. `rules` lists checker coverage. `check --change tools|docs|mod --target PATH` dispatches validation.

`dep-conflicts --target PATH` compares declarations in load order. `unit-closure --target PATH --unit ID` follows typed outgoing links. `diff-dep --baseline A --current B` hashes files. `ref-check --baseline A --current B --mapping FILE` accepts TSV (table, old_id, new_id, dependency) or migration JSON (id_mapping). Counts cover local definitions and references. Generated script matches are advisory. Neither matching counts nor a partial graph proves runtime behavior.

Use `--json --limit 20 --ui-language en` with diagnostics. Design reference: [SuperQuail/sc2-agent-dev-kit](https://github.com/SuperQuail/sc2-agent-dev-kit).

### Dependency conflicts and renames

Inspect load order, field conflicts and sources with `dep-conflicts`. Trace affected units with `unit-closure`. Unconfirmed order cannot establish final values. Substitute the actual paths, preview fingerprint and backup path in these examples.

```powershell
python tools/sc2.py where
python tools/sc2.py rename-map --mapping Project/rename.tsv --add Old=New --table CUnit --dependency Other.SC2Mod
python tools/sc2.py rename-id --target Source.SC2Mod --mapping Project/rename.tsv --json
python tools/sc2.py rename-id --target Source.SC2Mod --mapping Project/rename.tsv --apply --fingerprint "PREVIEW_HASH"
python tools/sc2.py ref-check --baseline "BACKUP" --current Source.SC2Mod --mapping Project/rename.tsv
python tools/sc2.py rename-map --mapping Project/rename.tsv --done Old --table CUnit
python tools/sc2.py diff-dep --semantic --baseline "BACKUP" --current Source.SC2Mod
```

Keep the mapping under project data. With no edit flags, `rename-map` lists entries. Commented TSV, concrete catalog types and migration JSON are supported. Rename selects pending TSV rows or changed JSON mappings. Mark verified TSV rows with `--done`. Verification covers all rows. Old definitions and references must disappear and the new count must cover both previous counts.

Preview the editable mod selected by `where`. Review files, fields and references before applying its fingerprint. Caller discovery covers the configured campaign maps directory. Resolve cross-component, dynamic and handwritten script hits first. Generated Galaxy is advisory and must be rebuilt. Use `python tools/sc2-archive.py restore "BACKUP" --apply` to restore the original.

`diff-dep --semantic` accepts Components directories and MPQ archives. It preserves action, array and dependency order while ignoring reordered independent declarations. Members over 16 MiB use sizes and hashes. Parse failures retain file differences. Inspired by [SC2Diff](https://github.com/SuperQuail/SC2Diff).

### Static rules and GUI candidates

```powershell
python tools/sc2.py rules --json
python tools/sc2.py start --query GUI --limit 2 --json
python tools/sc2.py check --rule trigger.coverage --target Example.SC2Mod
python tools/sc2.py storage audit --compare
python tools/sc2.py check --rule trigger.ids --target Map.SC2Map/Triggers
python tools/sc2.py trigger-ids Map.SC2Map/Triggers --id ABCDEF12 --apply --output candidate.xml
python tools/sc2.py check --rule wave.scaling --baseline before.xml --target after.xml
python tools/sc2.py wave-verify before.xml after.xml --details
python tools/sc2.py check --rule cards.effective --target Example.SC2Mod --id Zergling
```

The rule registry supplies both the listing and the argument templates for `check --rule`. A null invocation requires separate evidence. Review commands produce findings for interpretation. Use `check --change` for suite scopes.

`trigger-ids` previews by default. Add `--check` to fail on collisions (1) or ambiguity (2). Repeat `--id` to select groups and use `--library` to select a scope. Only typed Param and FunctionCall references can move. Named collisions and unresolved bindings need manual investigation. `--apply` requires a new standalone file outside Components. The source stays unchanged. Recheck the full candidate and integrate only in an isolated copy.

`wave-verify` checks the AeonOfIhanrii 75% ceiling transform on two Triggers files. The baseline is already wrapped and unscaled. The candidate must contain one scaling marker. The checker compares integer leaves, parameter bindings and unrelated content. Unsupported expressions and empty coverage fail. Use the wrapping script’s `--check` separately for newly wrapped quantities. Static results do not establish runtime behavior.

<!-- translation-source: tools/README.md; sha256: 2f55359a5972d97b501689a586e6ddbebf43fdeab50341c33481fe8de6300e67 -->
