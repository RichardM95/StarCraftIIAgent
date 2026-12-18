# 触发器查询、依赖与案例

[English](trigger-knowledge.en.md)

本页是 GUI 触发器开发的查询入口。原始定义、官方案例与目标可用性分别保留来源；参考命中不等于目标已经加载。

按需参考：[游戏内对白与对话框的 20 个新案例](trigger-dialogue-examples.md)、[用户与智能体的对话示例](trigger-agent-dialogue-examples.md)。游戏案例现覆盖 11 类机制、27 个精选入口；原七类 GUI 模板的验证范围保持独立。

## 开发流程

1. 确认实际编辑的地图或模组；配置项目使用 `project.source_mode` 指定的源。
2. 运行 `libraries`，确认依赖链完整以及每个库的加载来源。
3. 使用 `find` / `show` 查询目标可用定义，核对参数、预设及子动作。
4. 使用 `examples` 选择兼容案例，迁移其本地变量与对象需求。
5. 编写 GUI，并运行 `check`；最后交由 Editor 和游戏验证。

缺失依赖证据时，使用显式 `--reference` 继续只读研究，补齐证据后再确认可用性。

## 查询工具

`tools/sc2-trigger-query.py` 的通用选项放在子命令之前。源路径是用户指定的外部资料目录，以下占位符不代表活动项目。

```text
python tools/sc2-trigger-query.py build --reference-root "<官方 Mods>" --reference-root "<官方 Campaigns>"
python tools/sc2-trigger-query.py --reference find TriggerAddEvent
python tools/sc2-trigger-query.py --reference show Ntve:FunctionDef:6D565EB4
python tools/sc2-trigger-query.py --reference examples waves --summary
python tools/sc2-trigger-query.py --reference examples dialogs --case dialog-add-button --summary
python tools/sc2-trigger-query.py --reference check --templates
python tools/sc2-trigger-query.py --target "<地图.SC2Map>" --mods-dir "<目标 Mods>" --campaigns-dir "<目标 Campaigns>" libraries
python tools/sc2-trigger-query.py --target "<地图.SC2Map>" --mods-dir "<目标 Mods>" --campaigns-dir "<目标 Campaigns>" check
```

项目已配置时可省略目标和 Mods 路径；Campaigns 使用显式路径或配置的安装目录下 `Campaigns`。非标准布局明确传路径。`show` 接受 `Library:Type:Id`；地图本地库写 `local`。参考定义有多个来源时传 `--source "<索引中的源文件>"`。它也支持精确查询 Param、ParamDef、PresetValue、SubFuncType 等元素。

对白机制使用 `transmissions`、`conversations`、`dialogs`、`cinematics`。`examples --case` 按 case_id 或精确元素 ID 选取案例；不指定时展示该机制全部精选入口。节点上限同时约束本地图的展示，完整兼容性仍使用未截断记录。

输出为 JSON，包括原始 XML、定义的参数顺序、参数默认值、源定位、指纹和兼容性。`name` 保留首选名称，`names` 分别保存 identifier、zhCN、enUS；`find` 匹配全部名称，同一定义只返回一次。`examples` 完整检查引用闭包，默认只保留最多 200 个展示节点及资源值并标记截断；`--max-nodes 0` 展示全部，`--summary` 只累计汇总。展示上限不截断依赖检查。案例分类以 [精选记录](trigger-cases.json) 的人工结构核查为准。

索引使用标准库 SQLite，默认跟随现有项目/参考运行目录，文件名为 `triggers.sqlite`；`--db` 可明确指定。索引检查输入增删、大小和修改时间；`--verify-input-hashes` 补充哈希检查。输入包含依赖声明、库登记、GUI 定义、TriggerStrings、GameStrings 和配套 MapScript。索引过期须重建，不允许旧结果证明当前可用性。

## 两类加载证据

- `ComponentList.SC2Components` 定位的 info 文件声明组件依赖。原始解包组件没有清单时，可以读取确实存在的 `DocumentInfo`，但不能绕过已有且损坏的清单。
- `LibraryList.xml` 登记组件内的库文件。只有组件加载关系得到确认，登记的库才进入目标集合；登记序号不是库的实际 ID。
- `.SC2Lib` / `.TriggerLib` 的 `Standard Id`、`Triggers` 内的 `Library Id` 是定义归属证据。跨库引用按 Library、Type、Id 解析，地图本地引用保留文档作用域。

2026-10-07 对用户提供的 SC2GameData 提取库进行了核对：`challenges`、`frontiers`、`voidprologue`、`alliedcommanders` 保留依赖声明；`core/liberty/swarm/void.sc2mod` 保留库登记和定义，但缺少组件清单及 DocumentInfo/DocumentHeader。已检查的 Liberty、Swarm、Void 的 StandardInfo 没有 Dependencies。这些缺口不证明原游戏没有依赖。

