# Wiki task router

[中文](index.md)
Read [workspace rules](../AGENTS.en.md). The local agent-config.json identifies the selected project. Initialize only on request with a primary Components path and tools/init-project.py.

- [Dependency conflicts and ID renames](../tools/README.en.md#dependency-conflicts-and-renames) · `dep-conflicts`, `unit-closure`, `rename-id`, `ref-check`, `diff-dep --semantic`.
- Art: [SC2 art router](../skills/sc2-art/SKILL.md) for icons, portraits and unit appearance. Names and tooltip wording: [data text skill](../skills/sc2-data-naming-and-text/SKILL.md).
- [Language and personal preferences](guides/agent-language.en.md).
- [Unified skill entry (English original)](../skills/sc2-project-entry/SKILL.md): one English technical skill tree, explained in the chosen language.
- Trigger/terrain entry: [task routing and mixed handoff](../skills/sc2-project-entry/SKILL.md#task-routing), GUI behavior through sc2-map-triggers and physical placement through sc2-terrain-editing.
- Everyday development: [36 scenarios](guides/development-conversations.en.md), grouped by units, presentation, triggers, dialogue, persistence and validation.
- [Skill examples](guides/skill-conversations.en.md)
- [26 Terrain Module drawing scenarios and two multi-turn conversations](guides/terrain-conversations.en.md): reference selection, terrain painting, placement, pathing and continuation after Editor saves.
- [Tools](../tools/README.en.md); without a project run tools/test-suite.py --scope tools and --scope docs.
- Basic terrain drawing: [terrain tools and experiments](guides/sc2-terrain-editing.en.md), [terrain skill](../skills/sc2-terrain-editing/SKILL.md), [map adaptation and composition](../skills/sc2-terrain-editing/references/map-adaptation.md). Route mission objects and organization to [GUI adaptation](../skills/sc2-map-triggers/references/map-adaptation.md). Query the coverage ledger; unfinished operations remain visible.
- [Official CASC cache](reference/official-casc-cache.en.md).
- XML: [patterns](implementation/xml-patterns.md), [Catalog rules](implementation/xml-patterns/catalog-rules.md), [common command-card regressions](implementation/xml-patterns/catalog-rules.md#common-command-card-regressions).
- Galaxy: [pitfalls (English original)](implementation/galaxy-gotchas.md), [language (English original)](reference/galaxy-language.md) (English).
- [Localization (English original)](implementation/localization.md) (English technical reference).
- Triggers: [queries](reference/trigger-knowledge.en.md), [in-game dialogue](reference/trigger-dialogue-examples.en.md), [user conversations](reference/trigger-agent-dialogue-examples.en.md), [GUI templates (Chinese original)](reference/trigger-templates/README.md) (original reference), [XML overview (English original)](reference/triggers-overview.md), [map wiring (Chinese original)](implementation/per-map-setup.md) (English).
- Bank: [contracts (Chinese original)](implementation/bank-system.md), [API (Chinese original)](reference/galaxy-bank.md) (English).
- [Initialization](guides/project-initialization.en.md), [feedback](implementation/testing-feedback-workflow.en.md), [Editor handoff](guides/editor-handoff.en.md).
- [Runtime diagnosis](implementation/runtime-diagnostics.en.md), [retrospective](../docs/agents/retrospective.en.md).
- [Project design location (Chinese original)](design/README.md) (Chinese original); [capability sources (Chinese original)](../DesignDocument.md) (original source).
- [Project data](../docs/agents/project-data.en.md), [issue template (Chinese original)](implementation/bug-reports/latest.md) (English).
- [Full inventory](catalog.en.md). Query DataEditorXML/ and triggers-native/ by specific ID rather than reading whole libraries.

- Unit migration: [chain analysis, source selection and safe import](guides/unit-migration.en.md).

- [SC2 CLI/MCP](guides/shared-tools.en.md) · [sc2-shared-tools](../skills/sc2-shared-tools/SKILL.md)
- [SC2Graph asset and declaration indexes (Chinese)](guides/sc2graph.md) · [sc2-graph](../skills/sc2-graph/SKILL.md)

- Offline triggers: [GUI writing, Galaxy generation and static compilation](guides/trigger-pipeline.md), [coverage scans and the B98370 acceptance sample](guides/trigger-pipeline.md#b98370-覆盖诊断与扩展边界), [behavior authoring and bounded GUI modifications](guides/trigger-author.md). These guides are in Chinese.

<!-- translation-source: wiki/index.md; sha256: 51daf0940a3cd3734bacd1b46f9f31ec17f2fab0556d6014f425965187b56510 -->

- [Offline-first map smoke tests](guides/offline-testing.en.md): `sc2_validate_run_test` builds new scripts and collects run-bound results without the Editor.
