# GUI 写入与离线 Galaxy 工具链

作者：扯蛋虾米。

共享 CLI/MCP 新增 `sc2_trigger_write`、`sc2_trigger_generate`、`sc2_galaxy_check`、`sc2_trigger_package`。
使用 [共享工具](shared-tools.md) 的项目打开、候选审阅及提交入口。
已有项目源和生成 Galaxy 的保护规则仍适用。

## Galaxy 统一检查

CLI、MCP、打包和图谱共用固定版本的 Python SC2Compiler。用 `sc2_galaxy_check` 的 `build_id` 检查当前 GUI 构建，或用 `entry` 检查指定源码。编译器沿当前入口检查循环 include，共享依赖只访问一次。图谱用同一词法器记录定义、调用、读取、写入和读写，按文件及局部作用域绑定，并保留 GUI 行号映射。图谱缓存随编译器和绑定器指纹更新。

SC2Compiler 选择性吸收[上游部分编译模块](../../integrations/sc2-compiler/UPSTREAM.md)，由智能体提供项目依赖、GUI 位置映射和验证决策。核心随仓库提供，使用 `python tools/sc2.py compiler --ui-language zh-CN` 检查，缺失或损坏时加 `--repair` 从本地 Git 恢复。仅匹配编辑器版本及全部有效脚本摘要时绑定官方布局。更换版本后重启常驻服务并重新生成构建。

### 增量验证

Windows 上，日常静态检查默认按需启动工作区常驻服务。CLI 的 `coverage --check-static` 和 MCP 或本地共享操作 `sc2_trigger_coverage(check_static=true)` 使用同一条覆盖检查路径。已有构建或源码的 `sc2_galaxy_check` 在本地核验输入后将编译请求交给服务，最终诊断、来源映射和验收判定仍在调用端完成。只看 GUI 声明、图谱符号提取及显式强制重编不启动服务。

```powershell
integrations/sc2-editor-mcp/.venv/Scripts/python.exe tools/sc2.py coverage --target "<Components 目录>" --mods-dir "<Mods 目录>" --installation "<游戏目录>" --check-static --compact --stats --ui-language zh-CN
```

服务使用当前用户 DPAPI 保护的命名管道凭证，同一工作区和运行环境下串行复用。默认空闲 300 秒退出，`SC2_COMPILER_IDLE_SECONDS` 可设为 1 至 3600 秒。用相同 Python 和环境运行 `python tools/sc2.py compiler --status --ui-language zh-CN` 查看进程及调用次数，将 `--status` 改为 `--stop` 可停止当前实例。服务不可用时回退本地验证，后台编译进程失效时回退单次隔离编译。

- 默认仅使用内存。`--incremental` 或 `SC2_COMPILER_CACHE=disk` 允许跨服务重启复用已验证的完整编译结果，以及常驻后端生成的函数记录和前端类型检查证据。磁盘缓存依赖 Windows DPAPI 和 pywin32，位于 `.runtime/sc2-compiler-cache/`，完整报告最多 16 个槽位，每份上限 2 MiB。函数记录与函数语法树共用另外 4 个槽位，单份压缩后上限 12 MiB。XML 节点索引和生成快照独立占用 4 个槽位，每份压缩后合计上限 48 MiB，节点索引、组装数据和可选片段各自解压上限 192 MiB。按用户、工作区、解释器、编译器、选项和脚本命名空间隔离。损坏、超限或上下文不匹配时回退重算。迁移无需携带缓存。
- `--no-service` 或 `SC2_COMPILER_SERVICE=0` 关闭常驻服务。`--no-cache` 或 `SC2_COMPILER_CACHE=off` 可强制重编。验收对照使用完整报告，省略 `--compact`。
- `--compact` 用数量代替输入、脚本清单及调用映射，保留诊断、未解析定义、缺口、指纹和验证规则。`--stats` 在标准错误中显示进程、文档和分阶段计数。`triggers` 与 `definitions` 统计实际生成和复用的 GUI 片段，`functions` 统计词法调用关系提示，`compiler` 统计完整编译命中或后端函数指令记录的生成和复用。三者计数范围不同。`compiler.frontend` 记录命中过至少一项类型检查的函数数和复用检查次数，`compiler.disk_restored` 表示恢复过磁盘函数记录，实际复用看 `compiler.reused`。

每轮重新解析依赖和脚本来源、读取文件内容并在交付前复核输入。目标、上下文、工具、依赖图、文档顺序和输入指纹一致时可沿用成功的 GUI 引用检查。脚本也相同时可整体复用生成结果。仅修改初始启用标记或不改变引用的脚本正文时，沿用已通过的引用和所有权检查，但仍重新生成受影响的代码。其他节点变化重新遍历引用，按调用实际读取的定义和参数复用成功检查，失败诊断重新计算。生成阶段按各回调和 GUI 函数实际读取的节点、全局声明和生成状态判断是否重用，重新计算行号和来源摘要。注册顺序、依赖、脚本或结构变化时保守重建。外部资源参与生成时不保留生成快照。正式构建在所属服务进程中复用片段，照常组装初始化顺序、运行探针和清单。

