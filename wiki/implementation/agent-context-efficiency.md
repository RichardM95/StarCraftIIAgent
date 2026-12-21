# Agent Context Efficiency

Use this page when a task risks loading too much repo context. The goal is to keep implementation passes bounded, reproducible, and focused on the smallest evidence needed.

## Context Bloat Sources

1. **Raw catalog dumps and component samples.** `DataEditorXML/*.txt` and `DataEditorXML/SC2GameDataComponents/` overlap in places and can produce repeated large results when searched together.
2. **Generated graph artifacts.** `sc2-catalog-graph-out/graph.json` and object summaries are generated and can be much larger than a task needs.
3. **Historical logs.** Old correction history is useful for patterns, but reading full archive/log pages before checking topic pages repeats stale implementation details.
4. **Unbounded search results.** Repeated `rg` over all XML and wiki files produces duplicate hits across dependencies, local mod rows, and generated outputs.

## Default Navigation Order

1. Read `AGENTS.md`, then route directly from `wiki/index.md`. Use `wiki/catalog.md` only when the task router does not name the needed page.
2. For SC2 catalog questions, run deterministic catalog queries first:

```powershell
python tools/sc2.py graph query find <text> --source-class local_mod --limit 20
python tools/sc2.py graph query show <Family:Id> --limit 30 --depth 2
python tools/sc2.py graph query providers <Family:Id>
python tools/sc2.py graph query unresolved --contains <text> --limit 40
python tools/sc2.py graph query path <Family:Id> <Family:Id> --max-depth 4
python tools/sc2.py graph query unit-chain <Unit:Id> --source-class local_mod
python tools/sc2.py graph query production-chain <Unit-or-Abil:Id> --source-class local_mod
```

On Windows, ordinary `python tools/sc2.py graph query` calls automatically reuse a read-only background worker for the configured project (300s idle timeout; inspect/stop with `python tools/sc2.py graph service status|stop`, or bypass once with `--no-service`). For multi-query batches against one validated snapshot, use `python tools/sc2.py graph serve` JSON Lines; see [SC2Graph guide](../../tools/SC2GRAPH.md).

3. When a catalog implementation needs a concrete official/partner precedent or English/Chinese string, run one bounded query against the component snapshot. Specify the catalog family and a likely component whenever known:

```powershell
python tools/sc2-reference-query.py components --source CM
python tools/sc2-reference-query.py find 'id="Marine"' --area gamedata --family Unit --component liberty --limit 20
python tools/sc2-reference-query.py find 'Unit/Name/Marine' --area zhcn --component liberty --limit 10
python tools/sc2-reference-query.py object Unit:Marine --component liberty --max-chars 6000
```

Open only the returned file fragment. Record its component and line, then reuse it for the same task. The snapshot is a source of examples, not evidence of an active dependency or effective value. A refreshed snapshot does not require rebuilding the catalog graph.
If the catalog query reports a stale index, run `python tools/sc2.py graph index --sqlite-only` once before using current project results. Only `--allow-stale` permits intentional inspection of old data.

4. For historical implementation context, inspect Git history for the relevant path:

```powershell
git log --oneline --all -- <path>
```

Read the current canonical page first; history is for prior states, not the working contract.

5. Use `rg` after the durable wiki or a scoped query identifies a catalog family, ID, file, or wiki page. Scope it to one selected dump or component folder.

## Common XML Failure Classes

1. **Incomplete extraction graph** — unit/ability/effect/behavior/actor rows copied, but models, sounds, turrets, validators, helper weapons, requirement nodes, buttons, or localization missing.
2. **Editor canonicalization mismatch** — duplicate `(catalog type, id)` across `GameData.xml` and typed side catalogs after an Editor save.
3. **Localization ownership mismatch** — player-facing text not anchored in `GameStrings.txt`; editor labels missing from `ObjectStrings.txt`.
4. **Actor and command-card inheritance traps** — parented actors keep ancestor events; inherited command cards leak buttons from vanilla parents.

Local XML parsing does not catch Editor schema warnings, missing active rows, wrong command-card layer, actor scope collisions, or pruned text. See [xml-patterns.md](xml-patterns/editor-roundtrip-and-actors.md#editor-round-trip-checklist).

## Practical Rules

- Never edit auto-generated editor files (`MapScript.galaxy`, `Lib*.galaxy`, `ComponentList.xml`). Follow [implementation routing](../../skills/sc2-project-entry/SKILL.md#task-routing). Confirm the source entry before scripting an [isolated test map](../../skills/sc2-map-triggers/references/gui-first.md#test-maps).
- Never paste or load whole raw XML dumps into the model context.
- Validate XML and Galaxy syntax against engine rules before editor handoff: `python tools/test-suite.py`.
- Avoid reading `sc2-catalog-graph-out/graph.json` or `catalog.sqlite` directly; use `python tools/sc2.py graph query`.
- Query the component snapshot with `tools/sc2-reference-query.py`; do not run repeated whole-tree `rg` searches for each field.
- When grepping generated/catalog folders, constrain the search with `--glob` and `--max-count` where possible.
- Treat `wiki/log.md` as a short decision record, not as the current source of truth.

## Catalog Graph Tooling

Refresh the query database with `python tools/sc2.py graph index --sqlite-only`. Omit that flag only when the complete JSON, GraphML, and object reports are needed. Query through `python tools/sc2.py graph query` (or `graph serve` for explicit batches; see [tools/SC2GRAPH.md](../../tools/SC2GRAPH.md)).

## Tool Failure Recovery

If a patch helper reports errors or fails to apply a replacement, restart the session or use exact string replacement while preserving UTF-8 line endings. Run the relevant `tools` or `docs` test-suite scope; use `mod` with the actual target only when component source changed. Never edit files in `publish/`.
