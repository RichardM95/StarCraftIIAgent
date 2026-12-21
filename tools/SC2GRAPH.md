# SC2Graph 迁移说明

## 入口

| 旧调用 | 当前调用 |
|---|---|
| `sc2.py graph` 构建声明 | `sc2.py graph index` |
| `sc2.py query` | `sc2.py graph query` |
| `sc2.py sc2graph ACTION` | `sc2.py graph ACTION` |
| `sc2_catalog_search` | `sc2_graph_objects` |
| `sc2_catalog_inspect` | `sc2_graph_inspect` |
| `sc2_catalog_references` | `sc2_graph_effective_references` |
| `sc2_catalog_explain` | `sc2_graph_explain` |
| `sc2_catalog_schema` | `sc2_graph_schema` |

使用 `sc2_graph_prepare` 准备已打开的项目。CLI 的 `graph prepare --target PATH` 会启动独立进程，作业结束后退出。检查返回的项目 ID、来源版本、依赖完整性和作业状态。用 `sc2_job_cancel` 请求停止，用 `sc2_job_status` 核对结果。刷新完成不说明游戏机制已运行。旧脚本必须更新，写入继续经原有受保护的 Catalog 和 GUI 操作。

## 存储与恢复

共享库位于工作区数据目录的 `reference/sc2graph/base.sqlite`，按官方来源与解析结果绑定不可变版本。项目库只选择当前版本。未启用的参考声明不能作为活动字段依据。单独输出时可保留可搬移的完整快照。匹配项目及构建清单后，项目库同时保存素材、GUI、模型、符号及有效引用。各分区独立校验来源并按事务发布，同项目完整重建时按分区核对来源选择、依赖、构建代次及输入哈希，保留完整的候选表及索引，使用时仍须通过所属工具的来源校验。输入变更或表组缺失时查看 pending_partitions，按需重新准备。未绑定物编库的独立地图可先用独立缓存。官方素材枚举和可选视觉向量仍按安装版本及特征模型分开缓存。首次重建前保留旧工具和旧索引。回退时同时恢复匹配的程序、项目清单和库，不能把新旧文件混用。

## 路由与校验

纯规划用 `python tools/sc2.py start --route-only --task bank --task boss --intent change --risk shared --json --ui-language zh-CN`。不打开项目、不生成索引。先选语义任务 ID，再补充文本意图。英文关键词按标识符边界匹配。只加载返回的 workflows 和相关 topics。轻量任务不准备图谱，涉及引用、机制与跨系统时按 prepare_graph 决定是否准备。无参数 start 保留原项目初始化行为。

执行检查时把 `--route-only` 改为 `--verify-plan`，按需提供 `--target`、`--baseline`、`--id` 和 `--ledger`。只执行内置且参数齐全的 CLI 检查。required_checks 逐项列出命令、MCP 操作或人工要求，evidence 记录实际执行结果。未绑定、未通过、需要人工或 MCP 核实的项目均保留阻塞状态。不得用帮助页面代替验证。重大风险按入口规则确认，路由本身不授予写权限。


智能体先根据目标从 `integrations/CAPABILITIES.json` 选择任务 ID，再用 `sc2_graph_route` 或 `python tools/sc2.py start --task icon --task references --intent change --risk shared --json` 核对。可重复传入任务和风险，查询中的其他意图也会保留。命中共享引用、依赖冲突或证据不足时扩展分析。路由结果没有写入权限。项目身份和可写范围由实际写入操作核对，来源版本不一致先重新生成候选。

`doctor --scope project` 显示声明库的构建版本、官方绑定数和分区。完整项目在素材和符号就绪后后台补全有效引用，项目有效引用数据页最多使用 511 MiB，另预留回滚空间。分区存在只代表曾经建立，使用前还要核对当前来源上下文。不要把部分依赖下的空查询解读成独占使用。有效引用默认采用 `auto`，只自动展开来源完整、已建索引、至多 256 个可达对象且压缩记录不超过 512 KiB 的闭包。返回的 `mode` 表示实际范围。若 `closure_included` 为假，不能断言没有间接影响。确需全量闭包时指定 `full`。三层影响查询达到 10000 条时检查 `traversal_limit_reached`，缩小方向和组件范围后复查。

## 范围验证

用 `graph mechanism --target PATH --ability ID --range VALUE` 查看本地字段、单项乘数、分支及可能关联的验证器。MCP 传入 proposed 时也查询验证器的有效直接引用。条件图保留默认分支和取反项，未解析的条件需要单独核对。数值相同不能证明两个对象应该一起修改。明确检查无索引数组、适用升级和共享使用者后，才可通过受保护的物编候选接口修改。