常驻静态覆盖检查会在隔离编译进程工作期间建立 XML 节点索引。索引按文档、库、声明顺序和节点内容定位变化，区分引用相关字段与仅影响生成的字段。开启磁盘复用后，重启时先复核输入清单、依赖顺序和脚本摘要。完全匹配时恢复已组装的脚本、行号映射、调用关系提示和清单，仍执行编译检查并复核物理输入。仅 XML 变化时重新解析新文档，按旧索引判断引用是否需要重查。跨进程仅保存受保护的 JSON 数据，按需解压片段、调用依赖和全局声明。重新核对回调读取的节点、局部符号顺序和初始化状态，复用未受影响的片段并重算行号、来源摘要和初始化顺序。片段超限或无法恢复时回退重新生成。先用内存完成检查后，同一服务可用 `--incremental` 将已核验的快照转存到磁盘。首次写入需要额外序列化时间。统计中的 `disk_fragments` 表示已读回片段证据，实际命中量以 `triggers` 和 `definitions` 为准。`compiler.frontend.local_hits` 统计本次编译内的复用，`reused_checks` 统计先前编译中的复用，`composite_hits` 是其中复合类型命中的子集。

`--stats` 的 `xml_index` 表示新建、读取节点索引或完整恢复。函数语法树用后序的终结符和产生式记录表示。恢复时用当前语法表验证持久化的状态转移。函数来源、签名及函数体摘要匹配时尝试复用，仍逐个读取当前词法符号并核对解析状态，失配处切回常规语法表。所有语义动作照常执行。用 `compiler.syntax.reused` 和 `reused_nodes` 查看完整复用的函数和节点数。完整编译结果命中时不运行语法分析。

完整编译结果仅在成功、证据完整、无缺口且词法与实际加载集合一致时可复用。逐一验证已加载脚本的内容和绑定证据。加载链变化后重新解析源码，重新解析名称、作用域和调用目标。按函数来源、签名、操作和当前操作数类型复用基础类型的赋值、参数、返回值、运算和条件检查。同次编译内可按操作和完整类型形状复用已成功的纯类型判断，支持已知维度的数组、数组引用及完整函数签名。结构体、未解析类型、过深类型、失败结果和缺失的证据重新分析。隔离进程按已定型的函数体、符号、位置、内联依赖等复用优化前的指令记录，重定位记录后重新执行全局布局、链接、跳转及容量检查。词法影响提示不决定验证范围。遇声明错误时回放逐项诊断，避免输出部分构建。

大型单库 UTF-8 文档中，若仅一个触发器的初始开关或一次调用的 ScriptCode 叶文本变化，服务核对原文摘要、改动前后字节和节点证明，再解析改动声明及注册结构。其他调用和参数正文按需解析。布局、引用、多处编辑或不支持的 XML 形态回退完整解析。通过 --stats 的 xml_local 查看命中数。

按调用方保存成功的基础类型参数组合。每次重新解析被调函数和实参，核对参数数量、类型及大小后才能复用。可从 frontend.reused_calls 核对命中。磁盘模式下，大型快照按函数组、XML 声明组和生成证据分块，SQLite 只更新变化块。Windows DPAPI 保护块清单和密钥，AES-GCM 保护块内容。缺少 cryptography 时沿用 DPAPI 整包写入，缺少 DPAPI 时跳过磁盘缓存。缺块、篡改和中断写入导致的快照不一致均重新验证。查看 blocks_written、blocks_reused 及带 xml_ 前缀的统计可区分实际写入和复用。

首次建库与单点重编时，编译子进程和 XML 索引压缩并行执行。压缩结果只在内存中暂存，静态编译及输入复查全部通过后才发布。生成器按本次实际载入的脚本统计原生整型预设常量，重名声明不能作为唯一绑定。语法分析中仅对无附加动作的单值透传规则省去重复出栈和入栈。

每个覆盖请求独立验证官方依赖。大清单并行核验引擎和官方文件，保留引擎错误优先级。大型本地脚本集合先确定覆盖顺序，再并发读取并按原顺序汇总，归档读取保留在所属线程。清单未命中时，在本次已核验的依赖图上重新枚举触发器注册并解析 XML，核对顺序和完整输入清单。磁盘模式可复用受 DPAPI 保护的官方 XML 根标签与条目数。仅限相同内容摘要、解析器及校验实现，仍逐文件检查当前路径、内容、大小和安装身份，重算组件闭包。受保护记录缺失或损坏时回到正常解析。

调用参数证明覆盖已知常量和形状完整的数组及引用。维度或类型不匹配、缺少信息时重新检查。跨进程编译只复制已解码、验证通过且顺序和内容未变的压缩函数组。用 compiler.frames.copied 查看复用组数，用 compiler.frontend.structured_calls 查看非纯基础类型参数组合的命中数。

每轮查询均重新核对输入。普通目录中的独立文件并行计算内容摘要，并检查读取前后的文件身份和元数据。归档成员沿用串行读取。预设父组和参数字段只在当前生成或引用检查中复用。

跨任务恢复先校验整份缓存的完整性，再按目录定位函数组。首次访问一组时才解压并验证对应记录，失效组重新计算。统计中的 compiler.frames 显示已解码组数、跳过的键数和拒绝的组数。精简报告延后解码 used_mappings，完整报告按需加载并核对数量。仅当作用域相同且所有变化都不影响引用时，允许以压缩形式传递引用表。引用变化仍执行完整遍历。

