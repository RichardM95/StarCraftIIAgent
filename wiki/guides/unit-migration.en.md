# Unit data-chain migration

[中文](unit-migration.md)
<!-- translation-source: wiki/guides/unit-migration.md; sha256: 37adbeb20bda3cde86e5e7e8f9a2083b8f1a2e4852215c06b1bd143d0c3492a3 -->

Use `tools/sc2-migrate.py` and the [migration skill](../../skills/sc2-unit-migration/SKILL.md). Roots are new unit IDs compared against each source's actual official dependencies, including Core. The target dependency list stays fixed. Official-ID overrides are excluded as roots but may be required inside a selected chain.

## Analysis and selection

```powershell
python tools/sc2-migrate.py plan --source "<Source.SC2Mod>" --source "<OtherSource.SC2Mod>" --target "<Target.SC2Mod>" --prefix MyImported_ --output reports/migration --ui-language en
```

The output contains `migration-plan.json`, `report.md` and `selection-template.json`. JSON retains effective fields, source definitions, reverse Actor links, resources, texts, mapping proposals and blocking diagnostics. `analyze` and `plan` use the same analyzer. Both read components without switching the selected project. Keep report output outside every source and target component. A successful analysis exit means the report was generated; use each candidate’s `issues` and `executable` to assess export eligibility. Shared field evidence is stored once in `object_evidence[source-path][family:id]`.

A partial baseline can exclude known official IDs but cannot certify absent IDs as custom. Use the [official snapshot workflow](../reference/official-casc-cache.en.md) to obtain evidence. Bind individual snapshots using `--source-cache "Source.SC2Mod=<source-cache-directory>"`; the default cache still applies to other contexts. Reference availability never proves target loading.

Selection JSON:

```json
{"units": {"CustomUnit": "Source.SC2Mod"}, "exclude": ["UnwantedUnit"]}
```

`units` overrides the source choice for an ID; values may be component names, stable source keys from the report, or absolute source paths. Unique playable candidates are selected automatically. Auxiliary and uncertain records require explicit selection. `exclude` removes roots, not dependencies required by other roots. Conflicting roots need a source choice before export. Replace template `null` values with a source or remove the entry.

Set `"only": true` when `units` lists every root you want to analyze. Use `--id-policy preserve-unless-conflict` to keep free IDs and reuse proven equivalent records. Conflicting records receive a `Dread_` prefix and a numeric suffix if needed. The report records each change in `id_conflicts`.

When a producer shares a training ability with other units, use `"train_slots": {"TrainAbility": ["Train1"]}` to select the `CAbilTrain.InfoArray` slots to keep. Verify the command-card slots, products, costs, durations, and requirements first. If an existing target unit can fill the production role, `"target_training_products": ["UnitId"]` binds that product and its existing tech tree. The report records each binding as a `target_training_product` edge.

Use `reviewed_campaign_uses` for confirmed source-campaign callers, such as encounter spawns or achievement listeners. Each record supplies the catalog `object` (for example `Unit:CustomUnit`), the component-relative `file`, its full `sha256`, and a `reason`. Review the reference again if the file changes. Callbacks required by the unit's abilities remain migration dependencies.

`omit_campaign_attachments` takes lists of confirmed shared-talent `abilities`, `behaviors`, and `buttons`. It projects those direct unit attachments and command-card slots out of the migration. Links from retained abilities, effects, actors, and strings are still analyzed.

`reviewed_official_english_voices` accepts full, reviewed official `enUS.SC2Assets/LocalizedData/Sounds/...` paths. When a listed English file is unavailable locally, the plan can retain its dependency reference if the source and target read identical Chinese companion bytes from the same official CASC path. The package records the decision and preserves each locale's voice and text paths.

```powershell
python tools/sc2-migrate.py plan --source "<Source.SC2Mod>" --target "<Target.SC2Mod>" --prefix MyImported_ --selection reports/migration/selection.json --output reports/migration --ui-language en
python tools/sc2-migrate.py export --input reports/migration/migration-plan.json --output "<new-package-directory>" --ui-language en
```

## Resources and boundaries

Asset reads default to bundled x64 CascLib. Override with `--casc-dll` if needed. Ordinary analysis reads Components, MPQ and verified official metadata snapshots. Add `--read-casc-assets --sc2-install-dir "<SC2-installation>"` explicitly to read required official assets, retaining their paths and hashes. A target asset at the same path cannot establish equality when the source asset is unreadable. Text, hotkeys and localized assets remain separate for each language, without fallback or translation.

By default, copied records receive the target prefix and a stable source namespace. Proven equivalent target records retain their IDs. Export materializes inherited fields and retains parent/source definitions as evidence. Array operations, tokens, Actor events and embedded text data links use typed positions. Dynamic links, uncertain ordering, script and custom UI mechanisms block executable output until reviewed. Race/global configuration bindings are target context seams, not ownership of an entire faction; incompatible contexts are reported separately. Unit identity predicates may use an existing target ID without importing that unit. Upgrade mutations outside the migrated gameplay chain require explicit review. The default per-unit budget is 2000 objects; reaching it blocks export, and `--max-objects` can raise the budget for a new analysis. Different resource contents at one virtual path also block export; references are never removed to hide missing data.

Common blockers: `asset_unverified` needs source resource evidence; `external_mechanism_reference` needs script/UI review; `unclassified_actor_reference` needs message semantics; `ambiguous_default_order` means ordering may change default values; `object_budget_exceeded` means traversal is incomplete; `unit_source_choice_required` needs a source choice.

### Diagnose a targeted migration