工具按真实声明、已核对官方内置链及 SC2 的 Core 基础规则解析加载范围。Core 为隐式基础层，Ntve 仍必须来自其真实登记的 NativeLib；同名本地伪造库、未映射网络引用、损坏登记和定义歧义继续失败。官方纯数据包可以用已验证的完整 CASC 枚举确认没有 GUI 库，不能仅凭普通目录没找到文件推断没有库。

官方来源共用 [CASC 缓存规则](official-casc-cache.md)。适用构建及原始文件全部通过时进入活动范围；其他已验证但加载未确认的来源仍可供 `find/show/libraries/examples` 研究，目标兼容性保持 `unconfirmed`，严格 `check` 不放行。完整缓存存在但损坏时停止，不回退部分缓存。

## GUI 结构与迁移

函数定义中的 Parameter 顺序用于展示签名。调用中的 Param 通过 `ParameterDef` 绑定，XML sibling 顺序可以不同。已核对官方 `sc2tutorial` 的 `Terran MakeBarracks CreateObjective`：参数引用排列与 Ntve ObjectiveCreate 的签名顺序不同，但归属对应。检查参数归属、覆盖与重复，不能仅比较顺序。

默认值是定义事实；构造调用仍显式提供每个参数。`SubFunctionType` 必须属于父调用的函数定义。检查会追踪函数体、变量初始值、参数默认值和间接 GUI 引用；默认值模板只检查引用，不把它当作调用者自动执行的代码。Label 分组信息不当作可执行依赖。可变参数以原始 `ParamFlagMultiple` 为准；难度字面值采用官方 `ValueId` 结构。

预设通常按所属组检查。跨组仅在双方均为 `PresetCustom`、`BaseType` 相同且 `PresetValue/Value` 为相同非空显式值时接受；不按名称匹配，也不推断 `PresetInteger` 的位置序号。当前官方 NativeLib 的 Paused、Hidden、Invulnerable 在两组中使用同一 Galaxy 常量，是此兼容判断的本地证据。`gamelink` 字面量可传给 Galaxy `string` 参数，但仍须提供 `ValueGameType`；不允许反向放宽 `string` 到指定数据链接。官方 PortraitCamera 的 `Dflt` 调用是本地案例，GUI/运行验收仍需实际证据。

`check` 的 `inactive_diagnostics` 保留仅由 `<Disabled/>` 路径触达的调用签名问题，不计入执行错误。禁用状态传播到参数和嵌套表达式；同一调用也被启用路径触达时，问题仍进入 `errors`。定义先作为检查入口，尚未触达的独立调用与孤立调用环另行检查，避免把禁用分支的子表达式当作启用入口。禁用草稿的引用解析、依赖完整性与节点结构检查仍然严格执行；默认值模板仍仅检查引用。此分类不证明编辑器接受或游戏通过。

函数定义的 `Parameter` 列表可以包含 `Type="Comment"` 注释；它不是调用形参，仍须解析注释引用。已有保存组件中，带三个 `ParamDef` 和一个注释的巡逻 AI 定义，其预存 Galaxy 函数头仅有三个参数。`byte` 字面量可扩宽为 `int`，不反向放宽，也不扩宽到 `bool`。这些规则依据已有 XML 与生成代码对照，不代表本轮已获编辑器验收；禁用且没有 `FunctionDef` 的空调用仍按结构错误报告。

移植本地片段前，为声明和引用重新分配 ID，并同步 TriggerStrings 与 GameStrings。`tools/sc2_triggers.py` 的纯函数 `remap_local_ids(raw, strings, occupied)` 返回新 XML 和新字符串映射，接受地图本地片段；`occupied` 应包含目标全部已有元素及字符串锚点 ID。导入模组 Library 时还需显式设置归属，不能直接使用地图本地引用。

声明了 Variable 元素还不够：全局变量须通过 Root 或其可达 Category 的 Item 登记；局部变量和结构体字段由各自 FunctionDef、Trigger 或 Structure 的 Variable 引用声明。变量读取引用不能代替声明。多个变量的初始值 Param、多个动作的 FunctionCall/Param 实例分别分配 ID；FunctionDef、ParamDef、Preset 和 Variable 的读取可以复用。参见[归档证据 S1](../../docs/agents/retrospective.md)。

更新已有声明时保留原目录归属。已在本机 B98370 复现：同一库的 Trigger 同时被库 Root 和 Category 的 Item 登记，编辑器会重复生成全局声明并报 `e_expectedUnusedGlobalName`。`sc2_trigger_write` 未指定 `owner` 时，已有分类对象不再追加到 Root；新建顶层对象仍默认登记到 Root，已有 Root 引用缺少 Library 时仍补齐。显式 `owner` 不代表自动从其他目录移走对象。布局门禁会拒绝重复归属，不静默删除用户登记；目前覆盖库内 Root/Category 的直接 Item，不能替代完整编辑器编译。[写入与布局规则](../../integrations/sc2-editor-mcp/src/sc2_mcp/trigger_writer.py) · [归属回归](../../integrations/sc2-editor-mcp/tests/test_trigger_membership_regression.py)