常驻服务在成功生成后释放解析树，保留压缩的 GUI 比较输入和必要的生成证据。热验证先核对注册顺序、依赖图和物理内容摘要，命中后直接复核当前脚本及编译证据。缓存不替代编辑器或游戏内验收。

检查结果的 `validation.rules` 分别给出函数链接、跳转偏移和字节码容量的 `passed`、`failed` 或 `incomplete`。覆盖报告中对应字段为 `validation.galaxy.rules`。检查 `compiler.gaps` 和 `compiler.diagnostics`，区分依赖未齐和已定位的错误。仅在本机编辑器哈希及加载脚本与固定目录匹配时使用文档布局模型。其他情况单列脚本估算。引擎签名取自编译器，GUI 辅助原生声明不写入打包入口。

基础编译失败、循环引用、函数体缺失或核心不可用会阻止打包。B98370 的编辑器二进制哈希匹配后，活动依赖闭包构建、已保存地图的 `MapScript.galaxy` 和本地模组的 `Base.SC2Data/LibXXXXXXXX.galaxy` 入口启用跳转和容量规则。仅在绑定官方目录、实际输入和依赖完整时按确认的越界结果阻断。其他版本和独立片段保持观察。仅当基础编译通过且附加强制检查未完成时，才可按[离线测试](offline-testing.md)生成受限包。

检查器按依赖图核实本地模组路径。直接位于该模组 `Base.SC2Data` 下、名称含八位十六进制库 ID 的生成脚本及其 `_h` 头文件参与编译和哈希复核，无需匹配暴雪官方目录。覆盖 `TriggerLibs` 的同名文件仍需校验。单库报告只覆盖该入口可达的脚本。核对整图时还要检查地图 AI 和游戏数据自动加载的库。

原生地图按库、地图全局变量、Custom AI、地图触发器的顺序初始化。离线包会合并 GUI 库并去掉相应的重复自动注册。对照时分开记录原生入口和离线包的脚本清单、初始化顺序及运行断言。两者生成代码和探针不同，不能将容量相减后作为编译器补偿值。

### 不可达代码定位

`e_unreachableCode` 使用编译核心的语句序列和终止判定。主位置指向第一条不可达语句，`additional_locations` 收录同一函数中其他独立不可达段的起点。无法确认语句位置时保留核心原始位置。发生重定位时，`compiler_location` 记录核心发出诊断的位置，通常是函数结束括号。重新生成 GUI 构建后可按 `gui.node` 定位触发器，按 `gui.action` 和 `gui.action_path` 定位对应的顶层动作。

`editor_reported` 是固定版本核心对编辑器解析回调的预测。值为 `false` 时按 `info` 显示扩展控制流提示，值为 `true` 时保留警告。两者均不阻断编译。实际面板是否显示须另取原生证据。原生编辑器允许保存含不可达语句的地图，保存成功无法证明该路径在运行时会执行。

### B98370 原生临界对照

用独立图从 Triggers 引入可编辑的测试脚本，原生新建再撤销临时触发器，保存并核对入口和消息。所有填充均在未调用的函数中。对失败样本，保留编辑器错误，用对应成功样本的相同入口和失败样本的实际 include 内容复查。固定编译器版本见 [适配器](../../integrations/sc2-editor-mcp/src/sc2_mcp/sc2_compiler_adapter.py)。

| 检查 | 原生保存成功 | 原生拒绝 | 统一检查器 |
|---|---:|---:|---|
| 正向条件跳转 | +32767 | +32768 | `e_jumpOutOfBounds` |
| 反向循环跳转 | −32768 | −32769 | `e_jumpOutOfBounds` |
| 最后一条指令起始偏移，三组依赖 | 8,388,607 | 8,388,608 | `e_scriptTooLarge` |

容量列是编译器测得的末指令起始偏移。原生编辑器只报告保存成功或“脚本过大”。8 MiB 的比较对象是指令起点，不能用脚本文本长度或整个镜像字节数代替。见 `validation.compiler.bytecode`、`validation.rules` 和 `validation.blocking`。

#### 同名脚本覆盖与 6,285 字节差异

[虚拟脚本解析](../../integrations/sc2-editor-mcp/src/sc2_mcp/trigger_pipeline.py)按依赖图的 `loading_order.components` 逆序查找，优先取当前地图，再取后加载的同名依赖文件。图节点的发现顺序不能代表覆盖优先级。只选择每个虚拟路径的有效文件，并保留路径和哈希用于构建新鲜度检查。此规则仅用于 Galaxy 虚拟文件，不推断 Catalog 合并顺序。

在相同的 B98370 地图脚本、AI 伴随文件和空填充函数下，三组实测如下。每组再单独改变未调用函数的填充长度，验证上表相差一字节的正反例。

| 地图声明的依赖 | 空填充时末指令偏移 | 相对上一组的变化 |
|---|---:|---|
| Liberty.SC2Mod | 401,620 | 基准 |
| Swarm.SC2Mod | 404,859 | 32 个种族 AI 文件内容变化，增加 3,239 字节 |
| SwarmStory.SC2Campaign | 407,905 | Swarm.SC2Campaign 覆盖 `TriggerLibs/Tactical/TactCampAI.galaxy`，增加 3,046 字节 |

