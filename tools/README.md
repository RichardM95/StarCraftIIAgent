# 自定义战役工具指南

[English](README.en.md)

查素材来源、跨文件引用、修改影响和 Galaxy 调用链时，运行 `python tools/sc2-local.py --ui-language zh-CN graph --help`。按[SC2Graph 指南](../wiki/guides/sc2graph.md)选择操作，使用 `graph search --help` 等命令查看对应参数。

本目录包含《星际争霸 II》自定义战役开发所需的维护助手、静态检查器、catalog 查询工具和自动化测试入口。

地形模块工具：`python tools/sc2-terrain.py --ui-language zh-CN capabilities` 查看基础制图需求、可选扩展及当前覆盖；`scan`、`inspect`、`render`、`plan`、`apply`、`diff`、`undo`、`redo` 和单项编辑器实验见 [制图指南](../wiki/guides/sc2-terrain-editing.md)。已实现操作在独立 Components 副本上执行，编辑器与游戏验证状态单独报告。

项目路径从 `agent-config.json` 读取。相对路径以工作区根目录为基准解析，便于跨电脑使用；跨盘符初始化会退回到机器专属的绝对路径，并在校验时给出警告。单次命令显式传入的 `--mod-dir` 优先级最高；对于不采用配置布局的电脑，`SC2_MODS_PATH` 仅在未配置主项目时作为后备；存在明确配置时，目标缺失不会寻找同名旧副本；`workspace_copy` 必须设置 `project.source_mod`，不会回退安装目录。`validation.include_dependencies` 控制是否递归校验组件依赖内容，`validation.exclude_mods` 用于记录有意排除的依赖模组。

---

## ⚡ 智能体与开发者快速决策表