库内 Category 的 Item 也须显式填写 `Library`，不能依赖外层 Library 自动继承。本机 B98370 载入试验中，省略该属性的九个引用被按库零解析并移除，涉及父分类、全局变量和触发器。布局门禁因此拒绝这些未限定引用；地图本地分类仍允许省略 Library。此规则来自载入警告，不能代替修正后的原生保存或游戏验收。

工具源码在长驻 MCP 启动后更新时，不以磁盘版本证明已加载函数也已更新。重新加载服务后再使用该 MCP 的写入操作；过渡期间用新 CLI 进程加载已验证实现。当前事务、来源检查与编辑器保护仍沿用原记录，不为切换入口重复创建补丁。

现有 `check` 对目标自身文档附加以上结构检查，独立于缺失的外部库定义；不会因此豁免依赖错误。没有 Root 的参考片段不推断全局登记；ParamDef 默认模板不当作执行实例所有权；不会自动删除或复制源节点。旧流程清理仍需核对孤立调用与参数，保留受调用图引用的节点。

离线生成支持官方 `Ntve/FunctionDef/1A5B44D4`（`WithinBounds`）的精确表达式模板，按声明槽位读取 `value/min/max`，展开为 `((value >= min) && (value <= max))`。保留包含端点、短路和对 value 的两次原始求值，不缓存它或交换上下界。仅接受已核对的数字签名、bool返回、标记和模板；min/max的官方默认引用可以省略，但调用仍须显式提供参数。不同身份、签名或模板不按名称放行。[限定回归](../../integrations/sc2-editor-mcp/tests/test_trigger_codegen_within_bounds.py)覆盖整数、定点、端点、反向边界和定义漂移；此支持范围不是编辑器或游戏验收。

## 验证范围

定义查询先解析目标已加载的根定义，再检查活动定义的间接引用。参考定义与活动来源的文件指纹不同会报告来源差异，即使 Library/Type/Id 相同也不直接确认兼容。相同指纹的组件副本可匹配，但仍需目标实际加载。只有案例迁移允许精选 `local_graph` 中、已核查的来源地图本地节点；未核查的节点或外部库都必须由目标解析。兼容性输出前重新核对目标输入。

`test-suite.py --scope mod` 和完整验收现已包含 GUI 触发器依赖检查，不依赖参考索引。`--mods-dir`、`--campaigns-dir` 可明确指定依赖根；catalog 的 `--primary-only` / `--exclude-mod` 不裁剪触发器需要的活动依赖。明确没有可检查 GUI 定义时输出 `not_applicable`，元数据不足或登记文件缺失仍失败。地图通过查询工具的显式 `--target` 单独检查。工具与文档范围无需活动项目。

当前触发器索引版本为 2，旧版必须用原来的外部资料根重新执行 `build`。名称索引与单次查询缓存都受输入新鲜度约束，没有长期兼容性缓存。

耗时、Python 分配峰值、解析次数和结果对照见 [查询性能记录](trigger-query-performance.md)。名称能力增加带来的开销如实记录，单次采样不作为稳定性能结论。

参考案例显示 `reference_only`，兼容性检查只确认其库引用闭包。地图对象、Catalog 链接、初始化前提与本地 ID 仍需迁移。涉及 Custom Script 的原始代码不由此工具完成 Galaxy 编译或运行验证。

[七类模板](trigger-templates/README.md) 是 GUI 片段，不是可运行地图。`check --templates` 针对索引中记录的原生源校验结构；同时指定目标时还检查目标库兼容性。它不会声称地图资源或运行行为通过。

工具通过只报告 `static validation passed`。Editor 重载/保存与游戏场景证据分别对应 `Editor accepted` 和 `packaged runtime passed`。

## 编辑器行为的证据范围

本机 B98370 的多行 Custom Script 载入对照表明，`ScriptCode` 正文须保留原生样本的首换行、各行相对 XML 层级的缩进及结束缩进。一个紧贴起始标签的多行队列脚本虽能载入，原生生成时首行函数名被截断；另一段弹窗脚本在载入阶段崩溃，仅恢复原生空白格式后即可载入，Galaxy 语句未改。离线生成通过不能证明这种 XML 排版会被原生编辑器正确还原。随后两段扎根预览脚本也出现行首截断，源审计将同样修正应用于四个新增节点；不推断所有内联 ScriptCode 都无效。

工作区此前关于“GUI 调用才能保留模组库”“事件声明必须紧邻 Trigger”的说明没有配套编辑器版本、最小复现文件或保存前后对照，因此目前按保守交接实践执行，不据此断言所有版本的链接器或代码生成器行为。事件的 GUI 结构与精确引用以官方 Triggers/NativeLib 为来源。

后续在独立测试地图中分别比较 GUI action 与等价 Custom Script 调用、相邻与远置事件声明；记录编辑器版本、依赖、输入指纹、保存后 Triggers 和生成代码中的库调用/事件注册，以及游戏内结果。由 [模板验收记录](trigger-templates/acceptance.md) 保存证据；缺少这些证据时规则仍为待验证。
