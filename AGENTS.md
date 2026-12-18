# AGENTS.md — 入口文件

[English](AGENTS.en.md)
## 离线优先制作与验收

先离线生成、检查和按需运行。GUI 改可编辑源码，查询和预览走 CLI 或 MCP。地图用 `sc2_validate_run_test` 构建、打包并直接启动。遇生成缺口先诊断补齐，回归并复验当前项目。仍受阻或缺原生证据时说明原因，按 `agent-desktop` → `computer-use` 交接。明确原生请求和专项编辑器验收直接走交接。离线达标即停。[离线流程](wiki/guides/offline-testing.md)

生命周期的 `Editor accepted` 是按需分支；离线运行可从 `static validation passed` 直接达到有范围的 `packaged runtime passed`，不冒充编辑器验收。账本 `Validation Route: offline` 需要 `Offline Validation` 和实际运行证据；旧账本缺省走 `editor`。


**作者：扯蛋虾米。** 统一作者声明见 `AUTHORS.md`。

**本文件是工作区规则入口。** 需要项目路径时读取 `agent-config.json`；需要领域文档时从 `wiki/index.md` 路由；仅在路由器未覆盖时打开 `wiki/catalog.md`。`README.md` 是面向人类的概述，`wiki/reference/editor-guide.md` 是 SC2 Editor 工作流笔记。

## 使用语言

按[语言选择规则](wiki/guides/agent-language.md)输出：用户明确语言指令优先，其次固定个人偏好、当前用户自然语言、系统语言。首次需要偏好时运行 `python tools/agent-language.py --json` 只读查询；不因路径、代码或引用中的英文切换语言。工具调用显式传 `--ui-language zh-CN` 或 `--ui-language en`。优先阅读所选语言的使用指南；技能与技术资料保持单一规则来源，按所选语言解释。界面语言不改变 SC2 `--locale`、项目配置、对象 ID 或精确验收状态。普通查询不保存偏好。

> **项目初始化规则：** 当用户给出主 `.SC2Mod` Components 文件夹路径并要求初始化或选择项目时，直接运行 `python tools/init-project.py "<主Mod文件夹路径>"`。该工具负责推导 SC2/Mods/Maps 路径、递归解析依赖并写入 `agent-config.json`；不要要求用户手工编辑 JSON。仅当目录不是标准 `<StarCraft II>/Mods/<Name>.SC2Mod` 布局且无法推导时，才询问缺失路径。初始化后检查“模组身份”是否与所选项目相符，不要猜测 Bank、Library ID 或代码前缀。

> **本地 CASC**　已知官方素材虚拟路径时，优先用 `python tools/sc2-official-cache.py extract --asset "<虚拟路径>" --output "<新文件>" --ui-language zh-CN`。默认用内置 x64 原生 CascLib。不要把 MCP 的同名 .NET 库传给原生工具。读取错误与恢复见[本地 CASC](wiki/reference/official-casc-cache.md)。