旧版先命中了 Core 和 Liberty 提供的脚本，导致 Swarm Story 的已加载路径集合相同，实际内容却有 33 项不同。修复后直接按有效脚本计算，无需库组指纹、补偿值或额外的容量拒绝区间。上述差值仅解释本组对照。旧报告的 `validation.capacity_calibration` 已停用，旧构建应重新生成。编辑器版本匹配、官方目录绑定、输入完整性和未完成时的受限测试规则仍然适用。参见[覆盖顺序和边界回归](../../integrations/sc2-editor-mcp/tests/test_sc2_compiler_validation.py)。

## 接口

所有参数的当前 schema 从 `python tools/sc2-local.py --ui-language zh-CN tools --operation <操作>` 查询。
通过 `call <操作> --arguments-file <JSON文件>` 调用；MCP 使用同一业务函数。

- `sc2_trigger_write(project_id, operations, expected_sha256?, locale="zhCN", mods_dir?)`：返回事务候选；通过 `sc2_changes_inspect/apply` 审阅及提交。
- `sc2_trigger_generate(project_id, mods_dir?, runtime_probe=false)`：生成隔离构建，返回 `build_id`、manifest 路径与覆盖状态；运行验收时启用 runtime_probe，加入本次构建专属消息标记。
- `sc2_trigger_coverage(project_id, mods_dir?, check_static=false)`：只读扫描活动依赖闭包，汇总各声明的第一个失败点；可在内存中静态编译完整闭包，不写生成脚本或构建产物。
- `sc2_galaxy_check(project_id, build_id?, entry?, mods_dir?)`：build_id 与项目相对 Galaxy entry 二选一；核对输入指纹和文件清单，运行解析、符号绑定和类型检查，构建诊断附 GUI 来源定位。
- `sc2_trigger_package(project_id, build_id, installation?)`：静态检查带运行标记的构建，自动装入全新 MPQ，回读验证全部成员；可生成官方启动器命令，不启动游戏。要求明确的 Components 地图外壳。

写入仅支持已存在且登记的 `Triggers`。`operations` 是 upsert 列表，每项使用
`type`、八位十六进制 `id`、可选 `library`、`name`、`owner`、`index` 和 `children`。
可选 `strings` 是玩家文本锚点到内容的映射，同步写入所选 locale 的 GameStrings。
`owner` 以 `type/id` 指定当前库中的声明容器；调用与参数通过所属节点的 children 引用。
`children` 每项使用 `tag`、`attributes`、`text`、递归 `children` 表达实际 XML 节点。
参数绑定必须使用真实 `ParameterDef` ID；不能以显示名称代替引用。

```json
{
  "project_id": "<已打开项目ID>",
  "expected_sha256": "<Triggers SHA-256>",
  "operations": [{
    "type": "Category", "id": "AC010001", "name": "Mission Logic",
    "children": []
  }]
}
```

分类、触发器、函数、全局变量默认登记到所在库的 Root；局部变量、函数参数需要指定 owner。
`index` 是 owner XML 子节点中的插入位置。重复 upsert 相同内容不产生差异。
节点重归属需显式维护原 owner，不隐式删除其他登记；依赖检查拒绝冲突结构。

## 新模组接入与多项目隔离

`sc2_project_open` 接受可选 `generation_context`，字段为绝对目录路径：`mods_dir`、`campaigns_dir`、`official_cache`、`installation`。省略该对象重新打开项目会保留已登记的上下文，传空对象可清除登记值。缺省路径从目标的标准 Mods／Maps／Campaigns 布局推导；只有目标属于旧配置的项目时才使用工作区配置，不借用其他项目的安装位置。无法确定 Mods 路径时明确返回 `generation_context_missing`。

```json
{
  "path": "D:/CampaignWork/New.SC2Mod",
  "generation_context": {
    "mods_dir": "D:/StarCraft II/Mods",
    "campaigns_dir": "D:/StarCraft II/Campaigns",
    "installation": "D:/StarCraft II"
  }
}
```

共享 CLI 的 `call sc2_project_open --arguments-file <文件>` 也接受 `--mods-dir`、`--campaigns-dir`、`--official-cache`、`--installation`。其他操作使用项目记录；原有调用的 `mods_dir` 仍可显式覆盖。独立副本和高层作者候选继承来源上下文，不修改 `agent-config.json`。标准安装的官方缓存按安装构建身份校验；指定缓存不是忽略版本检查的方式。

生成、覆盖诊断、静态检查、候选验证和打包使用同一解析器。构建清单及检查结果返回 `generation_context`、`context_fingerprint`、`capability_fingerprint`；后者覆盖生成器、兼容规则、依赖解析与实际静态前端产物。项目身份、上下文、依赖或工具能力改变后必须重新生成；缺少这些证据的旧构建不会自动升级成有效构建。更新工具后应重启常驻 MCP 服务再生成。

脚本声明解析按内容缓存，各调用持有独立的映射和使用记录。特殊规则集中在 `trigger_compatibility.py`，按依赖身份、源结构与活动声明匹配，并记录源及声明哈希；同名但不同内容的依赖不能沿用错误的映射。当前规则迁移仅涵盖已验证的 SwaC 头像整数枚举，不自动猜测新语义。

