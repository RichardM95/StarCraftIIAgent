# AGENTS.md — 入口文件

[English](AGENTS.en.md)

**作者：扯蛋虾米。** 统一作者声明见 [AUTHORS.md](AUTHORS.md)。

**本文件是工作区规则入口。** 需要项目路径时读取 `agent-config.json`；需要领域文档时从 [wiki/index.md](wiki/index.md) 路由，仅在路由器未覆盖时打开 [wiki/catalog.md](wiki/catalog.md)。[README.md](README.md) 是面向人类的概述，[wiki/reference/editor-guide.md](wiki/reference/editor-guide.md) 是 SC2 Editor 工作流笔记。

先按[能力注册表](integrations/CAPABILITIES.json)拆分任务，区分游戏技能与智能体技能。复合任务把识别出的任务 ID 和风险传给 `sc2_graph_route` 或 [CLI 路由](tools/SC2GRAPH.md#路由与校验)，纯规划用 `start --route-only`，按 required_checks 逐项取证，可用 `start --verify-plan` 执行已绑定的检查。按需直达工作流和专题，合并重复检查。查询只读。明确的修改任务自动完成范围内必要的联动修改、验证和修复。涉及其他玩法、公共系统、重大设计变化或不可逆操作时，说明影响和选项，确认后再扩大范围。

首次启动、克隆或迁移后，用 `python tools/sc2.py env --json --ui-language zh-CN` 只读自检。明确要求恢复时加 `--repair`。常规 `start` 与 `graph prepare` 会按需恢复工作区依赖，纯路由与查询不安装。离线缓存、项目与注册边界见 [环境恢复](setup.md#环境恢复)。

## 使用语言

按[语言选择规则](wiki/guides/agent-language.md)输出：用户明确语言指令 → 固定个人偏好 → 当前用户自然语言 → 系统语言。首次需要偏好时运行 `python tools/agent-language.py --json` 只读查询；不因路径、代码或引用中的英文切换语言。工具调用显式传 `--ui-language zh-CN` 或 `--ui-language en`。优先阅读所选语言的使用指南；技能与技术资料保持单一规范源码，按所选语言解释。界面语言不改变 SC2 `--locale`、项目配置、对象 ID 或精确验收状态；普通查询不保存偏好。

## 项目与编辑规则

- **项目初始化与身份：** 仅当本机 `agent-config.json` 缺失时视为未选择项目。当用户给出主 `.SC2Mod` Components 文件夹路径并要求初始化或选择项目时，直接运行 `python tools/init-project.py "<主Mod文件夹路径>"` 自动推导 SC2/Mods/Maps 路径、递归解析依赖并写入配置，不要要求手工编辑 JSON；仅当非标准布局无法推导时才询问缺失路径。初始化后按配置和 Triggers 核对“模组身份”，不猜测 Bank、Library ID 或代码前缀。
- **本地 CASC 与官方依赖诊断：** 已知官方素材虚拟路径时，优先用 `python tools/sc2-official-cache.py extract --asset "<虚拟路径>" --output "<新文件>" --ui-language zh-CN`（默认用内置 x64 原生 CascLib，勿传 MCP 同名 .NET 库；恢复见[本地 CASC](wiki/reference/official-casc-cache.md)）。初始化报告官方组件未解析时，先按[官方依赖诊断](wiki/reference/official-casc-cache.md#初始化中的官方依赖未解析)核查游戏内置来源与缓存覆盖，缓存未收录不等于游戏缺少依赖，先恢复工具证据再重试严格初始化。
- **源码与编译边界：** 遵循 `agent-config.json` 的 `project.source_mode`：`in_place` 直改配置的主模组；`workspace_copy` 编辑 `project.source_mod`（相对工作区或绝对路径，缺失时停止写入）并通过 `tools/deploy-mod.py` 部署。绝不编辑 `publish/`。Galaxy 须从当前项目的 Triggers 核对手写入口和 include 顺序，仅改手写源码；绝不直接编辑 `Lib*.galaxy`、`MapScript.galaxy` 等编译输出。
- **临时副本管理：** 需要临时 Components 副本时，用 `python tools/runtime-storage.py start "<任务名>" --purpose development --ui-language zh-CN`（按用途选 `validation`、`offline-test` 或 `diagnostics`）领取任务目录，同任务候选与复验共用该目录。交付并确认无在用副本后执行 `finish <id>`（失败加 `--failed`）；仅存放可重建内容，需保留先 `pin <id>`；历史目录只盘点。CLI 和 MCP 使用登记副本时自动续期，外部只读工作用 `heartbeat <id>`。检查清理报告的 `archives`、`skipped` 和项目的 `archive_usage`。归档预警先用 `archives --verify` 核验，确认停用且有独立备份才可清理。仅在已核实停用且无需保留原件、希望延后归档回收时用 `release <id> --confirm-inactive`，不确定时保留。见[临时副本](docs/agents/project-data.md#临时副本)。
- **维护、研究与冲突判断：** 套件 `wiki/` 维护可复用规则与参考；项目设计、机制约定与跨次问题保存到项目资料目录（`python tools/project-paths.py` 定位），通用能力见 [DesignDocument.md](DesignDocument.md)，通用决策见 [wiki/log.md](wiki/log.md)。日志只记录决策与原因并链接规范页，不堆砌文件列表、测试输出、问题详情或 commit hash。研究先查本地证据，搜索不再缩小范围时换证据，仅关键事实缺失时追问。用户提供设计材料时，持久事实写入项目 `docs/design/`、来源摘要写入 `docs/sources.md`。设计与实装冲突时按[证据判断规则](docs/agents/retrospective.md#设计与实装冲突时)区分已实现、待验证与废弃方案，旧方案不得自动触发游戏改动。
- **问题工作流与验收状态：** 原生路线遵循 `reported` → `root cause confirmed` → `source fixed` → `static validation passed` → `Editor accepted` → `packaged runtime passed`。统计改值前记录本地单位、父对象、继承值与目标覆盖值；UI 文本编辑前识别文本类型（世界悬停、选择面板、命令卡按钮、tooltip 或编辑器文本）。必须使用精确最高实证状态：静态全绿仅报告 `static validation passed`；无编辑器重载/保存证据不得写 `Editor accepted`；无游戏内复现步骤与结果不得写 `packaged runtime passed`。`Editor accepted` 是按需分支，离线运行可从 `static validation passed` 直达有范围的 `packaged runtime passed`，不冒充编辑器验收；账本 `Validation Route: offline` 需 `Offline Validation` 与运行证据，旧账本缺省 `editor`。

## 智能体技能、图谱与委派

- **图谱与领域工具：** 查 SC2 素材来源、跨文件引用、修改影响或 Galaxy 调用链时，优先按 [sc2-graph](skills/sc2-graph/SKILL.md) 选操作；简单改值与有效值核对沿用领域工具；CodeGraph 用于套件源码。
- **子代理委派：** 主智能体默认执行。当前任务须经用户明确允许使用子代理，才可委派给原生子代理、CLI 或 MCP 工作者，许可仅适用于该任务。
- **统一技能库：** 位于 `skills/`（router + 知识专题 `index.md` 布局）。SC2 模组/地图实现加载 [sc2-project-entry](skills/sc2-project-entry/SKILL.md) 再按主题加载专用技能；普通文档或工具维护只读相关规则与文件。本工作区的 `AGENTS.md`、`agent-config.json`、`skills/` 与工具 `--help`/源码是当前契约，全局技能只负责入口定位。
- **问题追踪与战役研究：** 问题记在 Markdown 账本中（见 [issue-tracker.md](docs/agents/issue-tracker.md)）。战役研究先用 `tools/sc2.py graph query`，查官方案例用 `tools/sc2-reference-query.py` 限定组件、catalog 类型与结果数再读命中片段（见 [research.md](docs/agents/research.md)）。预包含的 `DataEditorXML/` 覆盖 **WoL**、**HotS**、**LotV** 战役/模组层；若项目使用不同基础（Nova、Co-op、自定义扩展），向用户索取该导出并更新 [data-editor-xml.md](wiki/reference/data-editor-xml.md)。

## 关键规则（任何代码变更前必须知道）

### 离线优先制作与验收
先离线生成、检查和按需运行。GUI 改可编辑源码，查询和预览走 CLI 或 MCP；地图用 `sc2_validate_run_test` 构建、打包并直接启动。遇生成缺口先诊断补齐，回归并复验当前项目；仍受阻或缺原生证据时说明原因，按 `agent-desktop` → `computer-use` 交接。明确原生请求和专项编辑器验收直接走交接。离线达标即停。见[离线流程](wiki/guides/offline-testing.md)。

### 实现顺序：物编优先，剩余逻辑用触发器 GUI
新增、修改、修复和重构先按[物编判断流程](skills/sc2-catalog-xml/SKILL.md#implementation-choice)拆分功能。能由物编可靠实现的部分优先用物编；采用触发器前说明查过的物编链、无法覆盖的条件和 GUI 职责。两层不得重复结算。

### 正式地图和模组使用触发器 GUI
**正式地图、正式模组以及准备合入的候选逻辑**在物编之外必须使用可编辑的触发器 GUI。按[纯 GUI 指南](skills/sc2-map-triggers/references/gui-first.md)依次复用项目定义、原生 GUI、自建 GUI 定义、底层 GUI XML，再修补工具或生成器；遇阻报告缺口并完成其他可做部分。不以脚本表达式、隐藏节点或独立 Galaxy 绕过限制；涉及的旧逻辑优先转为物编或 GUI，保留无关旧脚本。新增节点按现有分组归类并维护本地化，交付前用当前 Triggers 生成基线对比顺序与脚本差异；直接编辑 XML 须传入原始基线运行[GUI 脚本审计](wiki/guides/trigger-author.md#gui-脚本审计)。

**仅供测试的独立地图可直接用自定义脚本**，无需另行指定，按[测试地图边界](skills/sc2-map-triggers/references/gui-first.md#test-maps)隔离测试逻辑；正式图副本准备交付的部分仍执行正式规则，合入前排除测试注入。**正式地图调用模组使用导出 GUI action** 并核对编译输出，链接器证据范围见[触发器查询](wiki/reference/trigger-knowledge.md#编辑器行为的证据范围)。

### Catalog、XML 与本地化
- 写 XML 前运行 `python tools/sc2.py graph query`；查字段形状或案例时精确查 `DataEditorXML/*.txt` 或 `python tools/sc2-reference-query.py`。字段名与 ID 区分大小写；样例不代表活动依赖。
- 新增或修改 Catalog 文字时，玩家文字入目标语言的 `GameStrings.txt`，数据编辑器文字入同语言 `ObjectStrings.txt`；按 [sc2-localization](skills/sc2-localization/SKILL.md) 核对引用、交付前审计并在 Editor 保存后按需补齐。
- 编写、改写或审核玩家名称与说明时遵循[数据命名与说明文本技能](skills/sc2-data-naming-and-text/SKILL.md)。

### SC2 Modding XML 规则
- XML 注释和属性值只用 ASCII 字符
- `AbilAutoCmd` 按钮类型在 SC2 XML schema 中无效 — 勿添加
- `CBehaviorBuff` 不支持 `InitEffect` — 勿提出使用它的架构
- 纯注释 catalog 会被 SC2 解析器拒绝 — 每个 catalog 必须有实际条目
- 编辑前检查依赖链中是否已存在 validator/entity，避免重复

### Galaxy Script 规则
- 局部变量必须提升到函数体最顶部，在任何可执行语句之前
- 手写 Custom Script 按保守兼容策略使用 `while (...)` 和显式赋值（如 `i = i + 1;`）；具体语法与 API 按目标证据核对
- Include 指令使用无扩展名相对路径（如 `include "Scripts/MyScript"`）
- `MapScript.galaxy` 和 `Lib*.galaxy` 均为只读生成物；测试脚本写在隔离测试地图的可编辑源码中

## 需要 SC2 Editor GUI 的验收与操作

用户要求打开 `.SC2Map`/`.SC2Mod` 或任务需要原生编辑器时，按 `agent-desktop` → `computer-use` 操作配置中的 `Support64\SC2Editor_x64.exe`；切换控制工具前重确认同一会话、文档与授权。目标路径、启动分支与保存证据按[编辑器交接](wiki/guides/editor-handoff.md#打开地图和模组)核对。

- **原生操作范围：** 打开和保存 Blizzard 地图（需 SC2 登录）；过场动画与 cinematics；原生保存 Components（已授权桌面工具保存后从目标路径重开读回，双控制器均受阻时仅交接剩余步骤）。
- **地形与场景编辑：** 地形、扩建、场景布置与桥隧先加载 [sc2-terrain-editing](skills/sc2-terrain-editing/SKILL.md) 查询目标地图能力与证据范围；任务物件与 GUI 组织同时加载 [sc2-map-triggers](skills/sc2-map-triggers/SKILL.md)。已实现操作写入独立副本，缺口做单项受控实验；已获授权且 GUI 可用时智能体执行，仅将不可执行步骤交用户，按操作、产物、观察分别记录验收。
- **注意事项：** **绝不**在项目模组作为外部 override 激活时打开地图（会加载模组版本而非原版）；添加依赖通过 Map → Modules → Dependencies → `<ModName>.SC2Mod`。

## 独立工作区与按需执行

本目录是独立的 StarCraftIIAgent 开发工作区，Git、忽略规则、工具、技能与开发资料由本目录维护。用户相对输入与 `project.source_mod` 相对路径均以本工作区为基准，开发项目由 `agent-config.json` 定位。

| 请求 | 执行与验证 |
|---|---|
| 查询、解释、只读调查 | 定向读取必要证据并直接回答，无需维护验收 |
| 文档或局部工具修改 | 检查相关链接、技能入口或具体回归；使用 `--scope docs` 或 `tools` |
| 单个已有文本或单位属性 | 核对实际引用或有效值，修改后定向读回。共享键或父对象先查影响范围 |
| 涉及多组件的模组/地图修改 | 按受影响组件选择检查，需综合静态检查时对明确目标使用 `--scope mod` |
| 共享工具调整或完整测试 | 运行工具、文档及实际目标所需检查；无活动项目时分别执行 `tools` 与 `docs` |
| 部署、恢复 | 用户请求或已授权任务确实需要时执行，保留路径保护与恢复能力 |

- **多项任务与续做：** 按[逐项交付](skills/sc2-tools-validation/SKILL.md#multi-item-delivery)跟踪原始要求和后续调整，收到“继续”先恢复未完成项；交付时分清候选、正式源码、部署和实际验收并列明阻塞与未验范围；搁置或取消事项保持关闭，除非重提或有新证据。复用未变规则与证据，相同输入已通过检查不盲目重跑；信息足够直接执行，复杂且有实质选择时先计划。
- **工具故障恢复与 Python 环境：** 若 patch helper 或工具报 `os error 206` 或替换失败，按[上下文效率指南](wiki/implementation/agent-context-efficiency.md)精确替换、保留编码与换行，并按受影响范围运行 `python tools/test-suite.py --scope tools|docs|mod` 或对应回归。若默认 `python` 不在 `PATH` 中或缺少 `lxml`/依赖，Windows 下优先使用工作区隔离环境 `integrations/sc2-editor-mcp/.venv/Scripts/python.exe`（Python 3.12），其次回退本机 Python 3.12+。
- **服务边界：** 本工作区专注模组与地图开发，不提供整项目汉化、翻译知识库、自动 UI 提取或百科生成；开发所需 `GameStrings`/`ObjectStrings` 键维护、字符串锚点与编码检查由 `sc2-localization` 与本地工具负责。