| 需求 | 命令 | 用途 |
|---|---|---|
| **通过一个 Mod 路径初始化/选择项目** | `python tools/init-project.py "<primary.SC2Mod>"` | 推导 SC2 布局、校验递归依赖并安全写入 `agent-config.json` |
| **提交前验证修改** | `python tools/test-suite.py` | 完整预检；工具或文档维护可加 `--scope tools` / `--scope docs`，模组专项可加 `--scope mod` |
| **检查问题生命周期账本** | `python tools/audit-issue-lifecycle.py` | 校验目标项目的问题状态与阶段证据；可传 --target 或 --ledger，二者互斥 |
| **校验 GameData XML 与 Galaxy** | `python tools/validate-mod.py` | 使用正式 XSD 校验 GameData XML，并检查 Galaxy 变量提升、非法语法和 include 路径 |
| **检查递归模组依赖** | `python tools/inspect-mod-dependencies.py` | 从 ComponentList 的 info 组件出发，递归解析本地 `.SC2Mod` 依赖 |
| **扫描离线 GUI 生成覆盖** | `python tools/sc2-trigger-coverage.py --ui-language zh-CN --target "<地图或模组>"` | 可重复传入目标，按声明定位首个生成失败；`--check-static` 对完整闭包增加内存静态检查。见[覆盖诊断](../wiki/guides/trigger-pipeline.md#b98370-覆盖诊断与扩展边界) |
| **诊断或同步官方 CASC 来源** | `python tools/sc2-official-cache.py probe --ui-language zh-CN` | [内置原生库探测、单文件提取与显式同步](../wiki/reference/official-casc-cache.md)；sync 默认预览，通过校验并加 --apply 才发布共用缓存 |
| **迁移自定义单位数据链** | `python tools/sc2-migrate.py plan --source "<来源.SC2Mod>" --target "<目标.SC2Mod>"` | [分析、选择、包导出与事务导入](../wiki/guides/unit-migration.md)；真实写入需显式 --apply |
| **查询单位、技能或数据链** | `python tools/sc2.py graph query <cmd>` | 节省上下文的 catalog 查询：查找对象、解析引用并输出依赖链；Windows 自动复用常驻只读查询服务（见 [SC2Graph 指南](SC2GRAPH.md)） |
| **查询精确样例对象** | `python tools/sc2-reference-query.py object Unit:Marine --component liberty` | 返回组件中的完整 XML 对象；可用 `--max-chars` 限制输出 |
| **核对或更新组件快照** | `python tools/refresh-sc2-reference.py --mods <目录> --campaigns <目录> --cm <目录>` | 默认只核对；确认差异后加 `--apply`，保留旧版备份 |
| **查找官方/合作组件案例或本地化** | `python tools/sc2-reference-query.py find <term> --family <Family> --component <name> --limit 20` | 按组件、数据类型和语言限定只读样例搜索 |
| **刷新 catalog 查询数据库** | `python tools/sc2.py graph index --sqlite-only` | 输入变化时只更新查询用 SQLite；完整图与报告去掉此参数 |
| **预览/部署模组到 SC2** | `python tools/deploy-mod.py --dry-run` | 只显示源与目标；核对后去掉 `--dry-run` 复制组件 |
| **检查 GameStrings/本地化锚点** | `python tools/audit-gamestrings-anchors.py` | 只读检查 GameData XML 文本引用与缺失键 |
| **Editor 保存后恢复字符串锚点** | `python tools/audit-gamestrings-anchors.py --fill` | 写入当前源，从 `ObjectStrings.txt` 恢复缺失键 |
| **审计命令卡** | `python tools/audit-actor-and-card-integrity.py` | 检测高置信度命令卡槽位冲突和攻击按钮被替换问题 |
| **定位项目资料和运行目录** | `python tools/project-paths.py` | 只读输出路径，不创建目录 |
| **提取游戏测试错误与日志** | `python tools/extract-playtest-bugreport.py` | 从 SC2 `GameLogs` 中提取警告和脚本错误，生成便于分诊的 `bugreport.txt` |
| **检查文档链接** | `python tools/check-doc-links.py` | 检查本地 Markdown 文件、章节锚点和工具引用；跳过生成及临时目录 |

---

## 1. 预飞行检查与测试

开发期间使用以下工具，在启动 SC2 或提交代码前捕获本地错误：

- **`init-project.py`**——对话式配置的统一项目选择入口。传入主 Components `.SC2Mod` 文件夹后，工具会推导标准 SC2 布局，递归校验本地依赖，并只在全部检查通过后原子更新 `agent-config.json`。使用 `--dry-run` 预览；仅非标准布局需要显式目录参数。
- **`test-suite.py`**——面向 AI 智能体与开发者的统一测试入口。它会发现配置的主模组、打印精确目标，并在没有找到模组时失败，而不是误报成功。默认遵循 `agent-config.json` 的依赖校验策略；可用 `--primary-only`、`--include-dependencies` 或可重复的 `--exclude-mod` 做单次覆盖。它运行工具单测，并调用 `validate-agent-config.py`、针对主模组和选定依赖的 `validate-mod.py`、`audit-actor-and-card-integrity.py`、`audit-gamestrings-anchors.py`、`audit-skill-frontmatter.py` 与 `check-doc-links.py`。
- **定向预检**——`--scope tools` 只运行工具单测；`--scope docs` 运行技能格式、文档链接与翻译检查；`--scope mod` 运行项目配置、主模组、依赖与模组专项审计。交接或提交前仍运行完整预检。
- **`validate-agent-config.py`**——校验配置 schema、必需目录和主模组，然后递归验证本地组件依赖图。跨盘符绝对路径以及尚未创建的可选战役地图目录只产生警告，避免误判失败。
- **`inspect-mod-dependencies.py`**——读取每个模组的 `ComponentList.SC2Components`，定位 `Type="info"` 组件，解析 `<Dependencies>`，并在共享节点与循环保护下递归跟踪本地组件模组。使用 `--json` 获取机器可读输出：边保留声明序号、原文和关系证据，`traversal_order` 是后序遍历，`loading_order` 单独记录已确认的组件优先级；已知 Core 基础规则与官方内置链不再被一律降为研究，XML 字段合并顺序仍独立。循环失败；目标加载未知与缓存文件完整性分开评估。检查工具、预检套件与索引共用依赖根规则：配置的编辑源使用配置 Mods；临时显式组件寻找自己的 Mods 祖先；无法推导时必须传 `--mods-dir`，不使用另一安装的同名依赖。
- **`audit-skill-frontmatter.py`**——校验所有 `SKILL.md` 的 frontmatter：检查 YAML 块、`name` 是否与目录匹配、`description` 是否存在且为非空单行，以及正文是否非空。
- **`validate-mod.py`**——综合静态校验器：
  - 使用 `lxml` 或 `xmllint` 后备，对 GameData XML 执行正式 W3C XSD 校验（`tools/schemas/sc2-xsd/Catalog.xsd`）；两种后端都不存在时校验会失败关闭。
  - 解析 UI layout XML，并执行兼容引擎的根元素、顶层子元素与 ASCII 检查。随附的 `SC2Layout.xsd` 仅用于 IDE/参考，不作为强制校验，因为其命名空间和字段限制无法覆盖所有编辑器输出。
  - 执行项目 XML 规则，包括注释/属性仅 ASCII，以及拒绝只有注释的 catalog。
  - 执行 Galaxy 静态模式检查，包括函数内变量提升、include 路径、禁用运算符和非 ASCII 字符。
- **`audit-actor-and-card-integrity.py`**——命令卡静态检查器。文件名为兼容旧工作流而保留，但不代表覆盖 Actor 绑定。高置信度错误会正常失败；由于活动依赖中的 Requirement 可能使共享槽位成为有意设计，歧义候选只做汇总。使用 `--show-warnings` 查看候选，或使用 `--strict` 让所有未解决候选导致失败。

  默认使用 `--mode quick` 检查本地 XML。用 `--mode effective --unit <ID>` 查询有效卡页、格位、能力挂载、Show/Use 和字段来源。可重复传入单位 ID 来核对各形态。加 `--baseline <组件路径>` 查命令消失、移位或取消挂载。隔离副本可用 `--mods-dir <目录>` 指定活动依赖的 Mods 根目录。任何模式都可加 `--json`。旧命令传入 `--unit`、`--baseline` 或 `--mods-dir` 时仍使用有效模式。以前只传 `--json` 做全量有效分析的脚本应加上 `--mode effective`。
- **`audit-gamestrings-anchors.py`**——检查目标显式 `Name`、`Tooltip`、`Description` 锚点、目标默认模板和显式父对象继承，按活动依赖查询同一语言的 `GameStrings.txt`。`##id##` 按实际对象展开，不建立字面占位键；不扩大到依赖中的所有隐式编辑器名称。依赖或语言资源证据不足时报告未确认并失败。可传 `--mods-dir`、`--campaigns-dir`、`--official-cache`；统一预检新增 `--locale`（默认仍为 `enUS`）并透传依赖选项。编辑器保存后可用 `--fill` 从目标 `ObjectStrings.txt` 恢复真正缺失的键，已由依赖提供的字符串无需复制。
- **`schemas/sc2-xsd/`**——随附的 SC2 GameData 与组件/IDE 参考 XSD。CLI 会强制校验 Catalog/GameData schema；出于上述兼容原因，`SC2Layout.xsd` 仅作参考。

---

## 2. Catalog 导航与查询

GUI 触发器使用独立的 `sc2-trigger-query.py`：`build` 从明确指定的 Mods/Campaigns 原库构建可重建索引；`libraries` 确认目标库范围；`find`/`show` 查询完整定义；`examples` 查询人工核查的七类案例；`check` 检查引用与参数。没有项目时使用显式 `--reference`；`check --templates` 检查首批 GUI 片段。完整命令与证据边界见 [触发器查询指南](../wiki/reference/trigger-knowledge.md)。

以下工具用于浏览 Blizzard 和自定义 catalog 数据，避免直接读取大型 XML 导出：

- **`sc2.py graph query`**（底层脚本 `sc2-catalog-query.py`）——主要的节省上下文查询工具，使用 `<项目资料>/runtime/catalog/catalog.sqlite`（或 `graph.json`）：
  - 查找对象：`python tools/sc2.py graph query find <term> --source-class local_mod`
  - 检查单位链：`python tools/sc2.py graph query unit-chain <Unit:Id>`
  - 检查生产链：`python tools/sc2.py graph query production-chain <Unit:Id>`
  - 检查 Actor 链：`python tools/sc2.py graph query actor-chain <Actor:Id>`
  - 跟踪依赖：`python tools/sc2.py graph query show <Family:Id> --limit 30 --depth 2`
  - 查找未解析引用：`python tools/sc2.py graph query unresolved --contains <term>`
  - 常驻服务与批量会话：Windows 下默认自动复用只读常驻进程（空闲 300s 退出）；用 `python tools/sc2.py graph service status|stop` 查看或停止、`--no-service` 单次直查、`python tools/sc2.py graph serve` 开启手动 JSON Lines 批量快照会话（详见 [SC2Graph 指南](SC2GRAPH.md)）。
- 默认索引用输入清单检查文件增删、大小与修改时间。已选择项目的默认 SQLite 缺失、过期或需要升级时，查询会先自动重建，再继续原命令；有效索引不重建。显式 `--db` / `--graph`、未选择项目的参考索引保持只读。严格只读查询加 `--no-auto-rebuild`；`--allow-stale` 关闭自动刷新并标记历史调查。项目配置失效、源缺失、身份冲突或清单损坏时停止并提示修复。怀疑同大小、同时间的内容替换时，加 `--verify-input-hashes`。手动刷新仍可运行 `python tools/sc2.py graph index --sqlite-only`；完整图与报告需去掉此参数。
- **`sc2.py graph index`**（底层脚本 `build-sc2-catalog-graph.py`）——从顶层 TXT 参考导出、非活动导出、配置的主 Mod 与递归解析的本地组件依赖构建索引。日常刷新用 `--sqlite-only`，跳过大型 JSON、GraphML 和对象摘要；需要完整图报告时不加参数。主模组定义标记为 `local_mod`，依赖定义标记为 `active_component_dependency`。构建在创建输出目录前检查活动依赖；缺失或损坏默认停止。`--official-research` 仅开放经过校验、加载关系未确认的官方缓存来源，归入 `reference_export`；默认项目自动刷新使用此模式。
- 索引输入清单版本为8，包含实际 `Type="info"` 文件、关系与遍历记录、加载规则证据及依赖完整性状态。旧版索引需重建；可验证的默认项目索引自动升级，身份不明或清单损坏时需显式处理。清单不替代当前组件证据。缺失依赖问题逐项保留，不伪造补齐结果。`project.resolve_dependencies_recursive=false`也属于受限主组件调查：构建与查询必须显式允许部分调查，并标明递归被配置关闭。
- 官方研究模式的默认定位、分项证据与严格验收边界见 [CASC 缓存](../wiki/reference/official-casc-cache.md#官方研究查询)。其他部分调查需要显式 `--allow-incomplete-dependencies`：构建保存 `partial` 和缺失/损坏清单；每次查询再次带该参数并显示部分调查警告。它只允许读取现有数据，不能据此确认完整有效值、写回或通过依赖验收；`--allow-stale` 仅允许历史快照，不能代替部分依赖权限。inspection工具的JSON也包含依赖状态。
- 临时组件调查示例：`python tools/inspect-mod-dependencies.py --mod-dir "<组件>" --mods-dir "<Mods>" --json`；预检对应 `python tools/test-suite.py --mod-dir "<组件>" --mods-dir "<Mods>" --include-dependencies`。非标准布局必须给出依赖根，不猜父目录。
- 顶层 `DataEditorXML/*.txt` 在图中标记为 `reference_export`；只有递归确认的组件依赖标记为 `active_component_dependency`。参考导出中的对象不能证明运行时已加载。
- **`sc2-reference-query.py`**——按需检索官方与合作组件原始样例及英文/中文本地化。先用 `components` 看组件列表，再用 `find` 指定 `--component`、`--area gamedata|enus|zhcn`、`--family` 和 `--limit`。输出相对路径与行号。顶层 TXT 有部分内容与样例 XML 完全重复，通常先查询 catalog 图，再针对具体实现查样例；样例不参与活动依赖判定，也不要求重建图数据库。
- **`refresh-sc2-reference.py`**——提供三个来源类别目录后，默认逐文件核对路径、大小与 SHA-256；加 `--apply` 才更新快照，先在暂存目录验证，并保留旧版备份。工作区目标路径由工具自身位置推导；来源目录作为单次参数传入。
- **`check-doc-links.py`**——校验本地 Markdown 文件、章节/HTML 锚点和工具引用，支持中文及重复标题；链接检查跳过代码围栏，围栏中的工具命令仍检查。单次遍历剪枝生成、备份、临时及发布目录，不检查网络链接。

> Catalog 数据库是导航快照，可能包含非活动来源。数据库中存在 provider 不等于运行时已经启用；重要结论仍需核对当前 XML、依赖声明与来源路径。

---

## 3. 部署与游戏测试错误提取

- **`deploy-mod.py`**（以及 `deploy-mod.ps1`）——在 `workspace_copy` 模式下把 `.SC2Mod` 组件文件夹复制到 `agent-config.json` 的 `paths.mods_dir`（可用 `--mods-dir` 覆盖），不改写源或目标的 `Lib*.galaxy`。自动部署保留 `project.primary_mod` 相对于 Mods 的子目录；显式 `--source` 则按源文件夹名部署。目标必须留在 Mods 目录内；除完全相等的 no-op 外，源与目标不得互相包含（dry-run同样检查）；已配置的目标目录缺失时不回退其他安装。始终先使用 `--dry-run`；嵌套或普通原位源与目标相同时安全退出。复制后需在 SC2 编辑器中保存组件以重新生成编译库；当前 `in_place` 模式无需部署。
- **`extract-playtest-bugreport.py`**（以及 `extract-playtest-bugreport.ps1`）——从 SC2 `GameLogs` 中提取警告与脚本错误，生成清晰的分诊报告 `bugreport.txt`。

静态工具通过只代表 `static validation passed`。没有 SC2 编辑器和实际场景证据时，不得表述为 `Editor accepted` 或 `packaged runtime passed`。

`test-suite.py` 的 `mod/all` 范围还运行 `sc2-trigger-query.py check`，检查主目标 GUI 定义和实际活动依赖，不需要参考索引。可传 `--campaigns-dir` / `--mods-dir`；catalog 排除选项不会裁剪触发器依赖。确认没有可检查 GUI 定义时输出 `not_applicable`，缺失登记或依赖证据仍失败。触发器名称检索同时匹配内部、中文与英文名称；索引 v2 需从原外部根重新构建。完整用法见 [触发器查询](../wiki/reference/trigger-knowledge.md)。



## 打包组件与格式转换

依赖调查、GUI 查询、Catalog 和只读静态检查支持 Components 目录及 MPQ 形式的 `.SC2Mod`、`.SC2Map`、`.SC2Campaign`，依赖链可混用两种形式。直接读取归档成员，无需用户解包，也不生成永久 Components 副本。来源保留原归档路径、SHA-256、内部路径、locale 和成员哈希；损坏本地归档不会被官方缓存遮盖。初始化仍接收 Components，编辑、部署及字符串 `--fill` 要先显式解包。

入口为 [sc2-archive.py](sc2-archive.py)。转换默认预览；加 `--apply` 才写入。另存输出必须不存在且与源分离，扩展名保持一致；原地转换必须显式使用 `--in-place`。

```powershell
python tools/sc2-archive.py probe "<packed.SC2Mod>"
python tools/sc2-archive.py unpack "<packed.SC2Mod>" --output "<new Components.SC2Mod>"
python tools/sc2-archive.py unpack "<packed.SC2Mod>" --output "<new Components.SC2Mod>" --apply
python tools/sc2-archive.py pack "<Components.SC2Mod>" --output "<new packed.SC2Mod>" --apply
python tools/sc2-archive.py unpack "<packed.SC2Mod>" --in-place --apply
python tools/sc2-archive.py restore "<backup path from result>"
python tools/sc2-archive.py restore "<backup path from result>" --apply
```

原地转换保留同级 `.sc2-backup-<id>` 原件与所有权记录；恢复校验备份并保留当前版本，不自动轮换删除。先暂存、逐成员核对集合和哈希、复核源，再发布；移走源后再次验证指纹。发布失败回滚，恢复失败时保留并报告相关路径。未知锁或备份不覆盖，`publish/` 禁止作为目标，符号链接和联接拒绝转换。

完整转换保留普通资源与二进制成员，排除根级 MPQ 索引、属性、签名以及 `.git`、`.hg`、`.svn`、`.sc2editortool`；预览列出排除项。新 MPQ 重建索引和属性，不保留原签名、归档字节或空目录。无法完整枚举、大小写/路径冲突、多 locale 变体会失败；单一非中性 MPQ locale 可查询，但 Components 无法表达该容器元数据，故拒绝转换。工具不尝试修复或解保护归档。

StormLib 固定二进制及许可位于 [vendor/stormlib](vendor/stormlib/)。ABI 核对和原生调用在子进程中进行，不搜索系统 PATH；普通请求默认 60 秒，转换默认 1800 秒，可用 `--timeout` 调整。资源上限为 20 万成员、单文件 2 GiB、累计读取 16 GiB；超限明确失败。CASC 官方缓存仍通过原有 CascLib 显式同步，普通查询不提取 CASC、不联网。转换内容校验不代表 `Editor accepted` 或 `packaged runtime passed`。

## 索引与部署发布

索引SQLite与JSON各自嵌入build_id，并与各自manifest绑定。所有路径的索引都按记录的工作区、主组件、依赖根和递归范围检查输入增删、信息文件及可选哈希；显式主组件构建不要求把它登记成活动项目。查询显示实际范围。build_id不一致、缺失或当前版本身份损坏不能由`--allow-stale`放行。旧版索引仅能显式历史检查，原部分状态仍独立要求`--allow-incomplete-dependencies`。

构建完整输出暂存在同级目录，核对输入未改变后切换。`--sqlite-only`保留旧JSON及报告，全文构建保留非本次工具输出；失败保持旧索引与manifest配对。

默认项目查询的自动刷新只更新 SQLite。`--locale enUS|zhCN` 指定语言；否则复用同项目索引的语言，首次默认为 enUS。刷新复用记录的 Campaigns 覆盖及匹配安装/构建的官方缓存，显式参数优先。部分依赖和部分缓存仍须逐次显式许可；自动刷新不提取 CASC 或联网。

刷新先关闭读取连接，取得同目录锁并复检；其他查询最多等待 30 秒。构建子进程最多运行 300 秒，只写临时目录，完成校验后由主进程发布。失败保留旧索引并输出诊断、手动重建命令及尚存暂存路径；不会自动返回旧结果。刷新过程写 stderr，stdout 保留查询结果格式。已有锁需要等待或调查，工具不会删除未知锁。

Catalog 构建遇到 XML 解析失败会中止发布并保留旧索引；`--allow-incomplete-dependencies` 不允许跳过损坏输入。`build-sc2-catalog-graph.py --campaigns-dir "<目录>"` 与依赖/GUI 检查使用同一目录覆盖；索引记录实际 Mods、Campaigns 根目录，查询默认复用记录的范围，另传 `sc2-catalog-query.py --campaigns-dir "<目录>"` 必须与之匹配，否则需要重建。

本地化节点保留各来源的完整文本、文件、来源分类及 CASC/MPQ 证据。主模组文本优先于活动依赖，活动依赖优先于参考来源；同级来源文本不同则标为 `ambiguous`，不输出单一当前值。`show loc:<键>` 和 `providers loc:<键>` 可查看候选与来源；纯参考结果标为 `reference_only`。输入清单版本 8 纳入原归档身份和成员证据；默认项目按需重建旧索引，显式索引保持只读，`--allow-stale` 仅用于明确的历史调查。归档 SHA-256 即使在大小、时间戳相同时也参与新鲜度检查。建索引期间源变化会中止发布并保留旧索引。

部署先暂存与逐文件核验，再切换。`--clean`生成纯源副本，普通部署先复制现有目标再覆盖源，保留目标额外文件；源在复制过程中变化则停止。成功后保留一份同级工具拥有上一版，轮换只清理带正确所有权标记的工具备份，拒绝人工碰撞与symlink/junction。切换失败回退；恢复失败保留暂存、目标、上一版等相关路径并逐项报告，禁止自动清理这些取证目录。锁清理问题不会掩盖主错误。

## 界面语言

所有公开 Python CLI 支持 `--ui-language auto|zh-CN|en`，选择规则见[使用语言](../wiki/guides/agent-language.md)。`python tools/agent-language.py` 只读显示偏好；只有 `--set` 保存。JSON/XML、规范诊断、状态与退出码不翻译；SC2 `--locale` 独立控制数据语言，界面偏好不进入索引清单。`python tools/audit-doc-translations.py` 检查配对、来源指纹、示例编号与消息占位符，已接入 docs scope；静态检查不证明译文语义完全等价。

## 共享本地工具与 MCP

[SC2 CLI/MCP](../wiki/guides/shared-tools.md)

## SC2 统一入口

`python tools/sc2.py --help`

### 接续问题与检查 ID

`start --query PassiveBack` 从当前账本末尾返回最多五条匹配记录。`record --query PassiveBack --status "static validation passed"` 检索标题和正文，返回行号、验收路线和范围。可为 `record` 指定 `--ledger PATH`。两者均不创建记录。

`issues --issue ISSUE-056` 按完整 ID 审计单条问题。省略 `--issue` 会审计整本账本，覆盖命名 ID 和中文冒号。单条通过仅代表该记录满足证据字段要求。

`find-id Zergling Roach --family Unit --json` 在同一次依赖扫描中查询多个区分大小写的 ID。默认使用配置的可编辑源，也可用 `--target PATH --mods-dir PATH` 指定独立 Components。层号和条目序号从零开始，声明包含移除标记。最终生效值需另查。`unmatched` 仅指所选类型与扫描范围内未命中。证据不全时返回 `partial` 和退出码 1，不能据此判定 ID 可用。

`python tools/sc2.py graph trace --help` 通过共享 CLI 查询 Galaxy 调用链。`python tools/sc2.py graph index --help` 构建对象声明索引。`start --query "Galaxy 调用链"` 在没有问题账本时也会给出工具建议，并报告缺失的证据。另可直接调用 `validate`、`links`、`map-deps` 和 `bugreport`。

使用 `python tools/sc2.py graph prepare --target PATH` 准备只读项目并返回后台作业 ID。用 `sc2_job_status` 核对完成状态，`complete` 单独表示依赖证据是否齐全。任务结束不会补全缺失的官方来源。用 `python tools/sc2.py graph query stats` 查看声明索引。指定 `--out` 时默认生成独立库，`--shared-base` 使用共享官方声明。分层库须配套保存，缺失时重新构建。

`python tools/sc2.py graph mechanism --target PATH --ability ID --range 12` 只读推算单项升级和验证条件。输出中的分支用例仍需在隔离测试地图上绑定观测。用 `python tools/release.py --apply --verify` 导出并验证当前提交。详见[迁移说明](SC2GRAPH.md)。


`where` / `start` 定位源码与项目资料。`doctor --scope workspace|project|deliverable` 检查本地证据。`rules` 列出规则与检查覆盖。`check --change tools|docs|mod --target PATH` 转交已有验证器。

`dep-conflicts --target PATH` 按加载顺序比较声明。`unit-closure --target PATH --unit ID` 追踪有类型的出向引用。`diff-dep --baseline A --current B` 比较文件哈希。`ref-check --baseline A --current B --mapping FILE` 接受 TSV（table、old_id、new_id、dependency）或迁移 JSON（id_mapping）。统计范围限本地定义和引用，生成脚本命中仅作提示。计数一致或依赖图不完整时均不能据此认定运行通过。

诊断支持 `--json --limit 20 --ui-language zh-CN`。设计参考 [SuperQuail/sc2-agent-dev-kit](https://github.com/SuperQuail/sc2-agent-dev-kit)。

### 依赖冲突和改名

先用 `dep-conflicts` 查看同名声明的加载顺序、冲突字段和来源，再用 `unit-closure` 追踪单位的依赖链。加载顺序未确认时不能推断最终值。以下示例中的路径、预览校验值和备份路径请替换为实际值。

```powershell
python tools/sc2.py where
python tools/sc2.py rename-map --mapping Project/rename.tsv --add Old=New --table CUnit --dependency Other.SC2Mod
python tools/sc2.py rename-id --target Source.SC2Mod --mapping Project/rename.tsv --json
python tools/sc2.py rename-id --target Source.SC2Mod --mapping Project/rename.tsv --apply --fingerprint "PREVIEW_HASH"
python tools/sc2.py ref-check --baseline "BACKUP" --current Source.SC2Mod --mapping Project/rename.tsv
python tools/sc2.py rename-map --mapping Project/rename.tsv --done Old --table CUnit
python tools/sc2.py diff-dep --semantic --baseline "BACKUP" --current Source.SC2Mod
```

映射表存放在项目资料目录。省略修改参数时，`rename-map` 只列出映射。兼容带注释的 TSV、具体 Catalog 类型与迁移 JSON。执行时选取 TSV 的 todo 项或 JSON 中发生变更的映射。核对通过后用 `--done` 标记 TSV。检查覆盖表内全部映射，要求旧定义和引用消失，新引用数至少达到原有新旧引用之和。

预览仅针对 `where` 选中的可编辑模组。核对所有文件、字段和引用后才能带校验值执行。关联地图检查限于配置的战役地图目录。跨组件引用、动态引用或手写脚本命中需先处理。生成的 Galaxy 仅提示，后续应重新生成。使用 `python tools/sc2-archive.py restore "BACKUP" --apply` 恢复原件。

`diff-dep --semantic` 支持 Components 目录和 MPQ，保留动作、数组和依赖顺序，忽略独立声明的重排。单个成员超过 16 MiB 时仅比较哈希和大小。无法解析时保留文件差异。设计参考 [SC2Diff](https://github.com/SuperQuail/SC2Diff)。

### 静态规则与 GUI 候选

```powershell
python tools/sc2.py rules --json
python tools/sc2.py start --query GUI --limit 2 --json
python tools/sc2.py check --rule trigger.coverage --target Example.SC2Mod
python tools/sc2.py storage audit --compare
python tools/sc2.py check --rule trigger.ids --target Map.SC2Map/Triggers
python tools/sc2.py trigger-ids Map.SC2Map/Triggers --id ABCDEF12 --apply --output candidate.xml
python tools/sc2.py check --rule wave.scaling --baseline before.xml --target after.xml
python tools/sc2.py wave-verify before.xml after.xml --details
python tools/sc2.py check --rule cards.effective --target Example.SC2Mod --id Zergling
```

`rules` 和 `check --rule` 共用一份规则与调用参数表。`invocation` 为空时需另取证据。`review` 类检查提供待判断的结果。综合回归沿用 `check --change`。

`trigger-ids` 默认预览。加 `--check` 后发现可修复冲突返回 1，歧义或读取失败返回 2。可重复指定 `--id`，用 `--library` 限定库。仅移动具有明确类型引用的 Param 和 FunctionCall。多个命名对象冲突或引用不明时需人工核对。`--apply` 必须指定 Components 外的新文件，原文件保持不变。在独立副本整合前重新检查整个候选。

`wave-verify` 对照两份 Triggers，检查 AeonOfIhanrii 配置的 75% 向上取整变换。基线须已包裹且未缩放，候选须有一个缩放标记。检查整数叶子、参数绑定与无关内容，无法识别的表达式和空覆盖均不通过。新包裹的数量另用包裹脚本的 `--check` 验证。静态检查不能证明实机行为。