新项目处理流程：先打开明确目标并运行覆盖诊断；依赖缺失先恢复依赖读取证据；绑定证据不足核对当前活动声明；确认为生成器缺口后创建最小失败回归，修复通用实现或受约束规则，再重新扫描并检查当前项目和既有项目夹具。项目源码错误按其来源另行修复。生成器不自行改写自身代码，不用空函数、跳过声明或修改编译输出绕过错误。

报告 `diagnostics.category` 区分 `dependency_incomplete`、`binding_evidence_missing`、`generation_unsupported`、`project_source_error` 和 `compile_environment_error`。`gaps` 保留旧 `category`，新增 `diagnosis_category`、输入指纹、依赖路径及可证明的引用调用路径。每个声明只收集首次失败，修复后需要重新扫描。

批量 CLI 的路径参数均可省略并按目标推导；对不同安装的项目不传统一的 `--mods-dir`。加 `--check-static` 才执行内存静态检查，缺口不完整时不会编译残缺脚本。默认扫描的 `complete` 仍只表示声明生成覆盖，不代替游戏验收。

## 支持范围与失败边界

支持标量变量、GUI 自定义动作/函数、显式参数、常见字面值与已解析预设、原生调用、
Custom Script、初始化事件、条件、跨库函数、IfThenElse、While、RepeatForever、And/Or、
SetVariable、Return、Comparison 与基本算术。控制流按活动定义的结构与限定模板宏生成。
未知控制流、未支持的数组形状/结构体、未支持的字面值、RunOnMapInit 调度和未知可执行字段明确失败。
官方 `FlagNative` 的声明本身不能证明引擎提供对应函数；静态前端还需解析真实 Galaxy 声明。

文本支持已核对的 `Ntve/86E40471 CombineText`、多个文本参数和本地化 ExpressionType。两个文本句柄相加不经字符串转换；文本表达式保留 `Param/Expression/...` 本地化锚点，字符串表达式则拼接带转义的字面片段与动态参数。界面中的最终排版仍需游戏验收。[文本组合回归](../../integrations/sc2-editor-mcp/tests/test_trigger_codegen_combine_text.py)覆盖嵌套、参数绑定顺序与变更模板的拒绝。

依赖必须完整。按实际加载声明选择定义；参考摘录不证明游戏内加载。
未修改节点字节保留；修改 owner 排序时该 owner 的 XML 会重新序列化。
不自动删除未知节点。写入不会将未知逻辑转换成 Custom Script。

生成产物位于项目运行目录的 `galaxy-builds/<build_id>/`，含生成源码、输入指纹、
受控虚拟脚本集合、GUI 来源映射和检查结果。源变化或新增脚本要求重新构建。
生成成功只表示受支持闭包已转换；必须另行运行检查。

原生调用按精确 GUI 定义引用绑定当前受控脚本中的声明。仅当前入口的递归 include 范围可提供绑定，
缺失、歧义、参数顺序或类型不匹配会返回函数名、声明候选、实际参数和 GUI 调用位置。
声明索引按脚本内容缓存，输入变化后重建。`mapping_inventory` 记录声明数量、活动文件、
有一致声明依据的类型别名及未解析定义，`used_mappings` 单独记录本次调用使用的映射、来源哈希和兼容模板。
未使用的缺口保留在清单中，不阻断其他调用。

B98370 的 `SwaC/2EAA9E83` 通讯头像选项是一个兼容性例外：GUI 预设已声明为整数枚举，成员仍保留旧 `true`／`false` 文本。生成器核对三个成员的身份、顺序和原始形状，再绑定活动 `SwarmCampaignLib_h.galaxy` 中对应的 0／1／2 常量；不按布尔数值强制转换。来源或声明缺失、歧义、改变时明确失败。此修复具备完整闭包静态检查与[专项回归](../../integrations/sc2-editor-mcp/tests/test_trigger_codegen_legacy_integer_preset.py)证据，不扩展已有实机验收范围。

预设声明沿 `TypeElement` 解析 `BaseType`，可用于全局/局部变量、函数参数和返回值。
事件注册显式传入所属触发器句柄，`ParamFlagReference` 的 unit 参数按实际声明转换为 unitref。
动作语句可丢弃原生返回值，表达式要求返回类型一致。有兼容 GUI 函数体时，优先匹配活动脚本中的真实声明；旧签名不匹配时按已知兼容体展开，按精确参数引用替换。尚未解释的模板字段明确阻断。

[类型与兼容调用验收脚本](../../integrations/sc2-editor-mcp/tests/acceptance/binding_correctness.py)
从已验收地图创建新副本，加入布尔预设事件条件、参数/返回/局部变量及旧版 PowerLevel 对照。
运行断言标记为 `GUI_MATRIX_PRESET_PASS`、`GUI_MATRIX_POWER_COMPAT_PASS` 和 `GUI_BINDING_ALL_PASS`，
离线测试还需核对本次构建的专属标记。本机 B98370 场景已达到 `Editor accepted` 和
`packaged runtime passed`，官方保存脚本与离线输出的 bool 类型、函数签名、事件条件和
`PowerLevel(1, Point(0, 0), "PowerSource")` 参数顺序已核对。
用户分别运行编辑器版本与独立离线归档，后者同时显示总 PASS 和 `GUI_OFFLINE_EXEC_f80b51534ef5`。
[官方保存样例与验收证据](../../integrations/sc2-editor-mcp/tests/fixtures/trigger-pipeline/editor-98370-binding.json)
保留迁移前 XML、双方脚本、输入/归档/截图哈希及来源。
unitref 转换和 control 别名当前具备静态回归证据，尚未加入本次游戏场景。