1. Use `only` to select the roots and list the commands and behaviors each unit should retain. Trace morphs, magazine units, effect-created units and rebuilds to find auxiliary units. Review existing target equivalents for train products. Include upgrades, shared talents and campaign callbacks when the selected behavior actually depends on them. Keep the evidence for exclusions. When the scan reaches its budget, locate the branch expanding the chain before raising the limit.
2. For each blocked link, record its Catalog family, exact ID, field or array index, provider layer and dependency order. Check Actor events, message arguments and scope. When investigating defaults or arrays, compare effective values in the source, staged component and test-map overlay. A map that depends on the installed mod still inherits omitted slots. Remove inherited slots by index with `removed="1"`. Review behavior-relevant dependency changes in `DocumentInfo`.
3. Record models, their textures, button icons, sounds and each locale's anchors. Track official references, existing target dependencies and user-approved audio substitutes with their own evidence and asset paths. Audit the locale's text independently when its voice assets are missing, and test an approved substitute in the intended audio locale. Verify renamed command cards, Actor events and tooltip `<d ref>` references.

In the four-unit migration, Jormungand's test map overlaid the old mod. Two inherited validators still participated in the launch check. A new-ID control fired under the same conditions, and explicitly removing the two slots restored the original-ID shot. Client model attachment output then showed that the missile initialized at ground height even with the correct logical birth position. Use [separate offline observations](offline-testing.en.md#gameplay-assertions) for each mount in this type of investigation.

## Import and recovery

```powershell
python tools/sc2-migrate.py preview --package "<package-directory>" --ui-language en
python tools/sc2-migrate.py apply --package "<package-directory>" --ui-language en
python tools/sc2-migrate.py apply --package "<package-directory>" --apply --ui-language en
```

The package binds its analyzed target, inputs, inventory, selection and mappings. Only the final command writes. Reanalyze for another target. Changed inputs, modified packages and different existing objects/text/resources block writing. A staged component passes Catalog XSD validation before shared publication safeguards install it. Failure rolls back; success retains the complete original and ownership record. Preview and restore that backup with `tools/sc2-archive.py restore`. Reimport checks its receipt and current target instead of duplicating records.

Run component, command-card and localization checks on the isolated candidate, then exercise the real command entry points offline. Bind the scenario evidence, run identity and archive hash to the candidate fingerprint. Use the Editor route for native saves or specific Editor observations. Keep test markers in the isolated map and verify that the release carries the tested behavior and assets. Refresh the live preview before authorized publication, then verify the installed component, receipt hashes and recoverable backup. Report the observed scope using the [evidence guidelines](offline-testing.en.md#evidence).

Selected merge/link/M3 algorithms were adapted from SC2EditorTool under its [MIT license](../../tools/vendor/sc2editortool/LICENSE); see the [notice](../../tools/vendor/sc2editortool/NOTICE).

## Merge only authored local layers

Use `tools/sc2-merge-mod-layers.py plan` when the user explicitly includes local overrides of official IDs. A source-local file does not establish custom ownership; nonofficial-only transfers first compare source-specific official baselines and extract unit chains. Sources are ordered from low to high priority. A collision selects the highest-priority complete original entry, without field composition, official inheritance materialization or dependency additions. IDs, parents, tokens and array operations are preserved.

```powershell
python tools/sc2-merge-mod-layers.py plan --source "<LowPriority.SC2Mod>" --source "<HighPriority.SC2Mod>" --target "<Target.SC2Mod>" --output reports/layer-merge --ui-language en
python tools/sc2-merge-mod-layers.py apply --input reports/layer-merge/layer-plan.json --ui-language en
python tools/sc2-merge-mod-layers.py apply --input reports/layer-merge/layer-plan.json --apply --ui-language en
```

The work directory must be new and disjoint from every component. Preparation writes only a private copy. Apply rechecks source, target and stage fingerprints before publication and keeps a complete backup. Resource files and same-locale text keys follow source priority. Images under `Assets/UI/` remain resources. Trigger data, Galaxy, UI layouts/styles and library registration are listed for separate wiring; existing target files remain intact.

Establish whether unresolved official references are accepted under the target’s existing dependencies. If accepted, retain and report them without copying official layers or deleting references. Delivery status is `source fixed`, with Catalog XML checks recorded separately. Full component preflight, Editor and game acceptance are independent.

## Pruning official overrides after a merge

Use `prune` with the published original plan and a complete official cache for each source to prepare a cleanup of the current target. All custom entries remain; official-ID overrides remain only with ownership evidence from custom-unit roots. Preexisting target entries are protected. Follow abilities, weapons, effects, behaviors, inheritance and necessary actors. Record producer backlinks, ordinary train/build products, upgrade mutation targets and unit identity predicates separately rather than expanding official units. Missile magazines, morph forms and spawned units remain ownership links. Shared Actor event sources locate presentation dependencies; an Actor does not own every other gameplay event that can create it. Effective links after array deletions determine ownership; walking a parent's fields again must not resurrect deleted dependencies. This step preserves resource, localization, script and dependency files.

```powershell
python tools/sc2-merge-mod-layers.py prune --input reports/layer-merge/layer-plan.json --source-cache "<absolute-source-path>=<official-cache>" --output reports/layer-pruned --ui-language en
python tools/sc2-merge-mod-layers.py apply --input reports/layer-pruned/layer-plan.json --ui-language en
python tools/sc2-merge-mod-layers.py apply --input reports/layer-pruned/layer-plan.json --apply --ui-language en
```

Repeat `--source-cache` for every source. Review `removed`, `retained_official` and field evidence. An incomplete baseline blocks cleanup. Apply reuses fingerprint checks, transactional publication and complete backups. Dynamic links and uncertain merge semantics remain diagnostic; successful cleanup is not evidence of complete runtime migration.
