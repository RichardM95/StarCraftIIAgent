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

共享库位于工作区数据目录的 `reference/sc2graph/base.sqlite`，按官方来源与解析结果绑定不可变版本。项目库只选择当前版本。未启用的参考声明不能作为活动字段依据。单独输出时可保留可搬移的完整快照。资产、符号和有效引用的派生缓存仍分别维护。首次重建前保留旧工具和旧索引。回退时同时恢复匹配的程序、项目清单和库，不能把新旧文件混用。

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