当前构建已登记的官方 CASC GUI 库复用配套 Galaxy，并按组件加载顺序初始化，
不把整套官方 GUI 定义当作项目手写逻辑重编。对代码中列出的已知官方头文件缺口，
仅从活动 NativeLib 的 FlagNative 定义补充静态类型上下文，记录源哈希和节点，不将声明装入运行包；
DataTableInstance 的 int 表示以同构建官方生成包装函数为依据。
这类签名证据仍不代替编辑器和运行验收。

## B98370 覆盖诊断与扩展边界

批量扫描显式目标，不改变当前项目选择或源文件：

```powershell
python tools/sc2-trigger-coverage.py --ui-language zh-CN --mods-dir "<Mods目录>" --target "<模组.SC2Mod>" --target "<地图.SC2Map>"
```

`input_errors` 区分缺失依赖、引用和输入变化，`gaps` 提供组件、声明、失败调用及错误类别。每个声明报告首次失败，修复后重新扫描以定位后续问题。`definition_inventory` 记录加载的定义种类、模板宏和来源哈希。需要静态检查时加 `--check-static`，工具会在生成覆盖完整后检查内存中的闭包。退出码 0 表示所有目标通过本次扫描范围，1 表示出现输入错误、生成缺口或所选静态检查失败。

正式构建遇到活动依赖中的失败会立即停止，不再跳过依赖声明。生成和检查结束时重新核对 GUI、脚本清单与已读取资源；并发改源不能得到有效构建。报告的 `complete` 不等同于 `static validation passed`，更不等同于编辑器或游戏验收。

| 范围 | 已实现行为 | 仍会阻断或需要专项验收 |
| --- | --- | --- |
| 控制流 | 整数/字符串 Switch、多个 If/Else、While2、计数/分组循环、Continue、短路条件与多个参数；宏按词法解析，保留字符串/注释 | 未识别的宏、自动变量祖先作用域缺失、未知可执行字段 |
| 变量 | 编辑器 `lv_` 局部命名、局部常量、单维标量数组、全局数值数组逐元素非零初始化 | 多维数组和未经确认的数组初始化形状 |
| 结构体 | 受支持的 GUI `Structure` 定义、全局实例与一维实例数组、成员访问与字面值默认值 | 嵌套成员引用、多维结构体数组、整结构体初始化 |
| 表达式 | 数值占位符、字符串模板、本地化文本、CustomType 表达式、已知字符串身份转换 | 未知占位符、循环引用、数值表达式内语句 |
| 线程动作 | `FlagCreateThread` 参数缓冲、回调局部复制与异步 TriggerExecute | 非 void、非 action、数组或引用参数；复杂并发语义需场景测试 |
| 原生绑定 | 活动声明优先、兼容函数局部变量、FlagNoScriptPrefix、目录/资源选择器与类型别名 | 缺失或歧义声明；静态补充签名不证明引擎 ABI |
| Bank 预载 | 字面名称、玩家 1—16，写入独立归档 BankList，保留并去重已有项 | 动态名称/玩家、损坏 BankList |

隔离的 [B98370 原生保存样例](../../integrations/sc2-editor-mcp/tests/fixtures/trigger-pipeline/editor-98370-coverage.json) 包含来源定义子集、保存后的 Triggers、原生 Galaxy 和 BankList。2026-12-02 已完成保存、关闭后重开与读回，并将离线生成入口打包运行：非零数组、带 Continue 的整数循环、重复 Switch case、带参数线程动作、数值表达式、多分支条件、循环外 StopLooping 与 Bank 预载场景的预期掩码为 127，实际为 127。运行身份、入口和归档哈希见 [验收记录](../../integrations/sc2-editor-mcp/tests/fixtures/trigger-pipeline/editor-98370-coverage-evidence.json)。这些场景达到 `Editor accepted` 与 `packaged runtime passed`，不扩大为完整编辑器等价性。

静态检查器另修正数值字面量在比较左侧时的误报，仍拒绝 bool 到 int 的错误赋值。自定义代码中的过期符号、错误参数类型和语句后的局部声明仍按原文报错，不由生成器静默改写。

## 验收证据

测试数据包含固定上游提交的 NativeLib 参考摘录与来源哈希。
这些摘录验证 XML 绑定与代码形状，本身不代表编辑器或运行验收。
专项测试覆盖写入保留/幂等、依赖失败、初始化生成、跨库返回值、真实前端错误与过期构建。

