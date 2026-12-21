# StarCraftIIAgent — StarCraft II mod development agent

[中文](README.md)

A local workspace for StarCraft II custom campaign development, with development rules, a knowledge base, query and validation tools, and root, Galaxy and SC2Data skills loaded by task. See [task routing](#repository-and-routing) for the skill entries.

Author: **扯蛋虾米**. See [AUTHORS](AUTHORS.en.md).

[Installation](setup.en.md) · [Workspace rules](AGENTS.en.md) · [Wiki](wiki/index.en.md) · [Tools](tools/README.en.md) · [Full development examples](wiki/guides/development-conversations.en.md) · [Offline builds and checks](wiki/guides/offline-testing.en.md)

## Quick start

1. **Load the rules.** Open this workspace in your assistant and send “Read AGENTS.md and skills/sc2-project-entry/SKILL.md before handling my task.” Explicit file access also works when automatic skill discovery is unavailable.
2. **Run the basic check.** Extract the source ZIP or clone the repository, then run this command from the workspace root. Python 3.12 is sufficient. The read-only preview should find one target quantity parameter and one pending change.

   ```powershell
   python tools/check-source-download.py --ui-language en
   ```

3. **Provide a target.** Before modifying a mod, send “My primary Mod Components folder is `<actual-path>`. Please initialize the project,” then describe your task. Official research or inspection of an explicit map can proceed without changing the selected project.

Initialization runs `tools/init-project.py`, checks recursive dependencies and generates local `agent-config.json`; no manual JSON editing is needed. Its absence in a fresh clone is normal. Components are folders saved by the Editor. If you only have a `.SC2Mod` / `.SC2Map` archive, use the [initialization guide](wiki/guides/project-initialization.en.md) and [archive guide](tools/README.en.md#packed-components-and-conversion) to determine how to read or convert it.

<a id="common-request-examples"></a>

## Start with your task

| Prompt | What the first reply should contain |
|---|---|
| “Look up the effective health and weapon of <unit ID> without editing.” | Unit ID, effective values and their actual source. |
| “Fix one typo in <tooltip key> and preserve the placeholders.” | The consumer, the changed text and the verified key. |
| “Preview a once-only evacuation trigger for player 1 on <map.SC2Map>.” | Target map, region and conditions, with the proposed change. |
| “Run the evacuation check on an independent copy of <map.SC2Map>.” | The actual candidate, the check performed and the evidence it produced. |

[Full development examples and follow-up turns](wiki/guides/development-conversations.en.md)

## Requirements by task

Use Windows and Python 3.12 for the basic tools. For shared CLI/MCP operations install the isolated Python 3.12+ environment. Offline Galaxy compilation also requires Node 22+ and the installed frontend. Install SC2 for Editor and game checks. Formal XML schema validation requires lxml or xmllint. See [installation](setup.en.md) and [integration regression and Windows UAC](wiki/guides/shared-tools.en.md).

For English replies and CLI messages, choose English or pass `--ui-language en`. Use `--locale` separately for SC2 data language. [Language options](wiki/guides/agent-language.en.md)

## Find sources and assess changes with SC2Graph

Open the target map or mod and ask a question. The agent chooses the lookup from the task. Single-field edits and effective values still use the Catalog tools.

| Try asking | What the agent checks |
|---|---|
| “Find five official Kerrigan models.” | Logical paths, providers and override order. |
| “Which buttons and units could this ability change affect?” | References to the object ID, separating direct and indirect effects. |
| “Who calls this Galaxy function?” | Static callers, source locations and links to editable GUI nodes when available. |

Use the [shared CLI or MCP](wiki/guides/shared-tools.en.md). Run `python tools/sc2-local.py --ui-language en graph --help` to list commands. Galaxy symbols and call chains work independently of the asset index. If an asset query reports a missing index, follow the [SC2Graph guide](wiki/guides/sc2graph.md) to build it. Indexes and previews stay outside the project source.

## Recent updates

- **Agent task entry** After selecting a project, run `python tools/sc2.py start --query GUI --limit 2 --json --ui-language en` to check the source, issues and suggested checks. List available rules with `python tools/sc2.py rules --json --ui-language en`. See the [command guide](tools/README.en.md).
- **Triggers and Catalog data** Use Catalog data first for production maps and mods, then implement the remaining logic in editable GUI triggers. The [GUI audit guide](wiki/guides/trigger-author.md) covers source and generated output. [Temporary project copies](docs/agents/project-data.en.md) explains how to create, keep and retire task directories.
- **Offline GUI generation** now handles more control flow, array initializers, supported struct shapes, threaded actions with parameters and literal Bank preloads. The new read-only scanner identifies the first failure in each declaration across a target map or mod and its active dependencies. [Trigger pipeline (Chinese)](wiki/guides/trigger-pipeline.md)
- **Offline builds** resolve Mods, Campaigns, the official cache and the game installation for each target. Builds record input and tool capability fingerprints and must be regenerated after dependencies or tools change. [Project isolation (Chinese)](wiki/guides/trigger-pipeline.md#新模组接入与多项目隔离)
- **The isolated B98370 sample** records a native save and reopen, followed by an offline-packaged game run. The offline testing guide covers how to verify window focus and visible text when advancing a loading screen or submitting an authorized game command. [Sample evidence](integrations/sc2-editor-mcp/tests/fixtures/trigger-pipeline/editor-98370-coverage-evidence.json) · [Offline testing](wiki/guides/offline-testing.en.md)

## Validation: offline first

- **Queries, documentation and static checks:** launch neither the Editor nor the game.
- **Map runtime checks:** prefer offline generation, type checking, independent MPQ packaging and direct game tests, collecting this run's Bank and logs automatically.
- **Generation diagnostics:** unsupported GUI structures report the file, node and reason so the agent can diagnose and repair the offline generation gap first.
- **Native operations and Editor acceptance:** explain the concrete need before using the Editor for required native saves or specific Editor acceptance.

Offline generation supports `catalogentry` with a confirmed string mapping and `catalogfieldpath` with `ValueParam` indices. Index-count mismatches, missing references and type-check failures block game startup.

Ask: “Test this change in an independent copy of `<map-path>`, prefer skipping the Editor, and report scope and observed results.” See [offline testing](wiki/guides/offline-testing.en.md) for coverage, longer scenarios, background jobs and evidence.

StarCraftIIAgent maintains SC2Compiler, combining [selected GalaxyScriptCompiler sources](integrations/sc2-compiler/UPSTREAM.md) with project dependency resolution, GUI diagnostics and SC2Graph symbol analysis. The repository includes the core. Static checks do not establish native editor acceptance. Smoke success proves this script executed and the game advanced briefly; mission conditions, visuals and save compatibility need separate checks. The offline route can reach `packaged runtime passed` without granting `Editor accepted`.

## Capabilities

| Task | What it supports | What to provide | Editor and game validation |
|---|---|---|---|
| Units, abilities and tech | Effective-value and chain queries, attributes, abilities, upgrades and unit variants | Project path, object ID and desired behavior; the agent retrieves existing facts | Static checks first; direct game tests and Editor acceptance as needed |
| Actors, models and audio | Presentation-chain diagnosis, official asset queries, appearance swaps and effects | Object, desired appearance or observed problem | Observe animation, attachments, sound and actual visuals |
| GUI triggers and attack waves | Objectives, timers, victory/defeat, dialogue, wave scaling and migration | Explicit map, players, conditions and target objects | Offline generation and direct game checks for the supported GUI subset; native saves as needed |
| Banks and campaign saves | Campaign persistence, old-save compatibility, settlement and unlock wiring | Save requirements, existing Bank and settlement entry; the agent retrieves existing facts | New/old save loading, saving and progress checks |
| Hand-written Galaxy and offline checks | Maintain confirmed hand-written source and use the installed frontend for offline compilation diagnostics | Source entry, target components and actual dependencies; offline compilation also needs Node 22+ and the frontend | The static frontend checks syntax, symbols and types; engine compatibility needs actual runtime evidence |
| Official examples and data research | Query official data, trigger precedents and asset reference chains | Object ID, mechanism description or component scope | Reference hits still require checking the target project's loaded dependencies |
| Developer strings | Player string keys, locale files and missing anchors | Object, text surface and data locale | Check in-game text; whole-project translation is outside scope |
| Terrain and scenes | Map investigation, isolated copies, placement and supported terrain changes | Valid map base, output path, layout and preservation constraints | Query capability per operation; verify visuals, traversal and save/reopen separately |
| Unit migration and layer merges | Providers, chains, conflicts and assets, followed by explicitly planned import | Sources, target and unit list or layer precedence | Test production, abilities and presentation; layer merging alone is not full migration |
| Icon creation and checks | Create or redraw icons using identity, gameplay and faction references; check small-size readability and the required DDS profile | Original image or purpose, dimensions/compression and visual references; format checks need Pillow | Decode compressed candidates and check the actual UI after replacement |
| Roguelike mechanics | Design and diagnose talents, draws, shops, rewards, stacking and cross-map restoration | Project rules, an entry or a reproducible problem | Test acquisition, caps, repeated actions and save restoration separately |
| Talent-list export | Inspect UserData and static GUI registrations, export bilingual Excel through project mappings and resolve base values in descriptions | Mod path, field and rarity mappings; Excel export needs openpyxl | Read back the workbook and report missing, ambiguous and unresolved data; test runtime bonuses separately |
| Checks, deployment and project records | Static checks, log diagnosis, deployment previews and authorized deployment, design and issue records | Explicit target, scope or reproduction evidence | Record static checks, conditional Editor acceptance and actual runtime results separately |

Local Python tools work independently of the optional [SC2 CLI/MCP](wiki/guides/shared-tools.en.md).

Data queries explain local overrides, inheritance and dependency providers, identifying uncertain merge rules or missing dependencies. Upgrades, behaviors and triggers may also change values at runtime, so final in-game behavior needs actual testing. Previews help inspect layout and data; verify actual visuals and pathing in the Editor and game.

## Advanced guides

### Repository and routing

The agent reads [AGENTS.md](AGENTS.en.md), current configuration and [wiki/index.md](wiki/index.en.md), then the [entry skill](skills/sc2-project-entry/SKILL.md) routes to a specialist. Galaxy and SC2Data roots own their sub-routing. [AGENT.md](AGENT.en.md) provides the identity and knowledge architecture overview.

| Task | Root skill |
|---|---|
| Project identity and unified routing | [sc2-project-entry](skills/sc2-project-entry/SKILL.md) |
| Asset index, references, and call chains | [sc2-graph](skills/sc2-graph/SKILL.md) |
| Catalog XML / Actors | [sc2-catalog-xml](skills/sc2-catalog-xml/SKILL.md) · [sc2-actor-system](skills/sc2-actor-system/SKILL.md) |
| GUI triggers / Attack waves / Boss fights | [sc2-map-triggers](skills/sc2-map-triggers/SKILL.md) · [sc2-attack-wave-scaling](skills/sc2-attack-wave-scaling/SKILL.md) · [sc2-boss-encounters](skills/sc2-boss-encounters/SKILL.md) |
| Hand-written Galaxy / Banks | [sc2-galaxy-scripting](skills/sc2-galaxy-scripting/SKILL.md) · [sc2-bank-system](skills/sc2-bank-system/SKILL.md) |
| Developer strings / Naming and tooltips | [sc2-localization](skills/sc2-localization/SKILL.md) · [sc2-data-naming-and-text](skills/sc2-data-naming-and-text/SKILL.md) |
| Art entry and M3 modeling | [sc2-art](skills/sc2-art/SKILL.md) ([sc2-icon-art](skills/sc2-icon-art/SKILL.md) · [sc2-unit-portrait](skills/sc2-unit-portrait/SKILL.md) · [sc2-unit-actor-art](skills/sc2-unit-actor-art/SKILL.md)) · [sc2-m3-modeling](skills/sc2-m3-modeling/SKILL.md) |
| Terrain / Unit migration / Official assets | [sc2-terrain-editing](skills/sc2-terrain-editing/SKILL.md) · [sc2-unit-migration](skills/sc2-unit-migration/SKILL.md) · [sc2-official-assets](skills/sc2-official-assets/SKILL.md) |
| Validation / Editor handoff / CLI & MCP | [sc2-tools-validation](skills/sc2-tools-validation/SKILL.md) · [sc2-editor-handoff](skills/sc2-editor-handoff/SKILL.md) · [sc2-shared-tools](skills/sc2-shared-tools/SKILL.md) |
| Roguelike mechanics and talent export | [sc2-roguelike-mechanics](skills/sc2-roguelike-mechanics/SKILL.md) · [sc2-roguelike-talent-export](skills/sc2-roguelike-talent-export/SKILL.md) |

### File structure and project records

```text
StarCraftIIAgent/
├── README.md / README.en.md    Usage
├── AGENTS.md / AGENT.md        Workspace rules / Identity
├── AUTHORS.md                 Attribution
├── setup.md / setup.en.md      Installation and configuration
├── agent-config.json          Generated locally at initialization; not distributed
├── skills/                    Root and sub-skills loaded by task
├── tools/                     Queries, validation, deployment and XSD schemas
├── integrations/              Optional shared-tool and model integration source
├── wiki/                      General development rules, references and guides
├── docs/                      Suite development records
├── DataEditorXML/             Official data reference exports
├── DesignDocument.md          General capability sources
├── editor-tests/              Local independent test maps; not distributed
├── .runtime/                  Local candidates, builds, reports and caches
└── publish/                   Publication output; never editing source
```

Configuration resolves the actual primary mod, editing source and maps. `in_place` edits the selected source directly; `workspace_copy` edits the specified copy and deploys when needed. Confirm hand-written script entries and include order from the target Triggers.

Use `python tools/project-paths.py --ui-language en` to locate project data. The default is `<mod-name>.agent` beside the primary mod; initialization accepts `--project-data-dir`. Reads and initialization do not create empty data directories. Project design, mechanisms and cross-session issues belong in its `docs/`, with source summaries in `docs/sources.md`; indexes, reports and temporary investigations belong in `runtime/`. Project docs can be versioned separately; runtime files are ignored by default. Suite wiki pages hold reusable rules. See [project data](docs/agents/project-data.en.md).

Git distributes generic rules, skills, source, tests and references. It excludes `projects/`, `editor-tests/`, root `.SC2Mod/`, machine settings, `.runtime/`, environment variables, virtual environments, reports, credentials and personal model settings. Rebuild environments and indexes on a new machine. Local maps in `editor-tests/` are separate from versioned generic samples in `tests/fixtures/`. Keep logs and task receipts in `.runtime/`.

### Cleanup and commits

Keep one-off diagnostic scripts and investigation output in `.runtime/`. Move reusable implementations and regression samples into `tools/`, `integrations/` or test directories once reviewed. Check references and task ownership before cleanup, preserving maps, Banks, backups and runtime evidence still in use.

Before committing, inspect scope with `git status --short` and `git diff --check`, then stage this task's files explicitly. When sessions share a workspace, commit their changes separately. `.gitignore` only affects untracked files; use `git ls-files -ci --exclude-standard` to find already tracked local artifacts. Avoid blanket exclusions for `.json`, `.log`, map archives or test directories, which can hide reusable samples, manifests and regression evidence.

### Tools and optional extensions

| Need | Entry |
|---|---|
| Tools, command-card audits, logs, archives and indexes | [Tools guide](tools/README.en.md) |
| Project setup, switching and dependency diagnosis | [Setup](setup.en.md), [initialization](wiki/guides/project-initialization.en.md) |
| Official data, triggers and assets | [Wiki routing](wiki/index.en.md), [CASC cache](wiki/reference/official-casc-cache.en.md) |
| Terrain operations and unit migration | [Terrain guide](wiki/guides/sc2-terrain-editing.en.md), [migration](wiki/guides/unit-migration.en.md) |
| Offline builds and automated game checks | [Offline testing](wiki/guides/offline-testing.en.md) |
| GUI generation coverage, dependency context and diagnostics | [Trigger pipeline (Chinese)](wiki/guides/trigger-pipeline.md) |
| CLI/MCP | [SC2 CLI/MCP](wiki/guides/shared-tools.en.md) |

Choose checks by change scope. Run commands from the workspace root:

| Scope | Command | Prerequisite |
|---|---|---|
| Usage and skill documentation | `python tools/test-suite.py --ui-language en --scope docs` | No active project required |
| General tool regression | `python tools/test-suite.py --ui-language en --scope tools` | No active project required |
| Mod or map components | `python tools/test-suite.py --ui-language en --scope mod --mod-dir "<Components-path>"` | Valid target and required dependencies; omit the target to use the current project |
| Shared SC2 tool integration regression | `python tools/test-suite.py --ui-language en --scope integration` | Shared-tool isolated environment installed; exit SC2 first |

Specify maps and temporary external targets explicitly; tool `--help` defines current arguments. If Windows directory symlink permissions are missing, use the optional UAC retry described in the [integration regression guide](wiki/guides/shared-tools.en.md). Report ordinary regression and retry results separately.

For attack waves, `python skills/sc2-attack-wave-scaling/scripts/wrap_attack_wave_counts.py "<map-path>/Triggers"` inspects without edits, `--apply` writes and `--check` checks count wrapping. Load the relevant skill and verify actual GUI definitions first.

After an Editor save, use `python tools/audit-gamestrings-anchors.py --ui-language en --locale <actual-locale> --fill` to restore missing player-text anchors; `--fill` writes. Preview deployment with `python tools/deploy-mod.py --ui-language en --dry-run`, then copy within the user's authorized scope.

### Bilingual use

Usage pages are available in Chinese and English. Skills and deeper references retain one source of truth, explained in the selected language. [Language rules](wiki/guides/agent-language.en.md) support automatic selection, temporary `--ui-language` and saved preferences. `python tools/agent-language.py --ui-language en` is read-only; `--set en`, `--set zh-CN` or `--set auto` explicitly saves a preference. UI language does not change SC2 `--locale`, configuration or index identity.

## Limitations and troubleshooting

### Hard rules

[AGENTS.md](AGENTS.en.md) owns the rules: prefer GUI for new triggers and wire maps through exported mod GUI actions. Edit actual development source; never hand-edit generated `MapScript.galaxy`, `Lib*.galaxy` or publication output.

[AGENTS.md](AGENTS.en.md) and specialist skills own detailed XML, Galaxy and source-protection rules. Report `static validation passed`, conditional `Editor accepted` and scoped `packaged runtime passed` from their separate evidence. Static checks alone cannot prove runtime success.

### Editor and capability boundaries

Query current capabilities before terrain edits, resizing or scene work. Supported operations can write isolated Components copies. Saving, reopening, visual checks, unsupported-operation experiments and cinematics require the actual Editor. The agent may perform authorized steps when GUI control is verified; hand off necessary unavailable steps to the user. Capture raw terrain save differences before anchor processing through the [handoff workflow](wiki/guides/editor-handoff.en.md).

For desktop operations, agent-desktop is an optional separate installation. Read its version-matched guides with `skills get desktop` and `skills get platform`. A personally installed `$agent-desktop` skill is not distributed with this repository. Background screenshots do not prove that controls are actionable. Use foreground keyboard and mouse input within the current task's permission, and verify saved files and reopen results. Ordinary checks still prefer offline tools.

Never open Blizzard maps with a project mod active as an external override. Add dependencies through Map → Modules → Dependencies. Opening and saving Blizzard maps require SC2 account login. Developer string support excludes whole-project translation, translation knowledge bases, automatic UI text extraction and encyclopedia products.

### Common problems

- Cannot read rules or skills: verify this workspace is open, local file access is available, `AGENTS.md`, the entry skill and `wiki/index.md` exist, and Python runs.
- No selected project: provide the primary Components mod path for initialization. tools/docs checks and research against explicit targets remain available independently.
- Initialization reports unresolved official dependencies: check [CASC cache coverage](wiki/reference/official-casc-cache.en.md#unresolved-official-dependencies-during-initialization), restore tool-readable evidence, then retry. Missing cache coverage does not mean the game lacks the dependency.
- Missing optional tools: rebuild local environments using the integration guide; registration and actual client connection are separate checks.
- `os error 206` or replacement failures: narrow operations using the [recovery guide](wiki/implementation/agent-context-efficiency.md), preserve encoding/line endings and run relevant checks.
- Runtime problems: provide the actual map/mod, reproduction steps, Editor version, logs and screenshots; follow the [runtime diagnosis guide](wiki/implementation/runtime-diagnostics.en.md).

<!-- translation-source: README.md; sha256: 183965d9c8981d51c4dd739f0adfc34a96389be7e918656c357573366b48273b -->