在已依赖目标模组的独立测试图上调用 `sc2_probe_prepare`，模板选 `range_boundary`。参数包含 caster、target、ability、cooldown、behavior、effect 及 cases。每组提供 upgrades 数组和按需求独立计算的 radius。使用无需按键、(40,40) 到 (66,40) 平坦可通行的空图，选择玩家冷却、同阵营目标和可计数行为的即时范围技能。探针在距离预期半径内侧 0.5 和外侧 2 的位置采样，分开检查自动施放冷却与主动触发搜索效果的命中。升级等级和两个范围字段都从游戏读取，字段容差 0.01。

`sc2_probe_run` 启动副本，`sc2_probe_result` 回收结果。确认本次运行绑定、场景有效、阶段齐全、源码未过期并逐项复核断言。保留归档和 Bank 哈希。运行中断、历史 Bank、未选客户端以及测试图未覆盖的玩法均不可外推。探针脚本和地图覆盖不得合入正式项目。

## 贡献来源与功能去向

移植自 [Tang-Tian-dev 的 PR #1](https://github.com/RichardM95/StarCraftIIAgent/pull/1)，原始提交 acc61bec474bd4a1007850da861c0f26b41ae1e0。Windows CI、固定提交源码发布、中文消息及回归场景沿用或改编其工作。保留现有工具的对象类型、预览及写入边界。

| 贡献中的命令 | 整合选择 |
|---|---|
| find、types | 复用对象搜索与声明统计 |
| diff-dep、dep-conflicts | 复用同名诊断，分别比较数据差异和依赖覆盖 |
| unit-closure、ref-check | 复用现有单位链与按类型引用守恒检查 |
| rename-map、rename-id | 保留现有映射、指纹、回退与前缀边界测试，舍弃无类型全目录替换 |
| layout、doctor | 复用组件检查和交付诊断 |
| spawns、find-unit | 复用静态符号及 GUI 引用，不能证明实际生成 |
| add-dep、set-deps | 复用 sc2_dependencies_set 同步两种依赖载体 |
| set-placed-unit、set-unit、inject | 预置单位用空间编辑。触发器只改 GUI 后生成，排除直接写生成物的实现 |
| pack、unpack | 复用现有归档转换和回读 |
| localize、normalize、prune-locale、prune-shadowing | 保留按语言的文本修改和锚点审计，排除自动复制多语言与同名即删除 |
| package | 启动器 ZIP 与工具源码发布用途不同。未验证外部启动器契约，未接入此命令 |

原 PR 的 WoL 经验用于审核依赖冲突、ID 边界和本地化遮蔽。改名前先按家族定位冲突并检查引用，保留同名前缀及不同类型对象。不要用依赖重排代替隔离对象。比较本地化时检查键、语言和实际内容，同名键可能是有意覆盖。

## 条件数值与范围验收

用 `python tools/sc2.py graph solve --spec example.json --ui-language zh-CN` 求解下列示例，或把同一对象作为 `sc2_graph_solve` 的 `spec`。结果只有 level=2 满足目标。十进制输入建议使用字符串。

```json
{
  "domains": {"level": [0, 1, 2, 3]},
  "fields": {"range": "10"},
  "updates": [
    {"field": "range", "op": "Add", "value": 1, "levels": "$level"},
    {"field": "range", "op": "Multiply", "value": "0.91", "when": ["Gt", "$level", 0]}
  ],
  "where": ["Eq", "$range", "10.92"],
  "outputs": {"radius": "$range"}
}
```

按顺序定义字段和执行更新，`$名称` 引用当前值。二元运算支持 Add、Subtract、Multiply、Divide、Set、Min、Max，比较支持 Eq、Ne、Lt、Le、Gt、Ge。逻辑运算支持 And、Or、Not，三元表达式支持 If 和 Clamp。最多 4096 个输入组合、每次 1024 级、表达式深度 32、总预算 250000。无解只表示所列域内无解。缺值、超限或除零会报错。计算使用 34 位十进制精度，游戏定点误差需通过运行核对。

`graph mechanism --target PATH --ability ID --range 12` 的 `derived` 可产出 `range_boundary` 模板和 `spec`，供隔离测试图的 `sc2_probe_prepare` 使用。仅解析显式的单范围倍率、玩家一二值升级、完整互斥的 Or/And 分支和可识别的升级设置函数。生成脚本只读，交叉核对 Triggers 中的 ID。选择首个本地候选目标，保留推导前提。缺失证据时检查 `blocked`。准备探针前需确保测试图已装载对应候选数据，按运行 ID 回读断言。

通过项目接口传入 `proposed` 时，沿有效引用向上追踪验证器。仅当条件、槽位和独占引用均明确才将联动项加入候选。共享时列出隔离和整体修改的影响，缺证、循环、相关警告或依赖不全时保留复核。计划始终不直接写入。

验证器决策限于本次来源版本下的静态 Catalog 引用。查看 `reference_paths` 核对各级使用者、字段和文件。仅在核实语言目录没有额外 GameData、无基础目录的组件不含 XML，或按哈希查验跳过条目与目标无关后，才把对应全局提示计入 `coverage.excluded`。原始警告保留，未能排除的证据列入 `blocking_evidence`。动态脚本和游戏内行为需单独验证。

项目模式下，`include` 表示候选，`confirm` 表示共享影响待确认，`hold` 表示证据不足。只有唯一的本地搜索效果或位置验证器、无父级且没有默认数组占位时，才允许 `set_area_radius` 处理第 0 项。计划包含原文件哈希、期望半径和是否需要显式索引。预览阶段在内存中给单项数组补上索引，对比完整有效字段，再改值并检查差异。来源不足时仍可能返回 `normalize_first`。普通 set 和其他数组沿用原有限制。候选不自动提交。

`script_evidence` 对选定来源版本中的 Galaxy 和 GUI 文件作静态检查，区分直接字面量、常量拼接、Catalog 访问、字段前缀与最多三层参数转发。按文件、行号和 via 追踪调用。验证器引用进入逐项判断，其他可能影响范围的调用列在 `script_review`。没有找到静态调用方的封装保留 `no_static_caller`。运行时拼接、间接分发和未执行分支可能超出覆盖，不能据此证明运行期间没有其他写入。缓存按来源、技能及解析代码版本隔离，仍需核验来源并重新计算决策。

## SQLite 通配符查询

`python tools/sc2.py graph query --ui-language zh-CN find "Mar_ne%" --family Unit` 先检查完整 ID 或标签的精确命中，再按 SQLite LIKE 匹配子串。`%` 匹配零到多个字符，`_` 匹配单个字符。类型与来源筛选在精确命中判定后生效。大量短模式优先指定 `--family`，仅缩小 `--limit` 仍需统计全部命中。

支持 FTS5 trigram 的环境在构建时建立无正文的子串索引。ASCII 模式中的连续文本达到三个字符即可用于预筛，最终由 LIKE 复核。指定类别的通配符可通过类别索引缩小范围。缺少索引、没有足够长的连续文本或非 ASCII 模式仍支持普通 LIKE 查询。无需为本次优化重建已有数据库。

Windows 常驻会话对普通 `stats` 保留最近一次统计结果。每次仍校验项目输入，按构建 ID、数据库文件身份、大小、修改时间和 SQLite 文件头判断能否复用。检测到变动、日志文件、WAL 模式或无法确认版本时重新扫描。严格模式始终重新统计，重新核对目录和文件，逐项计算哈希，不读取持久 XML 摘要。首次严格查询可能因解析官方 XML 而较慢。

默认 SQLite 查询在 `.runtime/catalog-query/sc2graph/` 单独缓存官方 XML 根节点和条目数。每次仍校验官方文件内容、依赖与输入清单。解析器版本、校验代码或内容不匹配时重新解析。显式 `--db`、`--graph` 和 `--verify-input-hashes` 不使用这份持久缓存。

## 项目输入清单与新鲜度

每次查询重新枚举输入。研究模式的官方 XML 已包含在完整官方文件清单中，生成清单时只遍历一次。活动依赖仍检查注册和引用闭包。大型清单对普通路径分批检查，归档成员保留在当前组件会话。结果按规范路径排序，多个输入同时变化时稳定报告第一项。验证结束时重新核对本次打开索引所绑定的清单，避免并发发布版本混用。

默认模式比较路径集合、文件大小和纳秒级修改时间。安装标记 `.build.info` 始终按内容核对，官方缓存仍逐文件验证。需要检查保留大小和时间戳的本地内容改动时，使用 `python tools/sc2.py graph query --verify-input-hashes --no-auto-rebuild --ui-language zh-CN find "%marine%"`。该命令不自动重建索引。

## 常驻查询服务

Windows 下，已配置项目的普通 `python tools/sc2.py graph query --ui-language zh-CN find Marine` 和 `tools/sc2-catalog-query.py` 自动启动只读进程。MCP 在验证同一项目默认 Catalog 时也可复用它。不同任务无需传递 PID。进程按用户、权限、工作区、配置、工具版本、Python 环境和空闲设置隔离。通信使用带认证的本地命名管道，连接信息存于 `%LOCALAPPDATA%/StarCraftIIAgent/queries`。用户目录拒绝写入时改用工作区的 `.runtime/queries`，凭据经 Windows 当前用户 DPAPI 保护。凭据保护不可用时回退直查。退出时清除连接信息。

- 默认空闲 300 秒退出。可用环境变量 `SC2_GRAPH_IDLE_SECONDS` 调整为 1–3600 秒。查询执行时间不计入空闲。相同环境下运行 `python tools/sc2.py graph service status --ui-language zh-CN` 查看 PID、请求数与监听目录数，将 `status` 换成 `stop` 可结束进程。两者都不会拉起服务或续期。
- 用 `graph query --no-service` 单次直查，或设置 `SC2_GRAPH_SERVICE=0` 停用。显式数据库、宽松校验、隔离运行目录、未配置项目和其他平台沿用直接路径。服务不可用或需要刷新时交回原调用方验证和处理，保留 `--no-auto-rebuild` 与 `--verify-input-hashes` 的语义。
- 每次重新检查输入与索引，跨请求只复用已核实的路径信息。MCP 仍按其原有清单范围验证。进程不缓存最终结果，也不代替机制推演或联动修改的专项检查。

首次请求在绑定监听后按目录逐一确认规范路径，仍会重新枚举输入并检查文件元数据。普通模式的 `full` 表示重新建立目录和组件信息，可包含本次确认的路径。严格模式不复用路径。官方缓存的根目录在一次校验开始和结束时分别核对，每个文件仍解析最终路径、验证边界并读取内容计算 SHA-256。

默认项目与共享基础库重建时，若新旧项目引用边的所有字段和重复次数完全相同，沿用原有边顺序，避免截断查询在同类证据之间切换。首次构建时用来源文件、证据和来源类型打破排序并列。项目索引刷新可能需要通过 `graph prepare` 补齐资产与符号等单独构建的分区。

### 性能复测

运行 `python tools/benchmark-sc2-graph.py --repeat 3 --ui-language zh-CN`，可选 `--strict` 或 `--query`。要求 Windows 默认项目索引已就绪。直查、冷启动和热查询各计一条命令，batch 计两条命令共享快照的总耗时。输出包含原始样本、中位数、输出摘要与验证信息。进程冷启动不会清空操作系统缓存。

### 任务内批量查询

多个只读检查可以共享一次依赖校验和一个 SQLite 快照。运行 `python tools/sc2.py graph service batch --ui-language zh-CN`，从标准输入传入一个 UTF-8 JSON 对象，例如 `{"batch":[["find","Marine"],["providers","Unit:Marine"]],"strict":true}`。输出按请求顺序排列，validation.build_id 标明证据版本。单批最多 64 项，不自动刷新，任一项失败整批丢弃。修改后重新查询，禁止跨版本沿用证据。服务不可用时前台执行同一批次。

### 手动批量会话

需要在同一快照中批量查询时运行 `python tools/sc2.py graph serve --ui-language zh-CN`，由调用方保持进程和输入管道打开。按 UTF-8 每行发送一个 JSON 对象，每行返回一个 JSON 响应。该命令不监听网络端口、不安装系统服务、不修改地图或模组。单次查询继续用 `graph query`。

```json
{"id":1,"argv":["find","%marine%","--family","Unit","--limit","10"]}
{"id":2,"batch":[["find","A_N","--family","Unit"],["show","Unit:Marine","--limit","3"]]}
{"id":3,"strict":true,"argv":["find","%tr","--kind","catalog_object"]}
{"op":"status"}
{"op":"stop"}
```

- `argv` 从查询子命令开始，各参数均为字符串。使用当前项目的 SQLite 库和默认依赖策略。批次允许 1 至 64 条命令，按输入顺序共享一次校验和只读快照。批内任一命令失败则整批返回 `ok=false`，不返回部分结果。
- 成功响应的 `results` 保留每条命令的 `stdout` 和 `stderr`，`elapsed_ms` 为进程内请求耗时。`validation` 记录校验模式、监听目录数、失效目录数、受影响组件数、可复用路径数和重试次数。可复用路径数不代表跳过的内容检查次数。请求结束即关闭数据库快照。停止命令或关闭输入均会释放监听句柄并退出。
- Windows 在请求间保持目录变更通知。收到信号后撤销对应目录及组件的路径复用。每次请求仍重新解析依赖、校验官方缓存、枚举输入和复核清单。普通模式仅对已确认目录、文件名、类型、大小和修改时间的常规文件复用规范路径。新增、删除、链接、归档成员和安装标记仍走原校验。无可用监听、超出 256 个目录或监听失败时退回完整路径检查。查询中收到变更会丢弃结果并重试一次，再次变化则返回错误。
- 普通模式不保证发现大小和时间戳都恢复的本地内容替换。请求设置 `strict:true` 或以 `graph serve --verify-input-hashes` 启动可强制重新计算输入哈希。进程级严格模式不能由单个请求降级。过期或不完整的索引不会自动重建，按单次查询流程核实并更新后再试。更新工具代码后重启进程。
