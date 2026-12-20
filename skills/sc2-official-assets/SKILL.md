---
name: sc2-official-assets
description: Find official SC2 skins, models, Actors, icons, sounds and campaign/co-op assets, then audit their actual dependency and resource chains through the shared local/MCP implementation. 用于查询暴雪官方皮肤、模型、图标、音效与 CASC 资源链及只读提取。
---

# Official SC2 assets

For a rebuildable inventory of named CASC paths and local providers use [sc2-graph](../sc2-graph/SKILL.md). Keep the curated snapshot as the sole source of bundled knowledge.

Follow [shared-tool routing](../sc2-shared-tools/SKILL.md). Open the explicit project read-only, then use `sc2_official_assets_search`, `sc2_official_assets_explain` and `sc2_official_assets_audit`. The CLI calls the same operation names and accepts the same argument objects. The bundled `official-assets.json.gz` is the only maintained snapshot; do not create a second asset table.

For a single known virtual path, use [native CASC extraction](../../wiki/reference/official-casc-cache.md) with the bundled, hash-checked Windows x64 CascLib. Run `python tools/sc2-official-cache.py extract --asset "<virtual-path>" --output "<new-file>" --ui-language en` in the workspace. Confirm the actual provider and build, retain the hash and decode the file. Use the shared managed CASC extractor for batches. Keep the native and managed libraries separate.

Search Skin/SkinPack and WarChest/WarChestSeason for skin families. A skin may replace a Unit's presentation without adding a Unit ID. Query Actor/Model, Sound and Button references for their respective resources; do not infer an independent icon or Doodad Catalog from a display label.

Distinguish player-wide skin application from a coexisting Unit variant before implementation. Inspect ReplacementArray and EffectArray separately, including body, death, corpse, portrait, build/placement, morph, turret and attachment chains. Use [Actor skill](../sc2-actor-system/SKILL.md) and [unit migration](../sc2-unit-migration/SKILL.md) for implementation.

Snapshot membership is metadata evidence, not target dependency membership or resource readability. Specify component where IDs repeat; retain incomplete/unknown statuses. Confirm current dependency order, inheritance and local overrides through existing Catalog tools and the shared SourceContext/asset audit. Locale-specific audio may require locale assets; an enUS probe does not establish a target's language fallback.

Knowledge-index presence, actual resource reads, active dependencies, Editor load, runtime and visual acceptance each require their own evidence. Snapshot coverage/version are obtained from the index at use time; no-match does not prove the game lacks an asset.
