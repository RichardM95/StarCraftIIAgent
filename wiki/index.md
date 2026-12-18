# Wiki 任务路由器

[English](index.en.md)

先阅读 [工作区规则](../AGENTS.md)，当前选择以本机 `agent-config.json` 为准。用户提供主 Components 模组路径后运行 `python tools/init-project.py "<路径>"`。

- [依赖冲突和改名](../tools/README.md#依赖冲突和改名) · `dep-conflicts`、`unit-closure`、`rename-id`、`ref-check`、`diff-dep --semantic`。
- 美术：[SC2 美术入口](../skills/sc2-art/SKILL.md)，包含图标、肖像和单位外观。命名与说明见[数据文本技能](../skills/sc2-data-naming-and-text/SKILL.md)。
- 技能：[统一入口](../skills/sc2-project-entry/SKILL.md)，按任务加载专用技能及 Galaxy、SC2 Data 子技能。
- 触发器与地形入口：[按任务分流与混合交接](../skills/sc2-project-entry/SKILL.md#task-routing)，任务行为进入 sc2-map-triggers，物理放置与区域创建进入 sc2-terrain-editing。
- 日常开发请求：[36个开发场景](guides/development-conversations.md)，按单位、表现、触发器、对白、存档和验证分组。
- [技能调用示例](guides/skill-conversations.md)
- 地形模块制图对话：[26 个图层操作场景与两组多轮对话](guides/terrain-conversations.md)，从选参考、画地形、摆物件到寻路和编辑器续作。
- 工具：[工具指南](../tools/README.md)。未初始化时运行 `python tools/test-suite.py --scope tools` 和 `python tools/test-suite.py --scope docs`。
- 官方依赖：[CASC 诊断、缓存与共用查询](reference/official-casc-cache.md)。
- XML：[模式](implementation/xml-patterns.md)、[Catalog 规则](implementation/xml-patterns/catalog-rules.md)、[命令面板常见错误](implementation/xml-patterns/catalog-rules.md#common-command-card-regressions)。
- Galaxy：[语法陷阱](implementation/galaxy-gotchas.md)、[语言参考](reference/galaxy-language.md)。
- 本地化：[规则](implementation/localization.md)。
- 触发器：[依赖查询与案例](reference/trigger-knowledge.md)、[游戏对白与对话框](reference/trigger-dialogue-examples.md)、[用户对话示例](reference/trigger-agent-dialogue-examples.md)、[GUI 模板](reference/trigger-templates/README.md)、[XML 概述](reference/triggers-overview.md)、[地图接线](implementation/per-map-setup.md)。
- 离线触发器工具：[GUI 写入、Galaxy 生成与静态编译](guides/trigger-pipeline.md)、[覆盖扫描与 B98370 验收样例](guides/trigger-pipeline.md#b98370-覆盖诊断与扩展边界)、[按行为编写与改造 GUI](guides/trigger-author.md)。
- Bank：[约定](implementation/bank-system.md)、[接口](reference/galaxy-bank.md)。
- 项目初始化：[指南](guides/project-initialization.md)。
- 验收：[反馈流程](implementation/testing-feedback-workflow.md)、[编辑器交接](guides/editor-handoff.md)。
- 基础地形制图：[制图工具与实验](guides/sc2-terrain-editing.md)、[地形技能](../skills/sc2-terrain-editing/SKILL.md)、[改图与场景组织](../skills/sc2-terrain-editing/references/map-adaptation.md)；任务对象与目录整理转[地图GUI改编](../skills/sc2-map-triggers/references/map-adaptation.md)。基础绘制范围以能力清单为准，未实现项保持可见。
- 卡顿、闪退、UI 与事件顺序：[运行时排错](implementation/runtime-diagnostics.md)。归档聊天复盘：[经验来源与取舍](../docs/agents/retrospective.md)。
- 项目设计定位：[说明](design/README.md)；套件通用能力：[来源](../DesignDocument.md)。
- 项目资料：[路径与归属](../docs/agents/project-data.md)、[问题模板](implementation/bug-reports/latest.md)。
- 全部页面：[catalog.md](catalog.md)。大型参考库 `DataEditorXML/` 与 `wiki/reference/triggers-native/` 按具体 ID 查询。

- 使用语言：[自动选择与个人偏好](guides/agent-language.md)。

- 单位迁移：[数据链分析、来源选择与安全导入](guides/unit-migration.md)。

- [SC2 CLI/MCP](guides/shared-tools.md) · [sc2-shared-tools](../skills/sc2-shared-tools/SKILL.md)
- [SC2Graph 资源与声明索引](guides/sc2graph.md) · [sc2-graph](../skills/sc2-graph/SKILL.md)

- [Offline-first map smoke tests](guides/offline-testing.md): `sc2_validate_run_test` builds new scripts and collects run-bound results without the Editor.
