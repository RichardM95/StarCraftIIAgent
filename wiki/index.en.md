# Wiki task router

[中文](index.md)
<!-- translation-source: wiki/index.md; sha256: 111922f4fa0693c48f2b255f5a09f1307de78b2d28c70f54929ce5e8af09b089 -->

Read [workspace rules](../AGENTS.en.md). The local `agent-config.json` identifies the selected project. Initialize only on request with a primary Components path and `python tools/init-project.py "<path>"`.

## Entry and project management
- Unified skill entry: [sc2-project-entry](../skills/sc2-project-entry/SKILL.md) (single canonical skill tree explained in the chosen language) · [task routing and mixed handoff](../skills/sc2-project-entry/SKILL.md#task-routing) (GUI behavior through `sc2-map-triggers`, physical placement through `sc2-terrain-editing`)
- Initialization and project data: [initialization guide](guides/project-initialization.en.md) · [project data](../docs/agents/project-data.en.md) · [issue template (Chinese original)](implementation/bug-reports/latest.md)
- Project design and capabilities: [project design location (Chinese original)](design/README.md) · [capability sources (Chinese original)](../DesignDocument.md)
- User language: [language and personal preferences](guides/agent-language.en.md)
- Everyday development and dialogues: [36 development scenarios](guides/development-conversations.en.md) · [skill examples](guides/skill-conversations.en.md) · [26 terrain scenarios and multi-turn dialogues](guides/terrain-conversations.en.md)
- Full inventory: [catalog.en.md](catalog.en.md) (query `DataEditorXML/` and `wiki/reference/triggers-native/` by specific ID rather than reading whole libraries)

## Data, art and text
- XML and Catalog: [patterns](implementation/xml-patterns.md) · [Catalog rules](implementation/xml-patterns/catalog-rules.md) · [common command-card regressions](implementation/xml-patterns/catalog-rules.md#common-command-card-regressions)
- Dependency conflicts and ID renames: [tools guide](../tools/README.en.md#dependency-conflicts-and-renames) · `dep-conflicts`, `unit-closure`, `rename-id`, `ref-check`, `diff-dep --semantic`
- Unit migration: [chain analysis, source selection and safe import](guides/unit-migration.en.md)
- Official dependencies: [official CASC cache](reference/official-casc-cache.en.md)
- Art and appearance: [SC2 art router](../skills/sc2-art/SKILL.md) (icons, portraits, unit visuals, and M3 models)
- Localization and naming text: [localization (English original)](implementation/localization.md) · [data naming and text skill](../skills/sc2-data-naming-and-text/SKILL.md)

## Triggers, Galaxy and terrain
- Trigger references: [queries](reference/trigger-knowledge.en.md) · [in-game dialogue](reference/trigger-dialogue-examples.en.md) · [user conversations](reference/trigger-agent-dialogue-examples.en.md) · [GUI templates (Chinese original)](reference/trigger-templates/README.md) · [XML overview (English original)](reference/triggers-overview.md) · [map wiring (Chinese original)](implementation/per-map-setup.md)
- Offline trigger pipeline (Chinese guides): [GUI writing, Galaxy generation and static compilation](guides/trigger-pipeline.md) · [coverage scans and B98370 acceptance sample](guides/trigger-pipeline.md#b98370-覆盖诊断与扩展边界) · [behavior authoring and bounded GUI modifications](guides/trigger-author.md)
- Galaxy and Bank: [pitfalls (English original)](implementation/galaxy-gotchas.md) · [language (English original)](reference/galaxy-language.md) · [Bank contracts (Chinese original)](implementation/bank-system.md) · [Bank API (Chinese original)](reference/galaxy-bank.md)
- Basic terrain drawing: [terrain tools and experiments](guides/sc2-terrain-editing.en.md) · [terrain skill](../skills/sc2-terrain-editing/SKILL.md) · [map adaptation and composition](../skills/sc2-terrain-editing/references/map-adaptation.md) (route mission objects and organization to [GUI adaptation](../skills/sc2-map-triggers/references/map-adaptation.md); query the coverage ledger)

## Queries, offline testing and acceptance
- Offline-first map smoke tests: [offline testing guide](guides/offline-testing.en.md) · `sc2_validate_run_test` builds scripts and collects run-bound results without the Editor
- Tools and graph: [tools guide](../tools/README.en.md) (without a project run `tools/test-suite.py --scope tools` and `--scope docs`) · [SC2 CLI/MCP](guides/shared-tools.en.md) ([sc2-shared-tools](../skills/sc2-shared-tools/SKILL.md)) · [SC2Graph asset and declaration indexes (Chinese)](guides/sc2graph.md) ([sc2-graph](../skills/sc2-graph/SKILL.md) · [SC2Graph migration, routing and persistent queries (Chinese)](../tools/SC2GRAPH.md))
- Acceptance and troubleshooting: [feedback workflow](implementation/testing-feedback-workflow.en.md) · [Editor handoff](guides/editor-handoff.en.md) · [runtime diagnosis](implementation/runtime-diagnostics.en.md) · [retrospective](../docs/agents/retrospective.en.md)
