---
name: sc2-unit-migration
description: Migrate SC2 mod data between components, including local-layer merges without official dependency payloads and selective custom-unit chains with typed references, resources, conflict previews and verified publication. 用于跨模组单位数据链迁移、本地层合并、冲突预览与安全导入。
---

# SC2 Unit Migration

Use the workspace migration guide ([中文](../../wiki/guides/unit-migration.md) / [English](../../wiki/guides/unit-migration.en.md)) and `python tools/sc2-migrate.py --help` for the current interface. Follow the project source-mode and language rules.

For transferred Catalog text, shortcuts or conversation references, check the source and target locale against the [localization table rules](../../wiki/implementation/localization.md#choose-the-file-by-use).

## Decisions before analysis

- Establish whether roots mean new IDs or also official-ID variants, which official baseline applies, and whether target dependencies may change. The current command implements new IDs against each source's official active dependencies and keeps target dependencies fixed.
- Distinguish playable roots from auxiliary unit forms. Classification evidence is a proposal; uncertain records need an explicit unit selection.
- Multiple sources with one unit ID require a source choice. Never substitute a similarly named object across source contexts.
- For a targeted extraction, prefer `--id-policy preserve-unless-conflict` unless the project calls for namespacing. Persist one mapping across all selected roots, keyed by Catalog family and exact ID. Read the per-object collision evidence before accepting a rename.

## Explicit local-layer merge

Choose the ownership rule first: a local source file can contain overrides on official IDs. For nonofficial content, compare IDs with complete source-specific official baselines; exclude official roots and retain official overrides only with custom-unit chain evidence. Use unit-chain extraction for a new transfer. For cleanup of a published local-layer merge, use the guide's `prune` workflow and review every official exception's root and field before applying.

Use unfiltered `tools/sc2-merge-mod-layers.py plan` only when the user explicitly includes local overrides on official IDs. Pass sources in low-to-high priority order. Confirm an unresolved collision policy before writing; later sources select complete original Catalog entries, resource files and text values. Preserve IDs, parents, tokens and array operations. Only local Catalogs, assets and localized text are transferred; scripts, trigger libraries and UI files are listed for separate wiring.

This mode can intentionally retain missing official references when the user chooses fixed target dependencies. Validate source and staged XML, record the reference gap, and use the verified staged-publication/backup workflow. Do not describe this source-layer copy as complete playable-unit migration. The dependency/dynamic-link export stops below apply to unit-chain extraction, not an explicitly authorized raw-layer transfer.

## Workflow

Compare source and destination with `diff-dep --semantic`. For a mapped import, use `ref-check --baseline A --current B --mapping FILE` with the migration JSON. Review missing local definitions against the dependency graph. See [SC2 CLI](../../tools/README.en.md#dependency-conflicts-and-renames).

1. Analyze with explicit source and target paths. If the roots are known, bind each source in the selection and pass `"only": true`. Review dependency completeness, auxiliary forms and per-unit issues before widening the scan.
2. If official evidence is missing, use the existing explicit CASC snapshot workflow. Bind per-source snapshots with `--source-cache`; a missing ID in a partial baseline is not proof of custom ownership.
3. Resolve the selection JSON and rerun `plan`. Trace the unit's own abilities, morphs, created units, weapons and rebuild chain first. Review production products, upgrades, source-campaign attachments and script/UI callbacks by their effect on those behaviors. Keep proven exclusions and the hash of reviewed source-campaign callers.
4. Export once blocking issues have evidence-backed resolutions. Audit the shared ID map against Actor event messages and scopes, effective defaults, indexed removals, linked model assets and each locale's anchors. Use the migration guide's diagnostic branches for unknown Actor commands or unavailable voices.
5. Preview against the bound target. Validate the candidate and its effective map dependency stack before authorized publication. For each required runtime case, use [offline testing](../../wiki/guides/offline-testing.en.md#gameplay-assertions) and bind the evidence to that candidate. Run native Editor acceptance where the test needs it.
6. Recheck the live target, apply with `--apply`, and verify the receipt against the installed files and recoverable backup. Report static, game and deployment evidence at their observed scopes.

## Stop conditions

Incomplete official baseline, unknown merge order, unresolved dynamic links, external mechanisms, missing resources or target conflicts block executable export. Reports remain useful and preserve evidence. Do not remove problematic references merely to make the report green.

Use the selected ID policy for imported objects. Source overrides on official IDs may be needed inside a selected chain; keep their gameplay through a distinct mapping when they differ from the target's existing object.
