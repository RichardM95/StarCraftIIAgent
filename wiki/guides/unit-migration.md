# 单位数据链迁移

[English](unit-migration.en.md)

入口为 `tools/sc2-migrate.py`。它按各来源的实际官方依赖筛选新增单位 ID，以可玩单位与建筑为迁移根，辅助形态按链带入。当前策略保持目标依赖不变；官方同 ID 修改只可作为所选单位的关联数据，不作为新增单位根。技能入口为 [sc2-unit-migration](../../skills/sc2-unit-migration/SKILL.md)。

## 分析与选择

```powershell
python tools/sc2-migrate.py plan --source "<来源.SC2Mod>" --source "<另一来源.SC2Mod>" --target "<目标.SC2Mod>" --prefix MyImported_ --output reports/migration --ui-language zh-CN
```

输出 `migration-plan.json`、`report.md` 和 `selection-template.json`。JSON 保存字段有效值、定义来源、Actor 反向关联、资源、文本、ID 映射提案与阻断原因。`analyze` 与 `plan` 使用同一分析器，均只读模组，不切换当前项目。报告目录不能位于来源或目标内。分析退出成功只表示报告生成，执行资格以各候选的 `issues` 与 `executable` 为准。共享字段证据只保存一次，通过 `object_evidence[来源路径][类型:ID]` 查看。

官方基线不完整时，已找到的官方 ID 可以排除，其余标为待确认。按[官方缓存流程](../reference/official-casc-cache.md)补证；使用 `--source-cache "Source.SC2Mod=<该来源缓存目录>"` 绑定不同来源快照，默认缓存继续用于其他来源与目标。不得以无关参考导出作为目标已启用的证据。

选择文件格式：

```json
{"units": {"CustomUnit": "Source.SC2Mod"}, "exclude": ["UnwantedUnit"]}
```

`units` 是按 ID 选择来源的覆盖表，来源可用组件名、报告中的稳定来源标识或绝对路径。没有冲突的可玩候选默认选择；辅助/不确定候选默认不选，可通过 `units` 显式选择；`exclude` 从根清单排除。排除根不会删除其他根实际需要的依赖。同名候选没有选择来源时不会进入可执行包；模板中的 `null` 必须填入来源或删除该项。

已知完整根名单时，可加 `"only": true`，只分析 `units` 中列出的根及其关联链。用 `--id-policy preserve-unless-conflict` 保留目标中空闲的原 ID，并复用已证实等价的同名对象。冲突对象使用 `Dread_` 前缀，有重名时再加数字后缀，依据写入 `id_conflicts`。

生产单位共享训练技能时，可用 `"train_slots": {"TrainAbility": ["Train1"]}` 显式限定要保留的 `CAbilTrain.InfoArray` 槽位。先对照源命令卡，核实同一槽位对应的产物、费用、时间与要求。若目标已有可承担这一角色的常规产物，可用 `"target_training_products": ["UnitId"]` 保留目标的产物定义及其科技树。报告用 `target_training_product` 记录绑定位置。

`reviewed_campaign_uses` 可记录已核实仅服务于源战役的召唤、成就等调用。每项提供 Catalog `object`（如 `Unit:CustomUnit`）、源组件内的相对 `file`、该文件完整 `sha256` 和 `reason`。源文件变化时需复核。使单位技能实际生效的回调继续作为迁移依赖处理。

`omit_campaign_attachments` 接收已确认属于共享天赋的 `abilities`、`behaviors` 和 `buttons` ID 列表。它裁剪单位上的直接挂接及相关命令卡项。保留技能在效果、演算体、文本或其他字段里直接引用的对象仍参加依赖分析。

`reviewed_official_english_voices` 可列出经过核对的官方 `enUS.SC2Assets/LocalizedData/Sounds/...` 完整路径。英文资源在本机不可读时，只有源与目标从同一个官方 CASC 路径读到哈希一致的简中对应文件，才保留该条英文依赖引用。包里记录这一决策，语音文件和双语文本仍各用各的语言路径。