2026-11-02，用户在独立 GuiPipeline.SC2Map 完成 GUI 检查、Components 保存和 Ctrl+F9 测试，
并回复“一切正常”，确认显示 `GUI_PIPELINE_PASS_20261102`。
保存后的 XML 与 Galaxy 已只读核对：赋值 7、显示消息和初始化事件注册均保留。
本场景达到 `Editor accepted` 和 `packaged runtime passed`；运行观察来自用户反馈，
不是智能体直接观察。客户端日志对应 Base98370。
来源哈希、保存后的 XML/Galaxy 与适用范围见
[本机编辑器冒烟样例](../../integrations/sc2-editor-mcp/tests/fixtures/trigger-pipeline/editor-98370-smoke.json)。

编辑器保存时会省略文本 Param 的 Value，使用节点 ID 对应的 Param/Value 锚点；
生成器已支持此读回形式。离线与官方输出的本场景动作、参数和事件注册相同，
但离线构建保守保留 Liberty 库初始化，编辑器会裁剪本例未用库，尚不宣称库裁剪完全一致。
此处基础冒烟证据来自编辑器生成地图；离线直接运行的独立验收见文末。
复杂场景的验收范围见下方进阶矩阵；不随基础冒烟场景自动升级。
REA 未安装；只有出现无法解释的具体差异时再考虑定向逆向。

## 进阶验收地图

使用 [矩阵生成脚本](../../integrations/sc2-editor-mcp/tests/acceptance/gui_matrix.py)
从已经保存的独立 Components 地图外壳建立新副本；目标目录必须不存在且位于工作区。
它只编写 GUI XML 和字符串，不修改复制的生成 Galaxy，也不启动编辑器或游戏。

```text
python integrations/sc2-editor-mcp/tests/acceptance/gui_matrix.py --source "<已保存的地图.SC2Map>" --destination "<新目录/GuiMatrix.SC2Map>"
```

测试有限 While 循环、真假分支、禁用动作、自定义函数参数/回传/局部变量，以及同图 Library 的 GUI action。
计数器循环到 3，禁用动作不得改值；分支结果为 12，函数结果为 24，跨库结果为 29。
每项输出 GUI_MATRIX_<项目>_PASS/FAIL；所有条件都通过才输出 `GUI_MATRIX_ALL_PASS`。
跨库范围仅限同图 Library，不证明独立 Mod 部署、导出和链接通过。

矩阵 v1 的官方编辑器编译在跨库调用行失败，尚未达到 `Editor accepted`。
检查发现两处与已保存样例不同的布局：Library 位于地图 Root 之后，且库内 Root/Item 省略 Library 属性。
v2 按[已保存样例布局](../../integrations/sc2-editor-mcp/tests/fixtures/trigger-pipeline/embedded-library-shape.json)修正，
写入器补充显式归属并保持声明顺序；生成及候选入口对旧形状明确拒绝，避免仅由离线生成器接受而误报兼容。
v2 随后完成用户保存、编译和游戏测试，截图显示 LOOP、DISABLED、BRANCH、FUNCTION、CROSSLIB、ALL 六项 PASS。
保存后的代码已核对：跨库声明、函数定义、初始化和调用均存在，禁用赋值未生成。
本矩阵场景达到 `Editor accepted` 和 `packaged runtime passed`，证据与源哈希见
[本机编辑器进阶样例](../../integrations/sc2-editor-mcp/tests/fixtures/trigger-pipeline/editor-98370-matrix.json)。
两项布局修正是组合验收，尚未隔离各自因果，不据此断言所有版本的解析器或链接器行为。
独立 Mod 链接及离线产物的直接运行见下节；库裁剪等价性仍未确认。

在编辑器打开新副本并保存 Components，再 Ctrl+F9 测试。
只有取得实际保存与游戏反馈后才升级该场景的验收状态；离线编译成功仍只报告 `static validation passed`。

## 独立 Mod 链接验收

[拆分脚本](../../integrations/sc2-editor-mcp/tests/acceptance/mod_link.py)从已保存的矩阵地图建立新的
CodexGuiLinkAcceptance.SC2Mod 和 GuiModLink.SC2Map。测试 Library 使用 AC040001，地图通过
`file:Mods/CodexGuiLinkAcceptance.SC2Mod` 引用该 Mod，调用 GUI action 后检查共享变量为 29。
成功总标记为 `GUI_MODLINK_ALL_PASS`，失败为 `GUI_MODLINK_ALL_FAIL`。

脚本必须通过 `--mod-template` 提供编辑器实际保存过的专用 Components Mod 外壳。
它核对 DocumentHeader、组件登记、DocumentInfo/Triggers/GameText 版本旁车及已登记文本目录，
缺少原生文件时在创建候选前拒绝继续。通过检查不等于 Editor 接受，二进制内容不由工具重建。
复制后逐字节保留原生外壳与依赖登记，只接入本次 GUI 逻辑和文本。
`--mod-name` 可以为新的测试版本指定独立文件名，地图依赖随之同步。

脚本只创建工作区暂存副本，实际部署使用 deploy-mod.py 的显式源与目标，先 dry-run 再部署。
本轮测试部署目录存在时停止，避免覆盖已有用户 Mod。后续编辑器保存以部署的独立测试 Mod 为验收源，
不要用旧暂存副本覆盖其生成输出；主项目配置不随独立测试切换。