> **官方依赖诊断：** 初始化报告官方组件未解析时，先按 [CASC 官方依赖缓存](wiki/reference/official-casc-cache.md#初始化中的官方依赖未解析) 核查游戏内置来源与缓存覆盖。缓存未收录不等于游戏缺少依赖；先恢复工具读取证据，再重试严格初始化。

> **编辑规则：** 初始化后遵循 `agent-config.json` 的 `project.source_mode`。`in_place` 直接编辑配置的主模组；`workspace_copy` 编辑 `project.source_mod` 指定的副本（相对工作区或绝对路径，缺失时停止写入）并通过 `tools/deploy-mod.py` 部署。绝不编辑 `publish/`。
>
> **Galaxy 编辑规则：** 从当前项目的 Triggers 核对手写源码入口和 include 顺序，仅修改手写源码；绝不直接编辑 `Lib*.galaxy`、`MapScript.galaxy` 或其他编译输出。
>

> **维护规则：** 套件 wiki/ 维护可复用的开发规则与参考。项目设计、机制约定与跨次问题保存到项目资料目录（用 `python tools/project-paths.py` 定位），直接更新主题当前状态；必要时记录决策原因，不写修改流水账。
>
> **日志规则：** 记录决策和原因，而非实现摘要。链接到规范页面；不要添加冗余的文件列表、验证输出、问题详情或 commit hash。使用 Git 历史查看先前状态。
>
> **问题工作流规则：** 原生编辑器路线的问题遵循 `reported` → `root cause confirmed` → `source fixed` → `static validation passed` → `Editor accepted` → `packaged runtime passed`。编辑前要求有效值证据：对于统计数据，记录本地单位、父对象、继承值和目标覆盖值；对于 UI 文本，识别文本类型是世界悬停、选择面板、命令卡按钮、tooltip 还是编辑器文本。交付结论必须使用上述精确状态：静态工具全绿只能报告 `static validation passed`；没有编辑器重载/保存证据时不得写 `Editor accepted`，没有游戏内复现步骤与结果时不得写 `packaged runtime passed`。
>
> **研究规则：** 先查本地证据。搜索不再缩小范围时换用其他证据，只有关键事实仍缺失时才总结发现并追问。
>
> **设计摄入规则：** 用户提供项目设计材料时，将持久事实写入项目资料 docs/design/，来源摘要写入 docs/sources.md；需要保存项目事实时先选择项目。仅有可复用且带范围与证据的通用发现进入套件 wiki/。

> **设计与实装冲突时**，按[证据判断规则](docs/agents/retrospective.md#设计与实装冲突时)分别标明已实现、待验证和废弃方案。先核当前可编辑源码及同范围验收，再判断应修文档、测试还是实现。旧方案不得自动触发游戏改动。

## 智能体技能与指导

查 SC2 素材来源、跨文件引用、修改影响或 Galaxy 调用链时，优先按 [sc2-graph](skills/sc2-graph/SKILL.md) 选操作。简单改值和有效值核对沿用领域工具。CodeGraph 用于套件源码。

主智能体默认执行。当前任务须经用户明确允许使用子代理，才可委派给原生子代理、CLI 或 MCP 工作者。许可仅适用于该任务。

### 技能库
统一技能库位于 `skills/`，采用 router + sub-skill 布局。SC2 模组/地图实现任务加载 `skills/sc2-project-entry/SKILL.md`，再按主题加载对应技能；普通文档或工具维护任务只读取相关规则与文件。布局概览见 [Wiki 路由](wiki/index.md)。

工作区内的 `AGENTS.md`、`agent-config.json`、本地 `skills/` 与工具 `--help`/源码是当前契约。所有规则、工具和样例均从本工作区定位；全局技能只负责入口定位。

### 问题追踪
问题记录在提交的 Markdown 账本中，而非 GitHub Issues。见 `docs/agents/issue-tracker.md`。

### 战役研究
将可复用的 SC2 发现捕获到相关 `wiki/` 页面，附来源和范围。先使用 `tools/sc2-catalog-query.py` 查询当前项目、依赖和已有 TXT 导出；需要具体官方或合作案例时，用 `tools/sc2-reference-query.py` 限定组件、catalog 类型和结果数量，再打开命中的 XML 片段。见 `docs/agents/research.md`。

## 项目与资料

仅当本机 `agent-config.json` 缺失时视为未选择项目。按配置和 Triggers 核对身份及依赖。用 `python tools/project-paths.py` 定位项目资料。通用能力来源见 `DesignDocument.md`，通用决策见 `wiki/log.md`。

## DataEditorXML 范围

预包含的导出覆盖 **Wings of Liberty**、**Heart of the Swarm** 和 **Legacy of the Void** 战役/模组层。若战役使用不同基础（Nova、Co-op、自定义扩展），向用户索取该特定导出并更新 `wiki/reference/data-editor-xml.md`。

## 工具故障恢复

若 patch helper 或工具报告 `os error 206` 或字符串替换错误，遵循 `wiki/implementation/agent-context-efficiency.md` 中的恢复指南。使用精确文本替换、保留编码/换行、按受影响范围运行 `python tools/test-suite.py --scope tools|docs|mod` 或对应回归。

## 关键规则（任何代码变更前必须知道）

### 实现顺序：物编优先，剩余逻辑用触发器 GUI

新增、修改、修复和重构先按[物编判断流程](skills/sc2-catalog-xml/SKILL.md#implementation-choice)拆分功能。能由物编可靠实现的部分优先用物编。采用触发器前，说明查过的物编链、无法覆盖的具体条件和 GUI 负责的部分。两层不得重复结算。

### 正式地图和模组使用触发器 GUI
**正式地图、正式模组以及准备合入的候选逻辑**在物编之外必须使用可编辑的触发器 GUI。按[纯 GUI 指南](skills/sc2-map-triggers/references/gui-first.md)依次复用项目定义、原生 GUI、自建 GUI 定义、底层 GUI XML，再修补工具或生成器。遇阻报告具体缺口，完成其他可做部分。不以脚本表达式、隐藏节点或独立 Galaxy 绕过限制。涉及的旧逻辑优先转为物编或 GUI，保留无关旧脚本。

**仅供测试的独立地图可以直接使用自定义脚本**，无需用户另行指定。按[测试地图边界](skills/sc2-map-triggers/references/gui-first.md#test-maps)隔离测试逻辑。正式图副本中准备交付的部分仍执行正式规则。合入前排除测试注入，对照正式基线审计并验证实际交付逻辑。

新增节点按现有分组归类并维护本地化。用当前 Triggers 生成基线，交付前比较顺序和脚本差异。直接编辑 XML 也要传入原始基线运行[审计](wiki/guides/trigger-author.md#gui-脚本审计)。

### 正式地图调用模组使用 GUI action
在模组中定义导出的 GUI action 并从地图调用，按此保守接线实践交接；编译输出仍需核对。链接器行为的已知证据范围见 [触发器查询](wiki/reference/trigger-knowledge.md#编辑器行为的证据范围)。

### Catalog 和 XML 编写
- 写 XML 前运行 `python tools/sc2-catalog-query.py`；需要字段形状或案例时精确查询 `DataEditorXML/*.txt` 或 `python tools/sc2-reference-query.py`。字段名和 ID 区分大小写。组件样例不代表活动依赖。
- 模组源变更验证实际目标组件；工具与文档改动使用对应 scope 或具体回归，跨模块调整按主入口执行综合验收。
- 新增或修改 Catalog 文字时，玩家文字写入目标语言的 `GameStrings.txt`，数据编辑器文字写入同语言的 `ObjectStrings.txt`。按 [sc2-localization](skills/sc2-localization/SKILL.md) 核对有效引用、交付前审计，并在 Editor 保存后按需补齐。
- 编写、改写或审核天赋、技能、升级、按钮和状态的玩家说明时，使用[数据命名与说明文本技能](skills/sc2-data-naming-and-text/SKILL.md)。

### SC2 Modding XML 规则
- XML 注释和属性值只用 ASCII 字符
- `AbilAutoCmd` 按钮类型在 SC2 的 XML schema 中无效 — 不要添加
- `CBehaviorBuff` 不支持 `InitEffect` — 不要提出使用它的架构
- 纯注释 catalog 会被 SC2 解析器拒绝 — 每个 catalog 必须有实际条目
- 编辑前检查依赖链中是否已存在 validator/entity，避免重复

### Galaxy Script 规则
- 局部变量必须提升到函数体最顶部，在任何可执行语句之前
- 手写 Custom Script 按保守兼容策略使用 `while (...)` 和显式赋值（如 `i = i + 1;`）；这不证明其他语法在所有 Galaxy 环境中无效。具体语言/API 与生成结果按目标证据核对。
- Include 指令必须使用无扩展名的相对路径（如 `include "Scripts/MyScript"`）
- `MapScript.galaxy` 和 `Lib*.galaxy` 均为只读生成物。测试脚本写在隔离测试地图的可编辑源码中

## 需要 SC2 Editor GUI 的验收与操作

用户要求打开 `.SC2Map`、`.SC2Mod` 或任务需要原生编辑器时，按 `agent-desktop` → `computer-use` 的顺序操作配置中的 `Support64\SC2Editor_x64.exe`。切换控制工具前重新确认同一会话、文档和操作授权。目标路径、启动分支和保存证据按[编辑器交接](wiki/guides/editor-handoff.md#打开地图和模组)核对。

- 打开和保存 Blizzard 地图（需要 SC2 账号登录）
- 地形编辑、地图扩建、场景布置、桥梁/隧道连接先加载 `skills/sc2-terrain-editing/SKILL.md`，按明确指定的地图查询能力与证据范围；任务物件和 GUI 组织同时加载 `skills/sc2-map-triggers/SKILL.md`。已实现操作可写入独立 Components 副本，缺口按该技能做单项编辑器实验；完整编辑器对齐为可选扩展。已获授权且 GUI 控制经验证可用时，智能体可执行编辑器操作；仅将无法执行的必要步骤交给用户。验收按实际操作、产物和观察结果分别记录。
- 过场动画和 cinematics
- 原生保存 Components 时，智能体用已授权的桌面工具完成保存，从目标路径重开并读回修改。两种控制工具都受阻时，只交接剩余步骤。

## SC2 Editor 注意事项

- **绝不**在项目模组作为外部 override 激活时打开地图 — 会加载模组版本而非原版
- **添加依赖：** Map → Modules → Dependencies → `<ModName>.SC2Mod`

## 独立工作区与按需执行

需要临时 Components 副本时，先用 `python tools/runtime-storage.py start "<任务名>" --purpose development --ui-language zh-CN` 领取任务目录，同一任务的候选和复验共用该目录。按用途可选 `validation`、`offline-test` 或 `diagnostics`。完成交付并确认无在用副本后执行 `finish <id>`，失败加 `--failed`。仅存放可重建的内容，需要保留时先 `pin <id>`。历史目录只盘点。见[副本管理](docs/agents/project-data.md#临时副本)。

本目录是独立的 StarCraftIIAgent 开发工作区，Git、忽略规则、工具、技能与开发资料由本目录维护。用户相对输入以本工作区为基准；开发项目由 agent-config.json 定位，project.source_mod 的相对路径也以本工作区为基准。

| 请求 | 执行与验证 |
|---|---|
| 查询、解释、只读调查 | 定向读取必要证据并直接回答，无需维护验收 |
| 文档或局部工具修改 | 检查相关链接、技能入口或具体回归；使用 --scope docs 或 tools |
| 单个已有文本或单位属性 | 核对实际引用或有效值，修改后定向读回。共享键或父对象先查影响范围。 |
| 涉及多组件的模组/地图修改 | 按受影响组件选择检查，需要综合静态检查时对明确目标使用 `--scope mod`。 |
| 共享工具调整或完整测试 | 运行工具、文档及实际目标所需检查；无活动项目时分别执行 tools 与 docs |
| 部署、恢复 | 用户请求或已授权任务确实需要时执行，保留路径保护与恢复能力 |

**多项任务与续做**　按[逐项交付](skills/sc2-tools-validation/SKILL.md#multi-item-delivery)跟踪原始要求和后续调整。收到“继续”先恢复未完成项。交付时分清候选、正式源码、部署和实际验收，列明阻塞和未验范围。用户搁置或取消的事项保持关闭，除非用户重提或新证据需要复核。

同一任务复用未变化的规则和证据；源文件、配置或实现变化后复核相关部分，保留索引新鲜度与发布前检查。相同输入与实现下已通过的检查不重复运行，专项交付说明验证范围。信息足够时直接执行，复杂且存在实质选择的任务再形成计划。

本工作区专注模组与地图开发，不提供整项目汉化、翻译知识库、自动 UI 文本提取或百科生成。开发所需 GameStrings/ObjectStrings 键维护、字符串锚点与编码检查仍由 sc2-localization 技能和本地工具负责。
