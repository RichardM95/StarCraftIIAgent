# StarCraftIIAgent — 星际Ⅱ模组开发智能体

[English](README.en.md)

用于星际争霸Ⅱ自定义战役开发的本地工作区，提供开发规则、知识库、查询与校验工具，以及按任务加载的根技能、Galaxy 与 SC2Data 子技能。当前技能入口见下方[任务路由](#任务路由)。

作者：**扯蛋虾米**。统一声明见 [AUTHORS.md](AUTHORS.md)。

[安装指南](setup.md) · [工作区规则](AGENTS.md) · [Wiki](wiki/index.md) · [工具指南](tools/README.md) · [完整开发示例](wiki/guides/development-conversations.md) · [离线构建与测试](wiki/guides/offline-testing.md)

## 快速开始

1. **加载规则。** 在助手中打开本工作区，发送“先读取 AGENTS.md 和 skills/sc2-project-entry/SKILL.md，再处理我的任务”。宿主未自动发现技能时，也可直接读取这些文件。
2. **运行基础自检。** 源码 ZIP 解压或克隆后，在仓库根目录运行下列命令。需要 Python 3.12，无需 Git、项目配置或 SC2 安装。随附样本应显示 1 个目标数量参数和 1 项待处理，预览只读。

   ```powershell
   python tools/check-source-download.py --ui-language zh-CN
   ```

3. **提供目标。** 修改模组前，发送“我的主 Mod Components 文件夹是 `<实际路径>`，请完成项目初始化”，再提出具体任务。只研究官方案例或检查一张地图时，可以直接给出目标，无需切换主项目。

初始化会运行 `tools/init-project.py`，递归检查依赖并生成本机 `agent-config.json`，无需手工编辑 JSON。新克隆没有此文件是正常情况。Components 是编辑器保存出的组件文件夹；只有 `.SC2Mod` / `.SC2Map` 归档文件时，先按[初始化指南](wiki/guides/project-initialization.md)和[归档指南](tools/README.md#打包组件与格式转换)确认读取或转换方式。

<a id="常见场景示例"></a>

## 从你的第一项任务开始

| 可以直接发送的请求 | 第一次回复应给你什么 |
|---|---|
| “只读查询 <单位 ID> 的有效生命和武器。” | 单位 ID、有效值和实际来源。 |
| “纠正 <Tooltip 键> 的一个错字，保留占位符。” | 实际消费者、修改后文字和键读回结果。 |
| “给 <地图.SC2Map> 预览 玩家 1 只触发一次的撤离逻辑。” | 目标地图、区域、条件及拟修改行为。 |
| “用 <地图.SC2Map> 的独立副本运行撤离检查。” | 实际候选、执行的检查和获得的证据。 |

[完整开发示例与多轮对话](wiki/guides/development-conversations.md)

## 按任务准备环境

基础工具推荐 Windows 和 Python 3.12。使用共享 CLI/MCP 时安装独立的 Python 3.12+ 环境。离线 Galaxy 编译还需要 Node 22+ 和已安装的前端。编辑器与游戏验收需要本机 SC2，正式 XML schema 校验需要 lxml 或 xmllint。[安装指南](setup.md) · [完整集成回归与 Windows UAC 补验](wiki/guides/shared-tools.md)

中文对话与工具提示可显式选择 `--ui-language zh-CN`。SC2 数据语言另外用 `--locale`。 [语言选项](wiki/guides/agent-language.md)

## 用 SC2Graph 查来源和影响范围

打开目标地图或模组后，直接描述要查的对象。智能体按问题选工具，单个字段改值和有效值核对仍走物编工具。

| 你可以这样问 | 智能体会核对什么 |
|---|---|
| “找 Kerrigan 的官方模型，列出前五个候选。” | 逻辑路径、资源提供方和覆盖顺序。 |
| “改这个技能会影响哪些按钮和单位？” | 按对象 ID 查引用，区分直接和间接影响。 |
| “谁调用了这个 Galaxy 函数？” | 静态调用链和源码位置，能映射时回到可编辑的 GUI 节点。 |

通过 [共享 CLI/MCP](wiki/guides/shared-tools.md) 接入。运行 `python tools/sc2-local.py --ui-language zh-CN graph --help` 查看命令。Galaxy 符号和调用链可独立查询。首次查素材时若提示缺少索引，按 [SC2Graph 指南](wiki/guides/sc2graph.md) 建库。索引和预览保存在项目源码之外。

## 近期更新

- **智能体任务入口**：选择项目后，运行 `python tools/sc2.py start --query GUI --limit 2 --json --ui-language zh-CN` 核对当前源码、问题记录和检查建议。用 `python tools/sc2.py rules --json --ui-language zh-CN` 查看可执行的检查规则。[命令指南](tools/README.md)
- **触发器与物编**：正式地图和模组优先使用物编，其余逻辑通过可编辑的 GUI 触发器实现。[GUI 审计](wiki/guides/trigger-author.md)覆盖源码和生成结果。[临时副本管理](docs/agents/project-data.md)提供任务目录、保留和回收流程。
- **GUI 离线生成**扩展了控制流、数组初始化、部分结构体、带参数的线程动作与字面 Bank 预载。新增的只读覆盖扫描可定位目标地图、模组及其活动依赖中各声明的首个失败点。 [触发器工具链](wiki/guides/trigger-pipeline.md)
- **离线构建**按目标解析并登记 Mods、Campaigns、官方缓存与游戏安装位置。构建会记录输入和工具能力指纹，依赖或工具变化后需要重新生成。 [项目隔离与接入](wiki/guides/trigger-pipeline.md#新模组接入与多项目隔离)
- **B98370 隔离样例**记录了原生保存、重开及离线打包运行结果。需要在游戏中继续加载或发送已授权指令时，可按指南校验窗口焦点与可见文字。 [样例证据](wiki/guides/trigger-pipeline.md#b98370-覆盖诊断与扩展边界) · [离线测试指南](wiki/guides/offline-testing.md)

## 验证流程：离线优先

- **查询、文档和静态检查**：不启动编辑器或游戏。
- **地图运行验证**：优先使用离线生成、类型检查、独立 MPQ 打包和直接游戏测试，自动收集本次 Bank 与日志。
- **生成缺口诊断**：不支持的 GUI 结构会报告文件、节点和原因，先定位并修复离线生成缺口。
- **原生操作与编辑器验收**：必须原生保存或专项编辑器验收时，说明具体原因后使用编辑器。

离线生成支持已确认字符串映射的 `catalogentry`，以及带 `ValueParam` 索引的 `catalogfieldpath`。索引数量不匹配、引用缺失或类型检查失败会阻止游戏启动。

可以直接说：“用 `<地图路径>` 的独立副本测试本次修改，优先跳过编辑器，报告检查范围和实际结果。”支持范围、较长场景、后台任务和证据要求见[离线测试指南](wiki/guides/offline-testing.md)。

智能体维护的 SC2Compiler 选择性吸收了 [GalaxyScriptCompiler 的部分源码](integrations/sc2-compiler/UPSTREAM.md)，结合本地项目依赖解析、GUI 诊断映射和 SC2Graph 符号分析。编译核心已随仓库提供，离线静态检查不能替代原生编辑器验收。冒烟通过只证明本次脚本执行与短时间游戏推进；任务条件、视觉表现和存档兼容需分别验证。离线路线可以达到 `packaged runtime passed`，不会因此授予 `Editor accepted`。

## 功能概览

| 任务 | 能做什么 | 需要提供什么 | 编辑器与游戏验证 |
|---|---|---|---|
| 单位、技能与科技 | 查询有效值和数据链，修改属性，制作技能、升级与单位变体 | 项目路径、对象 ID、期望行为；已有信息由智能体查询 | 先静态检查；需要时直接游戏验证，编辑器验收按需进行 |
| Actor、模型与音效 | 排查表现链，查询官方素材，替换外观或接入特效 | 对象、目标外观或异常现象 | 需要观察动画、附着点、声音和实际画面 |
| GUI 触发器与攻击波 | 制作目标、计时器、胜败和对白，缩放或迁移攻击波 | 明确地图、玩家、条件及目标对象 | 支持的 GUI 子集可离线生成并直接游戏验证；原生保存按需进行 |
| Bank 与战役存档 | 设计战役存档、兼容旧档，接入任务结算与解锁 | 存档需求、已有 Bank 与结算入口；已有信息由智能体查询 | 需要新旧档加载、保存及进度验证 |
| 手写 Galaxy 与离线检查 | 维护已确认的手写源码，使用已安装前端进行离线编译诊断 | 源码入口、目标组件与实际依赖；离线编译另需 Node 22+ 和前端 | 静态前端检查语法、符号与类型；引擎兼容性由实际运行验证 |
| 官方案例与数据研究 | 查询官方数据、触发器案例及资源引用链 | 对象 ID、机制描述或组件范围 | 参考命中后仍需核对目标项目实际加载的依赖 |
| 开发文字 | 维护玩家文字键、语言文件与缺失字符串锚点 | 对象、文字显示位置、目标数据语言 | 需要核对游戏显示；不提供整项目汉化服务 |
| 地形与场景 | 调查地图，按当前支持范围制作独立副本、摆放物件和调整地形 | 有效地图基底、输出路径、布局与保留约束 | 按具体操作查询能力；视觉、通行与保存重开分别验证 |
| 单位迁移与层合并 | 分析来源、数据链、冲突和资源，按明确方案导入 | 来源、目标、单位列表或层优先级 | 导入后验证生产、技能与表现；层合并不等于完整迁移 |
| 图标制作与检查 | 按身份、玩法和派系参考制作或重绘图标，检查小尺寸辨识度及指定 DDS 格式 | 原图或用途、目标尺寸与压缩格式、视觉参考；格式检查需要 Pillow | 候选压缩后回读，替换后检查实际界面显示 |
| 肉鸽机制 | 设计和排查天赋、抽取、商店、奖励、叠层与跨图恢复 | 项目规则、条目或可复现的异常 | 分别验证领取、满层、重复操作及存档恢复 |
| 天赋清单导出 | 探测 UserData 与静态 GUI 注册，按项目映射导出双语 Excel，解析说明基础数值 | 模组路径、字段与品质映射；Excel 导出需要 openpyxl | 回读工作簿并报告缺失、歧义和未解析项；运行时加成另验 |
| 检查、部署与项目资料 | 静态校验、日志排错、部署预览及授权部署，维护设计与问题账本 | 明确目标、检查范围或复现材料 | 分别记录静态检查、按需编辑器验收与实际游戏结果 |

本地 Python 工具可独立运行。需要共享能力时见 [SC2 CLI/MCP](wiki/guides/shared-tools.md)。

数据查询会说明本地覆盖、继承和依赖来源；静态解析无法确定的合并规则或缺失依赖会单独列出。升级、行为和触发器还可能在运行时改变数值，游戏内最终表现需要实际验证。预览图用于检查布局和数据，实际画面与寻路以编辑器和游戏观察为准。

## 进阶指南

### 任务路由

智能体先读取 [AGENTS.md](AGENTS.md)、当前配置和 [wiki/index.md](wiki/index.md)，再由[项目入口技能](skills/sc2-project-entry/SKILL.md)路由到专用技能。Galaxy 与 SC2Data 子技能由各自根技能继续路由；[AGENT.md](AGENT.md)提供身份与知识架构说明。

| 任务 | 根技能 |
|---|---|
| 项目身份与统一路由 | [sc2-project-entry](skills/sc2-project-entry/SKILL.md) |
| 素材索引、引用与调用链 | [sc2-graph](skills/sc2-graph/SKILL.md) |
| Catalog XML／Actor 表现 | [sc2-catalog-xml](skills/sc2-catalog-xml/SKILL.md) · [sc2-actor-system](skills/sc2-actor-system/SKILL.md) |
| GUI 触发器／攻击波／Boss 战 | [sc2-map-triggers](skills/sc2-map-triggers/SKILL.md) · [sc2-attack-wave-scaling](skills/sc2-attack-wave-scaling/SKILL.md) · [sc2-boss-encounters](skills/sc2-boss-encounters/SKILL.md) |
| 手写 Galaxy／Bank 存档 | [sc2-galaxy-scripting](skills/sc2-galaxy-scripting/SKILL.md) · [sc2-bank-system](skills/sc2-bank-system/SKILL.md) |
| 开发文字与锚点／命名与说明 | [sc2-localization](skills/sc2-localization/SKILL.md) · [sc2-data-naming-and-text](skills/sc2-data-naming-and-text/SKILL.md) |
| 美术入口与 M3 模型 | [sc2-art](skills/sc2-art/SKILL.md)（[sc2-icon-art](skills/sc2-icon-art/SKILL.md) · [sc2-unit-portrait](skills/sc2-unit-portrait/SKILL.md) · [sc2-unit-actor-art](skills/sc2-unit-actor-art/SKILL.md)）· [sc2-m3-modeling](skills/sc2-m3-modeling/SKILL.md) |
| 地形／单位迁移／官方素材 | [sc2-terrain-editing](skills/sc2-terrain-editing/SKILL.md) · [sc2-unit-migration](skills/sc2-unit-migration/SKILL.md) · [sc2-official-assets](skills/sc2-official-assets/SKILL.md) |
| 校验部署／编辑器交接／CLI 与 MCP | [sc2-tools-validation](skills/sc2-tools-validation/SKILL.md) · [sc2-editor-handoff](skills/sc2-editor-handoff/SKILL.md) · [sc2-shared-tools](skills/sc2-shared-tools/SKILL.md) |
| 肉鸽机制与双语天赋导出 | [sc2-roguelike-mechanics](skills/sc2-roguelike-mechanics/SKILL.md) · [sc2-roguelike-talent-export](skills/sc2-roguelike-talent-export/SKILL.md) |

### 文件结构与项目资料

```text
StarCraftIIAgent/
├── README.md / README.en.md    使用说明
├── AGENTS.md / AGENT.md        工作区规则 / 身份说明
├── AUTHORS.md                 作者声明
├── setup.md / setup.en.md      安装与配置指南
├── agent-config.json          初始化后生成，本机使用，不分发
├── skills/                    按任务加载的根技能与子技能
├── tools/                     查询、校验、部署及 XSD schema
├── integrations/              可选共享工具与模型集成源码
├── wiki/                      通用开发规则、参考与指南
├── docs/                      套件开发资料
├── DataEditorXML/             官方数据参考导出
├── DesignDocument.md          通用能力来源
├── editor-tests/              本机独立测试地图，不分发
├── .runtime/                  本机候选、构建、报告与缓存，不分发
└── publish/                   发布产物，不作为编辑源
```

实际主模组、编辑源和地图路径由配置解析。`in_place` 直接编辑所选源；`workspace_copy` 编辑指定副本，按需部署。手写脚本入口及 include 顺序从目标 Triggers 核对。

运行 `python tools/project-paths.py --ui-language zh-CN` 定位项目资料。默认资料目录为主模组旁的 `<模组名>.agent`，初始化可用 `--project-data-dir` 指定；读取和初始化不创建空资料目录。项目设计、机制与跨次问题写入该目录的 `docs/`，来源摘要写入 `docs/sources.md`；索引、报告与临时调查放入 `runtime/`。项目文档可单独版本管理，运行文件默认忽略；套件 wiki 维护通用规则。详见[项目资料说明](docs/agents/project-data.md)。

Git 分发通用规则、技能、源码、测试和参考资料；`projects/`、`editor-tests/`、根目录 `.SC2Mod/`、本机配置、`.runtime/`、环境变量、虚拟环境、报告、凭据与个人模型设置不分发。新机器应重建环境和索引。`editor-tests/` 中的本机地图与 `tests/fixtures/` 中需版本管理的通用测试样例分开维护；日志和任务回执放入 `.runtime/`。

### 清理与提交

一次性诊断脚本和调查结果放入 `.runtime/`；确认可复用的实现与回归样例再整理到 `tools/`、`integrations/` 或测试目录。清理前检查引用和任务归属，保留仍在使用的地图、Bank、备份及运行证据。

提交前使用 `git status --short` 和 `git diff --check` 检查范围，按文件暂存本轮改动；多个会话共用工作区时，分别提交各自修改。`.gitignore` 仅控制未跟踪文件，不能移除已跟踪的本机产物；用 `git ls-files -ci --exclude-standard` 检查此类遗漏。不要批量忽略 `.json`、`.log`、地图归档或测试目录，以免漏掉通用样例、清单和回归证据。

### 工具与可选扩展

| 需求 | 入口 |
|---|---|
| 工具、命令卡审计、日志、归档转换与索引 | [工具指南](tools/README.md) |
| 项目初始化、切换与依赖排错 | [安装指南](setup.md)、[初始化指南](wiki/guides/project-initialization.md) |
| 官方数据、触发器与素材参考 | [Wiki 路由](wiki/index.md)、[CASC 缓存](wiki/reference/official-casc-cache.md) |
| 地形操作与单位迁移 | [地形指南](wiki/guides/sc2-terrain-editing.md)、[迁移指南](wiki/guides/unit-migration.md) |
| 离线构建与自动游戏验收 | [离线测试指南](wiki/guides/offline-testing.md) |
| GUI 生成覆盖、依赖上下文与失败诊断 | [触发器工具链](wiki/guides/trigger-pipeline.md) |
| CLI/MCP | [SC2 CLI/MCP](wiki/guides/shared-tools.md) |

按修改范围选择检查，命令均从工作区根目录运行：

| 检查范围 | 命令 | 前提 |
|---|---|---|
| 使用说明与技能文档 | `python tools/test-suite.py --ui-language zh-CN --scope docs` | 不要求活动项目 |
| 通用工具回归 | `python tools/test-suite.py --ui-language zh-CN --scope tools` | 不要求活动项目 |
| 模组或地图组件 | `python tools/test-suite.py --ui-language zh-CN --scope mod --mod-dir "<Components路径>"` | 有效目标及所需依赖；不传目标时使用当前项目 |
| 共享 SC2 工具集成回归 | `python tools/test-suite.py --ui-language zh-CN --scope integration` | 已安装共享工具独立环境；先退出 SC2 游戏 |

地图和临时外部目标应显式指定，参数以工具 `--help` 为准。Windows 目录符号链接权限不足时，按[集成回归指南](wiki/guides/shared-tools.md)使用可选 UAC 补验，并分别报告普通回归与补验结果。

攻击波工具可用 `python skills/sc2-attack-wave-scaling/scripts/wrap_attack_wave_counts.py "<地图路径>/Triggers"` 只读检查，`--apply` 写入，`--check` 检查数量包装；使用前加载对应技能并核对实际 GUI 定义。

编辑器保存后按实际语言运行 `python tools/audit-gamestrings-anchors.py --ui-language zh-CN --locale <实际locale> --fill` 恢复缺失玩家文字锚点；`--fill` 会写入。部署先用 `python tools/deploy-mod.py --ui-language zh-CN --dry-run` 核对方向，按用户授权范围执行复制。

### 中英双语使用

使用层提供中英文页面，技能与深层技术参考保持单一来源，由智能体按所选语言解释。[语言规则](wiki/guides/agent-language.md)支持自动选择、临时 `--ui-language` 和固定偏好。`python tools/agent-language.py --ui-language zh-CN` 只读查看；`--set en`、`--set zh-CN` 或 `--set auto` 显式保存。界面语言不改变 SC2 `--locale`、配置或索引身份。

## 限制与排错

### 硬性规则

[AGENTS.md](AGENTS.md)是规则入口：新触发器优先 GUI；地图通过模组导出的 GUI action 接线。只修改实际开发源，不手改 `MapScript.galaxy`、`Lib*.galaxy` 等生成脚本或 `publish/`。

详细 XML、Galaxy 和源文件保护规则由 [AGENTS.md](AGENTS.md) 及专用技能维护。验收按证据分别报告 `static validation passed`、按需的 `Editor accepted` 与有明确范围的 `packaged runtime passed`；静态检查本身不能证明游戏通过。

### 编辑器与能力边界

地形、地图扩建和场景布置先查询当前能力；支持的操作可写入独立 Components 副本。保存、重开、视觉核对、未支持操作的实验及过场制作依赖实际编辑器。GUI 控制已验证可用且获得授权时可由智能体完成，无法执行的必要步骤交给用户。地形实验先保留原始保存差异，再按[交接流程](wiki/guides/editor-handoff.md)处理锚点。

需要桌面操作时，可选用独立安装的 agent-desktop；通过其 `skills get desktop` 和 `skills get platform` 读取当前版本的操作指南。个人安装的 `$agent-desktop` 技能不会随此仓库分发。后台截图可用不代表控件可操作；前台键鼠按当前任务许可使用，保存后核对实际文件和重开结果。普通检查仍优先使用离线工具。

不要在项目模组作为外部 override 激活时打开 Blizzard 地图。添加依赖使用地图 → Modules → Dependencies。打开和保存 Blizzard 地图需要 SC2 账号登录。开发文字维护不包含完整汉化、翻译知识库、自动 UI 文本提取或百科产品。

### 常见问题

- 无法读取规则或技能：确认打开的是本工作区，宿主具备本地文件访问能力，`AGENTS.md`、项目入口技能和 `wiki/index.md` 存在，Python 可执行。
- 未选择项目：提供主 Components 模组路径完成初始化；tools/docs 范围检查和显式目标研究仍可独立进行。
- 初始化提示官方依赖未解析：先检查[CASC 缓存覆盖](wiki/reference/official-casc-cache.md#初始化中的官方依赖未解析)，恢复工具读取证据后再重试；缓存缺项不代表游戏缺少依赖。
- 缺少可选工具：按接入指南重建本机环境；注册成功与客户端实际连接成功分别确认。
- `os error 206` 或字符串替换失败：按[恢复指南](wiki/implementation/agent-context-efficiency.md)缩小操作，保留编码和换行，并运行相关范围检查。
- 运行问题：提供实际地图或模组、复现步骤、编辑器版本、日志及截图；按[运行时排错指南](wiki/implementation/runtime-diagnostics.md)调查。