先在编辑器打开部署的测试 Mod，保存 Components，重新生成库。
关闭 Mod 后再打开 GuiModLink.SC2Map，保存并 Ctrl+F9 测试。
测试 Mod 不复用地图的二进制 DocumentHeader，也不预写生成 Galaxy。
首版纯 XML 外壳曾出现 GameText、DocumentInfo、Triggers 加载警告；“先打开再由编辑器补齐外壳”的假设未获接受，
因此改为显式要求原生 Mod 模板。各警告的独立内部成因尚未隔离，不把缺少文件的观察扩大为完整根因证明。
使用用户在本机构建并保存的原生 CodexGuiLinkShell.SC2Mod 后，测试已部署为
CodexGuiLinkAcceptanceV2.SC2Mod。2026-11-02 的用户游戏截图显示
`GUI_MODLINK_CALL_PASS`、`GUI_MODLINK_ALL_PASS` 及此前四项 PASS，
本次地图到独立 Mod 的单个 GUI action 和共享变量场景达到 `Editor accepted`、`packaged runtime passed`。
地图保存代码已核对 include LibAC040001、InitLib、AddFiveAndStore 调用及结果 29，
且地图本身没有该导出函数的定义。
源码哈希、输入 XML、地图生成脚本和证据范围见
[独立 Mod 链接样例](../../integrations/sc2-editor-mcp/tests/fixtures/trigger-pipeline/editor-98370-modlink.json)。
Mod 生成库原文件直接读取返回 Win32 5（访问被拒绝），不是 Win32 32（共享冲突）；原因仍未确认，未修改其权限。
用户随后复制两个生成文件到工作区，现已收录函数体、头文件、大小和 SHA-256 快照。
头文件声明共享 int 与单 int 参数动作，函数体执行 `CrossLibraryResult = Input + 5`；
官方 InitLib 有重复调用保护，先初始化外部库再初始化本库变量。本例无显式变量初值或库触发器。
快照来源是用户复制，未能独立读取原文件哈希；不据此声称原路径读取故障已经消除。
此处编辑器生成地图的运行验收不扩大为全部导出形式或版本兼容性；离线产物证据单独记录如下。

## 离线产物直接运行

生成流程从 Triggers 重建自定义库，收集手写脚本和有来源的官方脚本，跳过项目中的
MapScript.galaxy、LibXXXXXXXX.galaxy 及其 `_h` 输出；因此无需读取受限的自定义库编译文件。
显式 `sc2_galaxy_check(entry=...)` 仍检查指定源码，不绕过读取失败。

在 `sc2_trigger_generate` 传 `runtime_probe=true`，再调用 `sc2_trigger_package`。
构建会加入 `GUI_OFFLINE_EXEC_<本次令牌>` 初始化消息；标记仅存在于生成代码，不存在于 GUI XML。
打包器把通过检查的入口原字节写到新运行目录 `galaxy-runtime/<id>/assembly/MapScript.galaxy`，
仅装入运行所需的私有文件，通过已有真实 MPQ 后端创建新归档并回读全部成员哈希。
这是自动编译产物，原项目生成文件始终不写入；打包前后核对 GUI、依赖和脚本清单。
自定义 Mod 库在该入口中展开，测试覆盖其 GUI 定义重新生成后的调用与共享变量行为，
不将它描述成对编辑器库文件装载机制的完整复刻。

提供 installation 时返回 `RunOfflineTest.cmd`，按安装产品和构建规划官方启动器命令。
关闭旧测试游戏后直接运行该命令；不要先用编辑器保存或 Ctrl+F9，否则会重新生成脚本，失去本次离线证明。
需同时看到场景的总 PASS 和本次 `GUI_OFFLINE_EXEC_...`；只有普通 PASS 不能证明离线代码执行。
归档生成、回读及编译成功仍为 `static validation passed`。实际游戏结果到达后才能将该离线场景记为
`packaged runtime passed`；不额外授予该产物 `Editor accepted`。

GUI 元数据补出的六项原生签名仅供静态类型上下文使用：manifest 的 `compile_only_files`
列出这些文件；前端通过临时检查入口组合它们与原始生成入口，仍检查真实语法、符号和类型并保留 GUI 行号映射。
这些声明不进入运行入口或 MPQ，结果明确返回 `engine_abi_verified=false`。
旧版将这些声明装入运行包，在 B98370 被引擎以 UnitSetInfoButtonTooltip 原型不匹配拒绝；
该旧构建禁止重新打包，必须重新生成。GUI 定义的类型不能代替引擎原生接口验证。

2026-11-02，用户通过独立启动器直接运行修正版归档，截图同时显示六项场景 PASS 和
`GUI_OFFLINE_EXEC_69d74dc20471`。归档 19 个成员全部回读校验，入口与离线生成输出哈希一致，
原地图成员指纹复核未变。该独立场景达到 `packaged runtime passed`，
[离线运行证据](../../integrations/sc2-editor-mcp/tests/fixtures/trigger-pipeline/offline-98370-modlink.json)
收录构建、归档/入口/截图哈希、前端版本、输入清单、失败对照和验收范围。
此结论覆盖本例循环、禁用动作、分支、局部变量、函数返回值和重新生成的 Mod 动作/共享变量；
不证明所有原生接口兼容，也不证明对编辑器库裁剪或加载机制的完整复刻。

- [Offline-first map smoke tests](offline-testing.md): `sc2_validate_run_test` builds new scripts and collects run-bound results without the Editor.