```powershell
python tools/sc2-migrate.py plan --source "<来源.SC2Mod>" --target "<目标.SC2Mod>" --prefix MyImported_ --selection reports/migration/selection.json --output reports/migration --ui-language zh-CN
python tools/sc2-migrate.py export --input reports/migration/migration-plan.json --output "<新的迁移包目录>" --ui-language zh-CN
```

## 资源与边界

读取素材默认用内置 x64 CascLib，必要时用 `--casc-dll` 覆盖。普通分析读取 Components、MPQ 和已验证官方缓存，不自动打开 CASC。显式增加 `--read-casc-assets --sc2-install-dir "<SC2安装目录>"` 才读取必要官方模型、贴图和声音，保留路径与哈希。来源无法读取的资源不能由目标同路径存在来证明等价。多语言文本、热键和语言资源保持独立，不跨语言补值。

默认 ID 策略给复制对象加前缀和来源命名空间；目标可证明等价的对象保留原 ID。继承字段在导出中显式化，父对象和原定义仍保留为证据。数组索引、删除、令牌、Actor 事件和文本内数据引用按语义处理；动态引用、未确认的合并、脚本和自定义 UI 机制需专项处理。种族与全局配置是目标环境接点，不据此展开整个阵营；不兼容时单独报告。单位数量/类型等身份引用优先使用目标已有 ID，不能据此自动复制整名单位。升级修改目标必须属于迁移链，否则列为专项处理。默认每个单位最多分析 2000 个对象；达到预算明确阻断，可用 `--max-objects` 调整后重跑。不同来源的同路径资源内容不同时阻断。缺失项不会通过删除引用来修复。

常见阻断：`asset_unverified` 需要核对来源资源；`external_mechanism_reference` 需要确认脚本/UI 接线；`unclassified_actor_reference` 需要识别 Actor 消息语义；`ambiguous_default_order` 表示默认定义的顺序可能改变结果；`object_budget_exceeded` 表示该链尚未展开完；`unit_source_choice_required` 需要选择同名来源。

### 定向迁移的排查顺序

1. 用 `only` 选定根，列出每个单位应有的命令和行为。沿变形、弹药库、效果生成和重建关系核对辅助单位。命令卡上的训练产物优先核对目标等价对象。按实际参与所选行为的关系纳入升级、共享天赋和战役回调，保留排除依据。达到预算时先定位扩展链的入口，再决定是否提高预算。
2. 对阻塞引用记录 Catalog 类型、精确 ID、字段或数组索引、提供该值的层及依赖顺序。分别核对 Actor 的事件、消息参数和作用域。默认值或数组有异议时，比较来源、暂存组件和测试地图叠加后的有效值。地图引用旧正式模组时，省略 XML 槽位会保留继承值，删除须使用对应索引的 `removed="1"`。核对影响行为的 `DocumentInfo` 依赖差异。
3. 逐项记录模型、贴图、按钮图标、声音和各语言锚点。当前官方引用、目标现有依赖和用户认可的替代音频使用各自的证据及资源路径。某个语言的语音资源缺失时，该语言的文本仍单独核验。按用户偏好在对应语言环境测试补位。保留改名后的命令卡、Actor 事件和提示内 `<d ref>` 复核结果。

