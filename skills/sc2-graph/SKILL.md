---
name: sc2-graph
description: 查素材、谁引用了它、改动影响、官方案例、Galaxy 调用链。Find SC2 assets, providers, Catalog and GUI references, impact, symbols and callers.
---

# SC2Graph

## Choose one starting operation

Use the connected sc2-editor MCP. After opening a new target, sc2_graph_prepare binds its sources and queues asset and symbol indexing. CLI: `python tools/sc2.py graph prepare --target PATH`. Check the returned job before treating missing references as absent. Read sc2_capabilities and open the explicit map/mod with sc2_project_open (writable=false) once. Reuse its project_id while the target stays unchanged. For direct field changes, inheritance or a known file extraction, go straight to the specialist tool.

Use `graph query` normally. Windows starts and reuses a [read-only worker](../../tools/SC2GRAPH.md) for the configured project across tasks, including default MCP Catalog validation. It exits after 300 idle seconds by default. Use `graph service status` to diagnose reuse, `graph service stop` to release it, or `graph query --no-service` for direct comparison. For related checks pipe one JSON batch to `graph service batch` and bind evidence to validation.build_id. Requery after edits. Use `graph serve` for manual JSON Lines sessions. Use strict input hashes for timestamp-preserving edits. On stale evidence refresh through the regular project flow before retrying.

| User intent | First call and follow-up |
|---|---|
| 复合任务与风险 | sc2_graph_route combines agent-selected registry IDs with secondary intents. Supply intent=change only for requested edits. Pass shared, conflict or incomplete risks when discovered. Routes never authorize writes. |
| 对象检索与字段 | sc2_graph_objects searches active declarations. Use sc2_graph_inspect for a summary, sc2_graph_explain for field provenance and sc2_graph_schema for supported rules. |
| 有效引用 | sc2_graph_effective_references defaults to auto. Check closure_included before inferring transitive impact. Request full explicitly for a large closure. Keep declaration-only hits separate. |
| 条件数值求解 | sc2_graph_solve for bounded numerical scenarios, ordered modifiers and inverse queries. |
| 范围推演 | sc2_graph_mechanism for explicit local ability ranges and individual upgrade factors. Verify conditions before edits. |
| 找模型、贴图、音效、查覆盖 | sc2_graph_search with query and kind. For a known logical path go directly to sc2_graph_resolve with target and optional locale. |
| 谁用了这个技能、按钮或资源 | sc2_graph_references (incoming). Use sc2_graph_search with kind=object only to disambiguate an unknown ID. |
| 对象怎样关联、改动会影响谁 | sc2_graph_explore for both directions or sc2_graph_impact for incoming dependencies. Start with depth=2. Separate direct and indirect hits. |
| 找官方机制案例 | sc2_graph_examples with a class tag or Chinese keyword. Check the active Catalog separately. |
| 定义、读写、调用者 | sc2_graph_symbols with query and optional role, or sc2_graph_trace directly for a known symbol. Use verified build_id for GUI mapping. Static calls cannot establish dynamic execution. |
| 相似素材、推荐 | sc2_graph_similar or sc2_graph_recommend. For visual comparison use a unique texture path and analyzed features. Run bounded sc2_graph_analyze only on explicit request. |
| 预览 | sc2_graph_preview with a logical path. Inspect returned files before claiming visual or audio results. |

For relation targets preserve exact IDs and family, e.g. `object:Abil:K5KerriganBurrow`, `asset:Assets/Textures/icon.dds` or `gui:Library:Type:ID`. Narrow supported queries by scope (project, active, official, reference, all). Page with limit and offset if completeness matters. Verify dependency order and effective values with domain tools.

## Setup and recovery

- Start with one scoped query and a small page. Reuse the same MCP session for follow-ups. A known ID or path can go directly to its lookup. Do not chain search, build and refresh by default.
- For an empty result, check the target, scope, freshness and any unknown sources before reporting absence. Distinguish local dependency evidence from verified Battle.net identity.
- For explicit full verification pass the matching source_context_id. Keep implicit checks for ordinary read-only follow-ups. A changed context requires resolving the project sources again.
- Use sc2_graph_status for setup, stale results or identity questions. Check ready, unknown and freshness. Avoid preflighting each lookup. SC2Compiler provides Galaxy symbols and trace. Both can run without an asset index.
- On graph_required use sc2_graph_build for explicit setup only. Use sc2_graph_refresh for outdated inventories. Poll sc2_job_status for background jobs. Check the current target and dependencies on context mismatch. Never retry a business error through a different transport.
- If MCP is unavailable use `python tools/sc2-local.py --ui-language zh-CN graph --help` and the [graph guide](../../wiki/guides/sc2graph.md). Use [shared setup](../../wiki/guides/shared-tools.md) for project opening and state routing.

A declared path may be unreadable or unused. Disabled and generated references are evidence only. Never edit generated scripts. Treat candidates, filenames and aliases as hints. Keep preview files and indexes outside source. Report any incomplete context and truncation.

For M3 previews, call sc2_graph_preview with the model target first. Select a returned animation, optionally pair it with an animation_source M3A, and request background rendering. Check video_path and manifest_path for the actual clip and texture evidence. Metadata support alone cannot verify playback. See [SC2Graph](../../wiki/guides/sc2graph.md).
