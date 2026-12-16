# 自定义战役工具指南

[English](README.en.md)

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
| **诊断或同步官方 CASC 来源** | `python tools/sc2-official-cache.py probe --casc-dll "<DLL>"` | [只读探测与显式同步](../wiki/reference/official-casc-cache.md)；sync 默认预览，通过校验并加 --apply 才发布共用缓存 |
| **迁移自定义单位数据链** | `python tools/sc2-migrate.py plan --source "<来源.SC2Mod>" --target "<目标.SC2Mod>"` | [分析、选择、包导出与事务导入](../wiki/guides/unit-migration.md)；真实写入需显式 --apply |
| **查询单位、技能或数据链** | `python tools/sc2-catalog-query.py <cmd>` | 节省上下文的 catalog 查询：查找对象、解析引用并输出依赖链，无需载入大型 XML |
| **查询精确样例对象** | `python tools/sc2-reference-query.py object Unit:Marine --component liberty` | 返回组件中的完整 XML 对象；可用 `--max-chars` 限制输出 |
| **核对或更新组件快照** | `python tools/refresh-sc2-reference.py --mods <目录> --campaigns <目录> --cm <目录>` | 默认只核对；确认差异后加 `--apply`，保留旧版备份 |
| **查找官方/合作组件案例或本地化** | `python tools/sc2-reference-query.py find <term> --family <Family> --component <name> --limit 20` | 按组件、数据类型和语言限定只读样例搜索 |
| **刷新 catalog 查询数据库** | `python tools/build-sc2-catalog-graph.py --sqlite-only` | 输入变化时只更新查询用 SQLite；完整图与报告去掉此参数 |
| **预览/部署模组到 SC2** | `python tools/deploy-mod.py --dry-run` | 只显示源与目标；核对后去掉 `--dry-run` 复制组件 |
| **检查 GameStrings/本地化锚点** | `python tools/audit-gamestrings-anchors.py` | 只读检查 GameData XML 文本引用与缺失键 |
| **Editor 保存后恢复字符串锚点** | `python tools/audit-gamestrings-anchors.py --fill` | 写入当前源，从 `ObjectStrings.txt` 恢复缺失键 |
| **审计命令卡** | `python tools/audit-actor-and-card-integrity.py` | 检测高置信度命令卡槽位冲突和攻击按钮被替换问题 |
| **定位项目资料和运行目录** | `python tools/project-paths.py` | 只读输出路径，不创建目录 |
| **提取游戏测试错误与日志** | `python tools/extract-playtest-bugreport.py` | 从 SC2 `GameLogs` 中提取警告和脚本错误，生成便于分诊的 `bugreport.txt` |
| **检查文档链接** | `python tools/check-doc-links.py` | 检查本地 Markdown 文件、章节锚点和工具引用；跳过生成及临时目录 |
| **地图打包、依赖冲突与改名解耦** | `python tools/sc2cat.py <子命令>` | 24 个子命令的地图/交付 CLI；先读[下文 sc2cat 一节](#sc2cat地图依赖与交付-cli) |
| **生成源码发布包** | `python tools/release.py --ui-language zh-CN --apply` | 把 git 可分发文件打包到被 `.gitignore` 忽略的 `publish/release/<tag>/`；默认只预览，`--verify` 解压后跑发布检查 |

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

- **`sc2-catalog-query.py`**——主要的节省上下文查询工具，使用 `<项目资料>/runtime/catalog/catalog.sqlite`（或 `graph.json`）：
  - 查找对象：`python tools/sc2-catalog-query.py find <term> --source-class local_mod`
  - 检查单位链：`python tools/sc2-catalog-query.py unit-chain <Unit:Id>`
  - 检查生产链：`python tools/sc2-catalog-query.py production-chain <Unit:Id>`
  - 检查 Actor 链：`python tools/sc2-catalog-query.py actor-chain <Actor:Id>`
  - 跟踪依赖：`python tools/sc2-catalog-query.py show <Family:Id> --limit 30 --depth 2`
  - 查找未解析引用：`python tools/sc2-catalog-query.py unresolved --contains <term>`
- 默认索引用输入清单检查文件增删、大小与修改时间。已选择项目的默认 SQLite 缺失、过期或需要升级时，查询会先自动重建，再继续原命令；有效索引不重建。显式 `--db` / `--graph`、未选择项目的参考索引保持只读。严格只读查询加 `--no-auto-rebuild`；`--allow-stale` 关闭自动刷新并标记历史调查。项目配置失效、源缺失、身份冲突或清单损坏时停止并提示修复。怀疑同大小、同时间的内容替换时，加 `--verify-input-hashes`。手动刷新仍可运行 `python tools/build-sc2-catalog-graph.py --sqlite-only`；完整图与报告需去掉此参数。
- **`build-sc2-catalog-graph.py`**——从顶层 TXT 参考导出、非活动导出、配置的主 Mod 与递归解析的本地组件依赖构建索引。日常刷新用 `--sqlite-only`，跳过大型 JSON、GraphML 和对象摘要；需要完整图报告时不加参数。主模组定义标记为 `local_mod`，依赖定义标记为 `active_component_dependency`。构建在创建输出目录前检查活动依赖；缺失或损坏默认停止。`--official-research` 仅开放经过校验、加载关系未确认的官方缓存来源，归入 `reference_export`；默认项目自动刷新使用此模式。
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

## sc2cat：地图、依赖与交付 CLI

`python tools/sc2cat.py <子命令>` 是围绕**地图/模组目录**的离线命令行族：按内容扫 catalog、拆依赖闭包的同名 id 冲突、按标识符边界改名并验证引用守恒、把目录打成单文件 MPQ 与可导入的 zip，并在交付前自检。实测记录与边界见 [开发坑记录](../wiki/reference/devkit-pitfalls.md)，流程见 [自由之翼 mod 制作指导](../wiki/guides/wol-mod.md)。

### 子命令（24 个）

| 分组 | 子命令 | 用途 |
|---|---|---|
| **Catalog 扫描** | `find <目录> <query> [--type CUnit] [--limit 40]` | 按 id 找 catalog 行，不假设文件名；`--type` 的 `C` 前缀可有可无 |
| | `types <目录> [--limit 40]` | 列出目录树里出现过的 catalog 类型及计数 |
| | `find-unit <地图> <单位id>` | 在 Triggers 里找某个单位的引用（只列，不改） |
| **地图内容** | `layout <目录>` | 看一个 `.SC2Map` / `.SC2Mod` 里有什么 |
| | `spawns <地图>` | 列出单位生成点（读生成的 `MapScript.galaxy`） |
| | `set-placed-unit <地图> --from <id> --to <id>` | 换掉地图**预置单位**的类型（Objects，不是触发器） |
| | `set-unit <地图> --from <id> --to <id> [--dry-run] [--in-trigger <Id>] [--galaxy-fn <函数名>]` | 精确替换单位引用；`--in-trigger` 管 Triggers，`--galaxy-fn` 管 `MapScript.galaxy` |
| | `inject <地图> --fn <函数名>` 或 `--after <行文本>` `--code <代码>`… | 往触发器函数的动作段插 Galaxy 代码（**只写 galaxy**） |
| **依赖与冲突** | `dep-conflicts <地图> --search <依赖根>… [--kind C]` | 展开整条依赖闭包，列出同名 id 冲突与赢家 |
| | `unit-closure <地图> --search <依赖根>… --unit <id>… [--within <相对路径>]` | 只看一个单位能走到的引用链，以及链上哪些 id 被别人也定义 |
| | `set-deps <地图> [--dep <依赖串>…]` | 不给 `--dep` 只打印现有顺序；给了就按给定顺序重写 |
| | `add-dep <目录> <依赖串>` | 往 `DocumentHeader` 追加一条依赖 |
| | `diff-dep <原始依赖> <我们的拷贝>` | 依赖漂移报告：丢了 / 加了 / 改了哪些文件 |
| **改名与守恒** | `rename-map [--map <表>] [--add 旧id=新id --table <表名> --why <依赖>]` | 列出或增补 `sc2cat-rename-map.tsv` |
| | `rename-id <目录>… --pair 旧id=新id…` | 按**标识符边界**改名，连同引用一起改 |
| | `ref-check --baseline <改动前>… --current <改动后>… [--map <表>]` | 引用守恒检查 |
| **打包与交付** | `pack <目录> [--out <文件>]` | 把展开目录打成单文件 MPQ |
| | `unpack <文件> --out <目录>` | 把单文件 MPQ 解回目录（交付形态也要能被验） |
| | `package <目录> [--out <zip>] --name <包名> [--campaign wol] [--mod <模组>]…` | 补 `metadata.json` 并装成启动器可导入的 zip |
| | `doctor <包目录或 zip>` | 交付物自检：触发同步、语系结构、依赖解析、metadata 形状 |
| | `normalize <目录>` | CASC 源形态转分发形态：语系目录驼峰化 + 补齐 12 语系 + 重写 `ComponentList` |
| **本地化** | `localize <目录> [--locale zhCN] --set 键=值…` | 就地设置本地化字符串，命中已有键就替换 |
| | `prune-locale <目录> --drop-prefix <前缀>…` | 按前缀裁掉本地化键（所有语系） |
| | `prune-shadowing <目录> --reference <参考文件>` | 只删参考文件里也有的键（影子裁） |

### 硬规则

- **依赖顺序：后面的盖前面的。** 地图依赖表是有序的，排最后的优先。加外部 mod 会把它整条依赖链拉进来，其中某个 mod 可能用**同名 id** 盖掉自己的数据 —— 文件一个字节没改，外观/技能/菜单却变了。先 `dep-conflicts` 看谁赢，再决定「调顺序」还是「改名」。
- **改名映射表是 `sc2cat-rename-map.tsv`，就在当前工作目录**（跟着项目提交），一行一个 id：`old_id / new_id / table / dependency / status`。用 `rename-map` 维护，不要手工编辑；`dependency` 列是审计线索，`status` 列的 `todo` 行可批量重跑。
- **引用守恒判据**：`after_old == 0` 且 `after_new >= before`。改名后旧 id 往往仍然被别人定义着，所以「悬空引用」检查报不出来；守恒判据不依赖闭包是否完整，是唯一实测管用的硬判据，`ref-check` 直接按它判。
- **拒绝全局替换**：改动的影响面必须等于需求的影响面。覆盖游戏自带的全局 id、全量字符串替换、整类覆盖都不允许；允许改具体创建点、造新 id、只动本包内的文件。
- **`set-unit` 的两个作用域参数必须一起给**（只给 `--galaxy-fn` 会全图替换 Triggers）；**`inject` 只写 `MapScript.galaxy`**，编辑器打开并保存这张图时会覆盖。
- **交付前必跑 `diff-dep` 与 `doctor`**：`diff-dep` 丢了 ≥1 个文件直接拒收；`doctor` 只查结构，不核对改动处数是否符合预期 —— 验收目标要在需求里写清、可数。

## 索引与部署发布

索引SQLite与JSON各自嵌入build_id，并与各自manifest绑定。所有路径的索引都按记录的工作区、主组件、依赖根和递归范围检查输入增删、信息文件及可选哈希；显式主组件构建不要求把它登记成活动项目。查询显示实际范围。build_id不一致、缺失或当前版本身份损坏不能由`--allow-stale`放行。旧版索引仅能显式历史检查，原部分状态仍独立要求`--allow-incomplete-dependencies`。

构建完整输出暂存在同级目录，核对输入未改变后切换。`--sqlite-only`保留旧JSON及报告，全文构建保留非本次工具输出；失败保持旧索引与manifest配对。

默认项目查询的自动刷新只更新 SQLite。`--locale enUS|zhCN` 指定语言；否则复用同项目索引的语言，首次默认为 enUS。刷新复用记录的 Campaigns 覆盖及匹配安装/构建的官方缓存，显式参数优先。部分依赖和部分缓存仍须逐次显式许可；自动刷新不提取 CASC 或联网。

刷新先关闭读取连接，取得同目录锁并复检；其他查询最多等待 30 秒。构建子进程最多运行 300 秒，只写临时目录，完成校验后由主进程发布。失败保留旧索引并输出诊断、手动重建命令及尚存暂存路径；不会自动返回旧结果。刷新过程写 stderr，stdout 保留查询结果格式。已有锁需要等待或调查，工具不会删除未知锁。

Catalog 构建遇到 XML 解析失败会中止发布并保留旧索引；`--allow-incomplete-dependencies` 不允许跳过损坏输入。`build-sc2-catalog-graph.py --campaigns-dir "<目录>"` 与依赖/GUI 检查使用同一目录覆盖；索引记录实际 Mods、Campaigns 根目录，查询默认复用记录的范围，另传 `sc2-catalog-query.py --campaigns-dir "<目录>"` 必须与之匹配，否则需要重建。

本地化节点保留各来源的完整文本、文件、来源分类及 CASC/MPQ 证据。主模组文本优先于活动依赖，活动依赖优先于参考来源；同级来源文本不同则标为 `ambiguous`，不输出单一当前值。`show loc:<键>` 和 `providers loc:<键>` 可查看候选与来源；纯参考结果标为 `reference_only`。输入清单版本 8 纳入原归档身份和成员证据；默认项目按需重建旧索引，显式索引保持只读，`--allow-stale` 仅用于明确的历史调查。归档 SHA-256 即使在大小、时间戳相同时也参与新鲜度检查。建索引期间源变化会中止发布并保留旧索引。

部署先暂存与逐文件核验，再切换。`--clean`生成纯源副本，普通部署先复制现有目标再覆盖源，保留目标额外文件；源在复制过程中变化则停止。成功后保留一份同级工具拥有上一版，轮换只清理带正确所有权标记的工具备份，拒绝人工碰撞与symlink/junction。切换失败回退；恢复失败保留暂存、目标、上一版等相关路径并逐项报告，禁止自动清理这些取证目录。锁清理问题不会掩盖主错误。

## 发布打包

`python tools/release.py` 按 git 可分发文件集生成源码发布包：默认只预览，加 `--apply` 才写入，加 `--verify` 在写入后解压产物并运行 `check-source-download.py --release`。

- 文件来源是 `git ls-files -c -o --exclude-standard`（已跟踪文件加未跟踪但未被忽略的文件），`.gitignore` 中的本机配置与运行产物不会进入发布包；`agent-config.json`、`.env` 等本机专属文件会被直接拒绝。
- 输出目录必须位于仓库内且被 git 忽略，默认 `publish/release/<tag>/`。`--tag` 指定标签（默认 `git describe --tags --always --dirty`，`-dirty` 后缀表示工作区有未提交改动），`--out` 可换目录。
- 产物：`StarCraftIIAgent-<tag>.zip`（内含 `sc2agent-release.json`，记录标签、提交、脏状态与技能清单）和 `StarCraftIIAgent-<tag>-manifest.json`（产物 SHA-256、逐文件哈希、提交与技能清单）。

## 界面语言

所有公开 Python CLI 支持 `--ui-language auto|zh-CN|en`，选择规则见[使用语言](../wiki/guides/agent-language.md)。`python tools/agent-language.py` 只读显示偏好；只有 `--set` 保存。JSON/XML、规范诊断、状态与退出码不翻译；SC2 `--locale` 独立控制数据语言，界面偏好不进入索引清单。`python tools/audit-doc-translations.py` 检查配对、来源指纹、示例编号与消息占位符，已接入 docs scope；静态检查不证明译文语义完全等价。

## 共享本地工具与 MCP

[安装、调用、DeepSeek 与恢复](../wiki/guides/shared-tools.md)。`sc2-local.py` 与 `deepseek-task.py` 使用独立环境；MCP 与本地命令共享业务实现和项目状态。安装、诊断及全局注册使用 `sc2-integration.py`。

## Harness2

`python tools/harness2.py --ui-language zh-CN demo --k 2` 通过 WSL 运行官方本地 demo。环境、模型配置与适用范围见 [Harness2 指南](../wiki/guides/harness2.md)。

`sc2-optimize --skill <ID>` 或 `sc2-optimize --batch <JSON清单>` 使用真实 Codex 验证专业技能；不传选择参数保留本地化流程。[24 项分组清单](harness2-skills.json)定义固定顺序与验收类型。候选采用受限的按需资料读取，收益计入资料选择与求解的全部输入 token；每组经过独立案例和主智能体差异审查后，用 `sc2-apply` 合并，按实验目录用 `sc2-restore` 受保护恢复。
