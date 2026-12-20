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

共享库位于工作区数据目录的 `reference/sc2graph/base.sqlite`，按官方来源与解析结果绑定不可变版本。项目库只选择当前版本。未启用的参考声明不能作为活动字段依据。单独输出时可保留可搬移的完整快照。匹配项目及构建清单后，项目库同时保存素材、GUI、模型、符号及有效引用。各分区独立校验来源并按事务发布，完整重建后按需重新填充。未绑定物编库的独立地图可先用独立缓存。官方素材枚举和可选视觉向量仍按安装版本及特征模型分开缓存。首次重建前保留旧工具和旧索引。回退时同时恢复匹配的程序、项目清单和库，不能把新旧文件混用。

## 路由与校验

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