四单位迁移的耶梦加得案例中，测试地图叠加在旧模组之上，两个遗留的验证器仍参与发射校验。比较同条件下的新 ID 对照与原 ID 后，显式删除这两个槽位才恢复发射。随后用客户端模型挂点输出对照弹体首次**显示**的位置，发现逻辑出生点与模型初始化高度仍有差异。此类问题用[离线分阶段采样](offline-testing.md#玩法断言)核对每组。

## 导入与恢复

```powershell
python tools/sc2-migrate.py preview --package "<迁移包目录>" --ui-language zh-CN
python tools/sc2-migrate.py apply --package "<迁移包目录>" --ui-language zh-CN
python tools/sc2-migrate.py apply --package "<迁移包目录>" --apply --ui-language zh-CN
```

包绑定分析目标、来源指纹、文件清单、选择与映射。前两条只预览；最后一条才写入。不同目标须重新分析。目标变化、包被修改、同 ID 不同内容或资源冲突均阻断；现有对象不自动替换。暂存结果通过 Catalog XSD 后，复用组件发布保护切换目录。失败回滚，成功保留完整原目标及所有权记录；使用现有 `tools/sc2-archive.py restore` 预览和恢复备份。相同包重复导入核对回执与目标，不产生重复记录。

先对隔离候选做组件、命令卡和本地化检查，再按正常命令入口取得专项离线实测证据。将运行身份、归档哈希、所测行为和候选指纹一起记录。需要原生保存或专项 Editor 观察时再走 Editor 路线。测试标记留在隔离图，并核对实际发布候选仍具有通过验收的行为和资源。按授权重跑正式预览并应用，最后核对正式组件、回执哈希和完整备份路径。按[验收记录](offline-testing.md#验收记录)报告实际范围。

合并、关联与 M3 解析算法选择性改编自 SC2EditorTool，保留 [MIT 许可](../../tools/vendor/sc2editortool/LICENSE)与[归属说明](../../tools/vendor/sc2editortool/NOTICE)。

## 仅合并来源模组本地层

用户明确包含对官方 ID 的本地覆盖时，使用 `tools/sc2-merge-mod-layers.py plan`。本地文件不等于非官方新增内容；要求仅迁移非官方对象时，先按各来源官方基线筛选并提取单位关联链。来源依参数顺序从低到高优先；同 ID 采用最高优先级来源的完整条目，不拼接字段，不展开官方继承，也不添加依赖。保留父对象、令牌、数组删除与追加等原始定义。

```powershell
python tools/sc2-merge-mod-layers.py plan --source "<低优先级.SC2Mod>" --source "<高优先级.SC2Mod>" --target "<目标.SC2Mod>" --output reports/layer-merge --ui-language zh-CN
python tools/sc2-merge-mod-layers.py apply --input reports/layer-merge/layer-plan.json --ui-language zh-CN
python tools/sc2-merge-mod-layers.py apply --input reports/layer-merge/layer-plan.json --apply --ui-language zh-CN
```

工作目录必须新建且与源/目标分离。准备过程只写工作区副本；实际应用复核源、目标和副本指纹后发布，保留完整目标备份。素材按文件、本地化按同语言同文件的键处理优先级；`Assets/UI/` 图片仍是素材。触发器、Galaxy、UI 布局/样式和库登记单列，不从来源复制。原有目标的这些文件保持原样。

迁移前需明确是否接受目标现有依赖无法提供的官方引用。接受时保留并报告这些引用，不以复制官方层或删除字段来消除。此模式的交付状态为 `source fixed`，Catalog XML 检查单独记录；实际组件完整预检、Editor 和游戏验收仍分别执行。

## 清理已合并的官方覆盖

已应用的本地层方案可以用 `prune` 创建清理副本。传原方案与每个来源的完整官方缓存；新方案的目标仍是当前模组。所有非官方新增对象保留，官方已有 ID 仅在非官方单位的必要关联链上保留；原目标迁移前已有条目受保护。技能、武器、效果、行为、继承与必要 Actor 关联参与追踪；生产者反查、普通训练/建造产物、升级修改目标和单位身份条件单独记录，不据此展开原版单位；弹药库、变形及效果生成单位仍参与关联追踪。共享 Actor 的事件源只用于反查呈现关系，不把其他触发该 Actor 的技能反向视为依赖。删除数组槽位后的有效引用决定关联，不能重新遍历父对象而复活已删除的依赖。素材、本地化、脚本与依赖声明在该清理步骤中保持原文件。

```powershell
python tools/sc2-merge-mod-layers.py prune --input reports/layer-merge/layer-plan.json --source-cache "<来源完整路径>=<官方缓存>" --output reports/layer-pruned --ui-language zh-CN
python tools/sc2-merge-mod-layers.py apply --input reports/layer-pruned/layer-plan.json --ui-language zh-CN
python tools/sc2-merge-mod-layers.py apply --input reports/layer-pruned/layer-plan.json --apply --ui-language zh-CN
```

每个来源重复传 `--source-cache`。检查方案的 `removed`、`retained_official` 与字段原因；未完成官方基线阻止清理。应用复用指纹检查、事务发布和完整备份。动态引用和未知合并语义保留诊断，清理成功不能证明运行机制已完整移植。
