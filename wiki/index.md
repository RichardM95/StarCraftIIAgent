# Wiki 任务路由器

[English](index.en.md)

先阅读 [工作区规则](../AGENTS.md)，当前选择以本机 `agent-config.json` 为准。用户提供主 Components 模组路径后运行 `python tools/init-project.py "<路径>"`。

## 入口与项目管理
- 统一技能入口：[sc2-project-entry](../skills/sc2-project-entry/SKILL.md) · [任务分流与混合交接](../skills/sc2-project-entry/SKILL.md#task-routing)（任务行为进入 `sc2-map-triggers`，物理放置与区域创建进入 `sc2-terrain-editing`）
- 项目初始化与资料：[项目初始化指南](guides/project-initialization.md) · [项目资料路径与归属](../docs/agents/project-data.md) · [问题模板](implementation/bug-reports/latest.md)
- 项目设计与通用能力：[项目设计定位](design/README.md) · [套件通用能力来源](../DesignDocument.md)
- 使用语言：[自动选择与个人偏好](guides/agent-language.md)
- 日常开发与对话示例：[36 个开发场景](guides/development-conversations.md) · [技能调用示例](guides/skill-conversations.md) · [26 个地形图层场景与多轮对话](guides/terrain-conversations.md)
- 全部页面索引：[catalog.md](catalog.md)（大型参考库 `DataEditorXML/` 与 `wiki/reference/triggers-native/` 按具体 ID 查询）

## 数据、美术与文本
- XML 与物编：[模式](implementation/xml-patterns.md) · [Catalog 规则](implementation/xml-patterns/catalog-rules.md) · [命令面板常见错误](implementation/xml-patterns/catalog-rules.md#common-command-card-regressions)
- 依赖冲突与改名：[工具指南](../tools/README.md#依赖冲突和改名) · `dep-conflicts`、`unit-closure`、`rename-id`、`ref-check`、`diff-dep --semantic`
- 单位迁移：[数据链分析、来源选择与安全导入](guides/unit-migration.md)
- 官方依赖：[CASC 诊断、缓存与共用查询](reference/official-casc-cache.md)
- 美术与外观：[SC2 美术入口](../skills/sc2-art/SKILL.md)（图标、肖像、单位外观与 M3 模型）
- 本地化与命名文本：[本地化规则](implementation/localization.md) · [数据命名与说明技能](../skills/sc2-data-naming-and-text/SKILL.md)

## 触发器、Galaxy 与地形
- 触发器参考：[依赖查询与案例](reference/trigger-knowledge.md) · [游戏对白与对话框](reference/trigger-dialogue-examples.md) · [用户对话示例](reference/trigger-agent-dialogue-examples.md) · [GUI 模板](reference/trigger-templates/README.md) · [XML 概述](reference/triggers-overview.md) · [地图接线](implementation/per-map-setup.md)
- 离线触发器工具：[GUI 写入、Galaxy 生成与静态编译](guides/trigger-pipeline.md) · [覆盖扫描与 B98370 验收样例](guides/trigger-pipeline.md#b98370-覆盖诊断与扩展边界) · [按行为编写与改造 GUI](guides/trigger-author.md)
- Galaxy 与 Bank：[语法陷阱](implementation/galaxy-gotchas.md) · [语言参考](reference/galaxy-language.md) · [Bank 约定](implementation/bank-system.md) · [Bank 接口](reference/galaxy-bank.md)
- 基础地形制图：[制图工具与实验](guides/sc2-terrain-editing.md) · [地形技能](../skills/sc2-terrain-editing/SKILL.md) · [改图与场景组织](../skills/sc2-terrain-editing/references/map-adaptation.md)（任务对象与目录整理转[地图 GUI 改编](../skills/sc2-map-triggers/references/map-adaptation.md)，基础绘制范围以能力清单为准）

## 查询、离线测试与验收
- 离线优先地图冒烟测试：[离线测试指南](guides/offline-testing.md) · `sc2_validate_run_test` 无需编辑器直接构建脚本并收集本次运行结果
- 工具与图谱：[工具指南](../tools/README.md)（未初始化时运行 `python tools/test-suite.py --scope tools` 与 `--scope docs`）· [SC2 CLI/MCP](guides/shared-tools.md)（[sc2-shared-tools](../skills/sc2-shared-tools/SKILL.md)）· [SC2Graph 资源与声明索引](guides/sc2graph.md)（[sc2-graph](../skills/sc2-graph/SKILL.md) · [SC2Graph 迁移、路由与常驻查询](../tools/SC2GRAPH.md)）
- 验收与排错：[反馈流程](implementation/testing-feedback-workflow.md) · [编辑器交接](guides/editor-handoff.md) · [运行时排错](implementation/runtime-diagnostics.md) · [归档复盘与取舍](../docs/agents/retrospective.md)
