# SC2Graph 本地索引

## 按任务直接查询

按[共享工具](shared-tools.md)打开目标项目后，将返回的 project_id 赋给 `$projectId`。已知目标时直接选一条命令。每个操作的帮助由 MCP 同一份函数签名生成。

```powershell
python tools/sc2-local.py --ui-language zh-CN graph --help
python tools/sc2-local.py --ui-language zh-CN graph search --project-id $projectId --query Kerrigan --kind model --scope official --limit 5
python tools/sc2-local.py --ui-language zh-CN graph references --project-id $projectId --target object:Abil:K5KerriganBurrow
python tools/sc2-local.py --ui-language zh-CN graph impact --project-id $projectId --target object:Abil:K5KerriganBurrow --depth 2
python tools/sc2-local.py --ui-language zh-CN graph trace --project-id $projectId --query InitLibs --depth 2
```

查询结果沿用原有 JSON 格式。布尔参数用 `--verify` 或 `--no-verify` 等开关，复杂嵌套参数可继续使用 `call` 配合 `--arguments-file`。首次建库、来源变化或结果可疑时检查状态，连续查询无需逐次检查。Galaxy 符号和调用链可独立查询。

## 通用 JSON 调用

按[共享工具](shared-tools.md)打开只读项目。CLI 和 MCP 使用同一组操作，参数可用下列命令查看。

```powershell
python tools/sc2-local.py --ui-language zh-CN tools --operation sc2_graph_search
python tools/sc2-local.py --ui-language zh-CN call sc2_graph_build --arguments '{"project_id":"<project_id>"}'
python tools/sc2-local.py --ui-language zh-CN call sc2_graph_search --arguments '{"project_id":"<project_id>","query":"凯瑞甘","kind":"model","scope":"official"}'
python tools/sc2-local.py --ui-language zh-CN call sc2_graph_references --arguments '{"project_id":"<project_id>","target":"asset:Assets/Textures/btn-upgrade-zerg-swarmfrenzy.dds","scope":"project"}'
```

## 建库与刷新

SC2Graph 在项目运行状态的 sc2graph 目录跨进程复用两类解析结果，不要求新命令行参数。

- `official-xml.cache` 只保存校验过的 Catalog 和触发器 XML 根标签与条目数。按文件 SHA-256 和文档类型查找，解析器或摘要规则变化后重建。每次打开官方缓存仍逐文件校验路径、长度和哈希，并检查构建、依赖顺序和注册证据。
- `native-<project_id>.cache` 只为 Galaxy 静态分析提供补充声明。重新解析依赖图、枚举注册文件并核对输入摘要。项目已有声明、输入、注册顺序、类型解析规则等变化时重新提取。跨库类型需要完整提供者表时沿用完整查询。缓存不参与生成运行脚本或游戏验收。

两类文件均可重建。缺失或校验和不符会回退到完整解析，缓存不可写时查询仍可使用已验证的计算结果。原始文件哈希不符、依赖冲突等来源问题仍须处理，不能靠旧缓存绕过。

冷启动时，来源清单按目录分批计算 SHA-256，每批最多 8 个并发读取，保留目录复查、取消信号和确定的文件顺序。首次 Galaxy 符号分析会校验注册的触发器 XML，只为可能提供 Ntve 定义的文档建立原生声明查询表。需要解析其他库的类型时回退到完整触发器查询表。

来源遍历使用目录项信息检查名称、类型和链接，并在每批读取前后检查父目录。NTFS 隐式复查优先通过 `GetFileInformationByName` 读取文件标识、时间、大小和链接信息。只有普通文件、单一硬链接且变更记录完全匹配时，才免去打开文件句柄。

接口缺失或被沙箱拒绝时，改用句柄检查。遍历期间复用当前目录及其祖先的句柄，防止目录被替换，每批读取前后仍检查目录属性和重解析点。离开目录或复查中断时释放目录句柄。需要重算哈希时，使用读取变更信息的同一个同步文件句柄，哈希前后核对文件标识与时间。无法可靠取得目录或文件信息时回退到完整来源校验。

受限环境下，同一进程可以短暂保留已验证文件的 NTFS 读和句柄缓存机会锁（Read-Handle oplock）。复查仍枚举目录并逐文件比较变更记录，在读取属性前后都确认机会锁未中断。冲突写入、改名或替换时，后台线程收到通知后关闭句柄。时间戳、硬链接数或文件身份变化也会触发重新检查。机会锁不可用时沿用逐文件打开检查。

每进程最多保留 6,144 个请求，每秒清理空闲超过 10 秒的句柄。首次建立缓存需要额外时间，跨进程、句柄过期和超过上限的文件需要重新打开。显式完整校验不复用机会锁结果。

已有变更记录且包含多个组件时，优先用小组件探测按名查询。按句柄复查时，机会锁缓存建立阶段最多并行检查三个组件，减少注册排队；已有较多缓存时最多并行检查六个组件。并行扫描期间也会核对清单外的来源、依赖解析和游戏构建。每个组件独立维护目录句柄，所有校验成功后才更新变更记录。单组件复查仍逐文件执行，首次建库与强制完整校验沿用原有哈希流程。

本地组件首次清点时保留本次依赖解析需要的 DocumentInfo 和物编入口字节，解析后释放。嵌套引用按清单中的实际拼写读取并核对首次哈希。目录清单和这些字节只在当前轮次内复用，最终全量校验仍重新枚举并读取来源。归档和官方缓存继续走各自的来源校验。

完整哈希按读取线程复用缓冲区，每次只计算实际读到的字节。普通 Galaxy 符号分析使用紧凑行传输，SQLite 按列保存位置、调用关系和定义，文件来源按文件保存。查询时还原原有证据对象。旧前端、带 GUI 映射的构建仍可使用对象格式。前端文件变化会使普通符号库失效，读不到索引清单时尝试重建。新库在独立文件中完成事务和 SQLite 快速检查后原子替换，发布前出错会保留原库。

复测冷启动时，对同一个只读项目使用新的进程、独立的来源状态目录和空符号库。分别计时首次 status、首次 symbols 及后续 trace。固定查询、深度和分页，比较来源标识、返回内容和按 SQLite rowid 顺序还原的整库证据摘要。前端版本变化时单列 index_key。注明是否已有官方缓存和资源索引，避免混入首次提取或建库时间。

首次显式运行 `sc2_graph_build`，后台任务通过 `sc2_job_status` 查询，使用 `sc2_job_cancel` 取消。CLI 会等待完成。传入 force 可重建。后续 `sc2_graph_status` 检查项目清单和官方版本，`sc2_graph_refresh` 可带 verify 计算本地哈希。查询时自动检查资源变化。使用返回的 source_context_id 可复用经过重新校验的来源。来源或归档变化时重新准备依赖。Catalog 过期时先对相同目标刷新现有 Catalog，再重试。

官方数据库按安装和构建存放在套件外部 reference/sc2graph。项目数据库通过项目运行目录定位。构建失败保留已发布文件，禁止将历史版本用于当前结论。原生 DLL 仅枚举 Mods 和 Campaigns 下具名 SC2Assets 路径，未验证全部文件可读。项目目录包含 Components 文件，归档和嵌套容器的资源覆盖有限。

## 查询证据

- `sc2_graph_search` 接受路径、类型、组件、语言及部分中文别名。kind=object 搜索现有 Catalog 节点。中文名可通过唯一的官方知识快照补充匹配。快照结果只作候选。
- `sc2_graph_resolve` 使用逻辑路径。仅在完整来源、唯一候选或项目直接覆盖时报告有效提供者。语言和组件冲突需核对。资源存在不证明可读。
- `sc2_graph_references`、`sc2_graph_explore`、`sc2_graph_impact` 使用 asset:路径、object:类型:ID 或 gui:库:类型:ID。返回声明级关系和潜在影响，含当前项目 Triggers 的显式 gamelink 与部分结构引用。禁用只标注直接节点。深度上限 10，遍历最多收集一万条边。有效字段、动态参数与覆盖需另查。
- `sc2_graph_symbols` 用 role 筛选 definition、include、call、read、write、read_write。静态绑定由套件 Galaxy 前端提供，结果包含文件、行列、作用域与目标。提供 build_id 时先检查构建身份与输入，再关联 GUI 位置。生成脚本只读。原生声明补充仅用于静态分析。
- `sc2_graph_trace` 按符号名称追踪双向静态调用，深度 1–10。同名目标须按 target 与文件区分。动态函数名和游戏内执行需单独验证。
- `sc2_graph_preview` 通过 target 逻辑路径定位资源。支持纹理 PNG、MD34 模型、M3A 元数据、OGG/WAV 前 30 秒试听、OGV 首帧及界面结构。输入上限 128 MiB，纹理上限 16777216 像素。图片用 sc2_artifact_image 查看，音频读取返回的 WAV。仅通过结构检查的贴图引用进入关系图，纯字符串路径单独保留。
- 模型先只传 `project_id` 和 `target`，从 `animations` 选择动作名。再调用同一操作，例如 `{"project_id":"<已打开项目 ID>","target":"Assets/HybridKraken.m3","animation":"Walk","fps":24,"team_color":"3d83ff","background":true}`。CLI 使用 `sc2_graph_preview` 同名操作。后台任务完成后读取结果的 `video_path` 播放 MP4，`manifest_path` 可查贴图来源、骨骼和采样信息。支持 1–60 fps，单次最多 360 帧，顶点数乘帧数最多 2400 万。
- 使用外部动作时同时提供模型和动画文件，例如 `target=Assets/Portraits/KRHanson/KRHAmberPortrait.m3`、`animation_source=Assets/Portraits/KRHanson/KRHAmberTalk.m3a`、`animation=Talk 03`。先核对骨骼与通道。单独的 M3A 不提供网格。
- `clip_options` 列出实际动作源的动作名和从零开始的序号选择器。同名动作须使用 `animation="#9"` 这类选择器。使用 M3A 时按该 M3A 的序号选择。仅在 `motion_status=animated` 时播放 `video_path`。其余状态读取 `path` 静态图。对应的 `bind_pose`、`no_sampled_mesh_motion` 和 `no_visible_change` 分别表示绑定姿态、采样未见网格运动、顶点变化但当前视角画面不变。检查 `truncated`，避免以片段判断整个动作。
- 预览贴图按项目、活动依赖、活动官方组件的顺序查找，同一组件优先当前语言。保留同级歧义。裸文件名、重复 DDS 后缀和重复纹理目录可尝试规范路径。清单 `texture_sources` 中的键是声明路径，`resolved` 是预览使用的路径，回退结果不能证明引擎绑定或修复源模型。纯扭曲网格的 `shading=distortion_mask` 显示强度与法线诊断图。
- 材质预览依赖集成环境中的 ModernGL、glcontext 和本机 OpenGL，视频编码使用 imageio-ffmpeg。预览近似显示漫反射、法线、高光、自发光、环境遮蔽和队伍色。检查缺失贴图和诊断信息。`supported_metadata` 表示结构解析通过，无网格、无骨骼轨道的资源仍可能无法播放。位移、体积、粒子、Actor 动态换肤及游戏镜头不保证与引擎一致。

### 特效与 Actor 预览

通过 CLI 或 MCP 使用同一个 `sc2_graph_preview` 操作。提供已打开的 `project_id` 和下表参数，视频任务建议加 `background=true`。每次调用预览一个事件产生的状态，事件条件由调用方明确选择。

| 目的 | target | actor_terms | animation |
| --- | --- | --- | --- |
| 比较原贴图 | actor:RegenImpactNa | 省略 | Stand |
| 切换贴图 | actor:RegenImpactNa | ActorCreation | Stand |
| 出生结束后切换模型 | actor:KRGWarlockHybridHarbinger | AnimDone; AnimName Birth | Stand |

示例依赖包含这些对象的项目。Actor 入口读取当前项目的 ActorData.xml 和直接声明的 On 消息，模型、贴图对象优先在本地查找，再检查已验证的官方依赖缓存。仅接受完整匹配的 Terms 和唯一对象。支持单参数 ModelSwap 和 TextureSelectById，后者按 TextureDeclares 的前缀和 Adaptions 槽匹配。返回 `actor_preview` 和适用的 `texture_replacements`。此单事件入口不自动执行事件链。

使用 `actor_timeline` 回放本地状态机，不与 `actor_terms` 同用。示例参数如下，另需提供已打开的 project_id。

```json
{"target":"actor:KRGWarlockHybridHarbinger","actor_timeline":{"events":[{"ms":0,"event":"ActorCreation"}],"until_ms":3000},"animation":"Stand","background":true}
```

默认从 ActorCreation 开始。时间线支持本地父级 On、事件通配、条件、信号、引用、局部子实例、定时器、状态计数、动画与动画括号、显隐、透明度、色调、缩放、模型和纹理替换。动作时长从可读模型取得，也可按模型 ID 指定 `durations` 毫秒映射。未提供游戏状态的条件保持未判定，不因取反而通过。可在 `facts` 中按完整条件名提供布尔值，例如 `{"ValidateUnit IsFlying":true}`。时间线上限为 600000 毫秒、256 个输入事件、128 个实例、2048 个执行步骤。

`trace_only=true` 放在 actor_timeline 内，仅返回时间线。默认渲染截止时间的主实例状态，再预览所选动作，不连续合成整条时间线。时间线按活动组件加载顺序读取 Actor，合并同 ID 声明、父类和带 index 的 On 补丁。删除槽保留原序号。trace 的 messages 记录规则所属 ID、文件内 On 序号和来源组件。applied 表示该条消息已由本地状态机处理。请同时检查其他规则的 external、deferred_count 和 pending。engine_commands 记录引擎请求，无法据此确认声音、物理效果、单位查询或游戏内触发。

#### 提供回放场景

##### 从目录推导预览场景

在 `actor_timeline.world` 中显式设置 `infer_scene=true`。下面的例子在 0 毫秒创建主实例，在 9 秒输入销毁事件，继续处理到 15 秒。时间和事件可按项目替换。仍需提供已打开的 project_id。

```json
{"target":"actor:MZInfestedSiegeTankTentacleStunAttackImpactSite","actor_timeline":{"trace_only":true,"events":[{"event":"ActorCreation"},{"ms":9000,"event":"ActorDestruction"}],"until_ms":15000,"world":{"infer_scene":true,"starcoop_reference":true,"spatial":true,"seed":0}}}
```

回放按实际 On 规则寻找注册引用的实例、宿主、创建方、ImpactSite、LaunchSite 和出生时创建的附属对象。先查已有实例和明确绑定，再按单位、技能、武器、效果、行为、死亡模型和生产关系反查目录。存在多个候选时在 world.inference 中返回 participant required 及候选定义。目录中的单位归属只能说明可能的来源。对局中的目标、发送者和空间坐标仍取决于现场。默认禁止通用占位，仅在需要对照旧预览时使用 `allow_placeholders=true`。未提供场景输入时使用原点、默认预览选项、空升级表、空单位标记、无菌毯及无玩家奖励。未给出概率判定值时按 seed 生成可复现样本。可传入事件 roll 覆盖。

已知单位时，可在 world.participants 提供 Caster、Target、Sender、Producer 或 Owner，值为 Unit ID。回放再查该单位对应的 Actor。已知存活实例时，优先通过 scope.instances、scope.roles、scope.initial 和事件 sender 提供实例信息。下面以明确指定目标的离线回放为例。

```json
{"target":"actor:WarlockGravityLapseAnim","actor_timeline":{"trace_only":true,"world":{"infer_scene":true,"participants":{"Target":"Fenrir"}},"events":[{"event":"ActorCreation"},{"event":"ActorDestruction","ms":9000}],"until_ms":15000}}
```

四边形引导框按 LaunchActor、CenterActor、ImpactActor 声明创建附属实例。销毁引导框或快照时，分组别名只作用于挂在该实例下的成员。查看 trace.messages 的 cleanup 和 receivers。group 表示已对列出的实例派发销毁，already_destroyed 表示目标已经销毁，no_attached_instance 表示没有挂接对象，no_prior_instance 表示创建回放没有先前存活的清理目标。没有接收者时 applied 保持 false。

检查 `world.inference`、实例的 inferred、assumed_height、source、trace 中的 applied 和 skipped，以及 external 和 pending。推导结果不能证明现场实例真实存在。到期前已消失的销毁目标会标记为跳过。仅给 ActorCreation 不会凭空追加游戏战斗或死亡事件。动画结束需要可读的动作时长，声音结束可用 sound_durations。关闭 infer_scene 可对照严格回放。

区域查询将每条 OnResponse 的命中对象和实际接收者写入 `world.queries[].responses`。可用 `scope.initial` 中的 parent 指向同一场景的父实例标签。查询先检查命中对象，再检查它的直接子实例。别处同名的装饰物不会接收该消息。例如 NukedQuery 选择 _Nukeable，但 DoodadPreserve 还要求 _Burnable。缺少接收者时仍会继续派发 Signal Nuked。

##### 事件链回放

在 Actor 时间线里设置 `world.replay_chain=true` 会开启场景推导和空间查询，可用 `spatial=false` 关闭查询。下例用两个已在场的单位验证目标选择。实例表填写 Actor ID，`subject` 和 `sender` 使用实例标签。没有明确主体时，仅采用唯一匹配的活动实例。多个角色可通过 `scope.roles` 分别指定。

```json
{
  "world": {"replay_chain": true},
  "scope": {"instances": {"victim": "Fenrir", "other": "Hel"}},
  "events": [
    {"event": "ActorCreation", "subject": "victim"},
    {"event": "ActorDestruction", "ms": 9000}
  ],
  "until_ms": 15000
}
```

`trace[].event_id` 标识本次派发，`cause` 指向发起它的事件，外部输入通常为空。回放跟踪 Behavior 开关、变形前后单位、致死效果、宿主引用和子实例。显示选项与部分预览假设记录在 `world.inference`，可设置 `preview_defaults=false` 保留缺失条件。查看 `external`、`pending` 及每条消息的 `applied`。未绑定引用的销毁消息标记为 `cleanup=unbound_reference`，接收者为空且未执行。

声音由所属 Actor 的事件槽驱动。例如向 FenrirAttack 发送 `{"event":"SoundPayload","sound_slot":"DamageSound","sound_index":"Shield"}` 读取盾牌受击槽。没有固定声音的地表或物理槽可附加 `sound_link` 指定现场声音 ID，要求索引中有资源且与槽定义兼容。检查 `binding.owner.origin` 区分现场传入与目录解析，原始 ID 缺文件时仍可追查请求。事件输入、目录推导和游戏现场采集属于不同证据。

##### 从事件中段开始回放

在 `actor_timeline.world` 里启用 `auto_context=true` 可同时开启事件链回放。用于离线排查缺少前置事件的片段。优先提供真实的 `scope.instances`、`scope.roles`、`subject`、`sender` 和事件参数。武器事件可以从双方位置计算平面距离和仰角，变形事件可以沿单位的技能表查询目标形态，也可以沿用开始事件携带的技能键。

建议对同一条时间线做两次对照。第一次设置 `preview_defaults=false`，核查缺失条件和未执行的清理消息。第二次允许预览默认值，检查 `world.inference` 的 `event context` 记录。`preview_sample` 代表从候选中选出的示例，`preview_coincident` 代表预览中假设双方重合，`preview_predecessor` 和 `preview_birth_condition` 表示假设先前发生过创建事件或满足过出生条件。以上记录只用于测试分支。判定实际现场时仍需核对原始事件。显式传入的实例、单位、距离和技能键优先。

同一事件可命中多条 On。按规则来源、Actor 与槽序号去重后再统计未绑定的清理命令。`cleanup reference` 的 `writers` 列出已索引的创建时自注册规则。空列表不能排除外部脚本或后续消息注册。区分 `unbound_reference` 与 `already_destroyed`，两者均未再次销毁实例。

物理声音可通过现场碰撞信息查询 `TerrainMgr` 的 `PhysicsImpactClassify` 和 `PhysicsImpacts.SoundLink`。以下示例用于支持 `PhysicsImpactDefault` 的 Actor。冲量、接触材质和软硬关系由调用方提供。没有唯一命中时保留诊断。

```json
{
  "world": {"auto_context": true},
  "events": [
    {"event": "ActorCreation"},
    {"event": "PhysicsImpact", "ms": 100, "contact": {
      "surface": "OnLand", "side": "Self", "material": "Dirt",
      "relation": "SofterOrEqual", "impulse": 35
    }}
  ],
  "until_ms": 1500
}
```

如果攻击的地表槽只有声音 Actor，未提供实际声音链接，`missing_sound_payload` 会保留槽名、所属 Actor 与候选声音 Actor。普通发射、命中和伤害槽的声音不自动充当地表音。

##### 用现场记录回放

将 `actor_timeline.world.observed_only` 设为 `true`，按时间送入场景观测。该模式启用事件链，关闭默认站位、示例单位、先前创建的假设、随机预览掷点和近似试听。没有可用的站位或接收者时，相关条件保留诊断。显式传入的场景、事件、验证器结果和事实仍是调用方提供的输入。该模式不连接游戏进程，也不验证输入来自哪场对局。

以下为构造的几何测试。标签必须指向 `scope.instances` 已声明的实例或 `self`。距离使用 XY 平面，仰角由 Z 差和平面距离计算。

```json
{
  "target": "actor:Fenrir",
  "actor_timeline": {
    "trace_only": true,
    "world": {"observed_only": true},
    "scope": {"instances": {"victim": "Hel"}},
    "events": [
      {"event": "ActorCreation", "observation": {"flyer_helper": "None", "fields": {"self": {"Height": 0}}}},
      {"event": "WeaponStart.RagnarokCannons.AttackStart", "ms": 100,
       "observation": {"positions": {"self": [0,0,0], "victim": [3,4,5]}, "targets": {"self": "victim"}}},
      {"event": "ActorDestruction", "ms": 9000}
    ],
    "until_ms": 15000
  }
}
```

在事件的 `observation` 中按变化传入 `positions`、`targets`、`hosts`、`fields`、`globals` 和 `flyer_helper`。目标、宿主和全局引用可以用 `null` 解除。显示设置可取 `All`、`Selected` 或 `None`。`effect_sites` 只作用于当前效果事件，按接收者标签指定位置。行为附着对象使用事件的 `subject`，消息发送者使用 `sender`。地图 Objects 中的初始坐标可做对照，无法单独证明实际攻击目标。

变形技能键按技能、父技能、类默认值查找 `ActorKey`，其中 `##id##` 展开为原始技能 ID。使用 `world.dependencies` 核对同一事件中各条 On 的来源、缺失的创建目标、验证器和声音。区分 `missing`、`missing_definition`、`no_assets` 与 `starcoop_reference`。后者只表示回放显式启用了参考目录。检查 `external` 和 `trace[].messages[].applied` 时分别统计整条事件链和探针目标消息。

##### 声音上下文与试听

infer_scene 开启时，动作的 LaunchAssets、ImpactMap、DamageMap、装饰效果的 Map、模型事件 EventDataSound 和单位死亡的 SoundLink、VoiceLink 可给声音模板传参。事件 sound_index 可选择变体。下面的例子按 650 毫秒间隔回放一次发射和命中。

```json
{"target":"actor:FenrirAA","actor_timeline":{"trace_only":true,"events":[{"event":"ActorCreation"},{"ms":650,"event":"Effect.FenrirAADamage.Start","facts":{"FromEffectTreeDescendant":true}}],"until_ms":2300,"world":{"infer_scene":true,"mix_audio":true}}}
```

在 world.audio 中检查 binding、requested、sound、source 和 evidence。binding.template 保留声音声明，未显式声明 Sound 时按 Core 目录中的 `##id##` 规则解析。binding.requested 是展开后的原始请求，binding.owner 记录创建方负载。binding.status 区分 indexed、missing_definition、no_assets 与 empty。indexed 仅说明有资产声明。缺少定义时，默认保留 unresolved。显式传入 `world.sound_bindings` 可将声音 Actor ID 映射到有资产声明的 Sound ID。开启 `world.audition` 可试听有来源的调用样例或相近名称候选，source 为 audition，不能作为原始绑定证据。两种操作都不改变 binding。混音输出保留 input_peak 和 output_gain，重叠超限时按统一增益衰减。

##### 手动场景与参考目录

只传 `actor_timeline` 时，目标定义来自当前项目和活动依赖。可选的 `actor_timeline.world` 开启离线场景。调用方仍须提供真实的输入事件与运行状态。缺少状态时查看 `external`，尚未到期的事件查看 `pending`。同一份参数适用于 CLI 和 MCP。

以下示例在使用 KerriganRogue 的本机，显式引用合作模式目录来试听升级音效。另提供已打开的 project_id。

```json
{"target":"actor:KRHCamp","actor_timeline":{"trace_only":true,"events":[{"event":"ActorCreation"},{"event":"Upgrade.SIBarracksTrainInfestedCivilianLevel2.Add","ms":1}],"until_ms":2000,"world":{"starcoop_reference":true,"preview_defaults":true,"creep":false,"mix_audio":true}}}
```

- `starcoop_reference` 从当前安装的 CASC 只读加载 StarCoop 的 Actor、Unit、Sound、Validator、Requirement 和 RequirementNode 参考定义。相同 ID 优先使用活动组件。检查实例的 source、unit_source 及声音的 source。该选项不会给项目添加依赖，参考结果不能证明模组内可以创建同一实例。
- `preview_defaults` 在预览中关闭飞行辅助显示和低阴影选项，设为静止、非低质量模型。读取单位的 Height 和 Radius，缺少高度的单位按零处理，并标注 assumed_height。事件 unit_fields 可覆盖数值。可另传 `creep`、`unit_flags`、`unit`、`requirements` 和 `upgrades`。显式传入空升级表表示无已完成升级。支持简单的升级计数、常量、布尔组合与比较。复杂玩家条件需要明确提供判定结果。
- scope.roles 将 Caster 或 Target 指向 scope.instances 中的标签。Host、Supporter 和 RefSetFromRequest 按角色、Subject、别名和当前存活实例查找。显式绑定优先，歧义保留。角色关联不会自行生成对方单位。位置使用三维数组。scope.initial 可提供 position、game_radius、variation 和 target_visible。事件的 position 可更新接收实例坐标。
- `spatial=true` 对有坐标的场景计算 QueryRadius、圆形 QueryRegion 和可见单位的持续圆形范围进出。按输入事件和回放截止时刻刷新持续查询。响应规则来自 CActorQueryResponse。只支持已实现的对象过滤、别名、信号与状态消息，未覆盖的条件仍需 query_results 或其他外部输入。查询记录位于 world.queries。
- `bodies` 以实例标签为键，配置 mass、velocity、gravity 和 bounce。需要初始坐标。场景使用至多 16 毫秒的子步近似计算径向力、重力与地面反弹。触发 ActionImpactPhysics 或 ActionDamagePhysics 的事件可携带 `"impulse":{"body":"near","vector":[4,0,0]}`。返回的 bodies 用实例 ID 索引，可从 labels 查找。该计算不含原生布娃娃、完整碰撞网格或地形。
- `mix_audio=true` 在 1–30000 毫秒内混合最多 32 个音效请求。world.audio 列出资产候选，world.mix.path 指向单声道 WAV。使用首个可读变体，音高和增益包络线性近似。缺少音频时检查 source 或 mix_status。可按声音 ID 提供 sound_durations 毫秒映射触发 SoundDone。混音不自动播放，也不修改系统音量。

事件可传入 `"unit_fields":{"Height":1}`。对于当前依赖中仅有 Field、Compare 和 Value 的完整 CValidatorUnitCompareField，回放会按声明比较数值。显式的 ValidateUnit 结果优先。缺少字段或遇到复杂验证器时仍需提供外部结果。按槽和匹配规则选择纹理的命令记录在 properties.texture_selections 中，具体纹理仍取决于引擎匹配。

以下示例用一个显式实例提供参考点。示例中的实例和坐标属于测试输入。对实际项目应按现场替换。

```json
{"target":"actor:XanthosDeathLaserGroundFireC","actor_timeline":{"scope":{"instances":{"caster":"EngineerCompactTurret"},"requests":{"::Main Caster Find":"caster"},"initial":{"caster":{"position":[1,2,3],"rotation":[0,0,1]}}},"events":[{"event":"ActorCreation"}],"until_ms":0,"trace_only":true}}
```

- scope.instances 把标签映射到活动目录中的 Actor ID，最多 64 项。self 指主实例。scope.bindings 可将 ::Supporter、::Host、全局引用或别名绑定到标签。scope.requests 为 RefSetFromRequest 提供请求结果。initial 可给出 alive、status、animations、position 和 rotation。目录中存在的 Actor 不会自动变为存活目标。多实例共用别名时 ScopeContains 成立，单目标消息需要明确绑定。
- event 记录的 instance 和 sender 使用上述标签。At、MorphFrom、MorphTo 等字段使用字符串。ValidateUnit、ValidatePlayer、ValidateEffect、Option、FlyerHelper 和 ScopeContains 使用名称到布尔值的映射。roll 是大于等于 0 且小于 100 的百分数，WeaponTargetDistance 是非负距离。query_results 以查询命令后的完整参数为键，值为返回的事件名列表。空列表表示查询无结果，缺键表示尚无世界数据。
- 对于飘带和投射器，顶层 `effect_activation` 可设为 `"authored"` 保留模型轨道，或设为 `[{"ms":0,"active":true},{"ms":350,"active":false}]` 在动作内按相对毫秒控制启停。时间严格递增，首个开关前沿用模型轨道。未指定时，存活的 BeamSimple、BeamStandard 和 Splat 主实例使用生命周期预览。其他无网格模型在采样不到任何部件时沿用诊断回退，也可显式选择 `"diagnostic"`。检查 activation_source 和 diagnostic_parts。控制开关不修改材质透明度，外部输入与诊断均不能证明原始资源会自行发射。

选择内嵌动画后，按 STC 轨道采样 LAYR 的 UV 平移、缩放、旋转、图集帧、颜色和亮度，混合扭曲材质使用屏幕空间近似。PAR_ 发射器使用模型的贴图、发射速率、数量、骨骼位置、寿命、速度、颜色和尺寸进行确定性广告牌粒子预览。无网格粒子模型需明确选择动作。Death 动作按配套 Stand 末尾最多两秒预热，使用 preceding_clip 和 carried_particles 核对。短 Birth 的预览首发相位以 first_emission_at_birth 标识。没有可见发射时检查 no_particle_emission。

飘带按骨骼端点、宽度和颜色绘制纹理条带。盒形投射器按局部范围在水平面上投影。默认关闭且独立预览无活动图层时，diagnostic_parts 标明强制展示，不能判定为游戏中的激活状态。碰撞使用模型坐标零高度地面及首帧物理形状的静态包围盒，collision_contacts 是采样接触次数。体积按网格包围盒和密度积分计算均匀介质吸收。未模拟实际地图地形、动态刚体求解、碰撞子发射、完整体积光照和引擎级遮挡。

预览查询单独校验资源清单并缓存到 `preview-assets.sqlite`，不替换项目关系库。完整模型下看不清局部变化时，可按清单中从零开始的材质编号传入 `material_slot`，只绘制对应网格并独立取景，不叠加其他材质与发射器。此模式的扭曲遮罩只能作为局部运动证据。

核查 `animated_layers`、`particle_systems`、`particle_samples`、`particle_limit`、`texture_issues` 和输出视频。粒子样本数是各帧的累计绘制候选数，单帧最多 64 个系统、总预算 256 个粒子。非活动组件只作参考，禁止将同名候选自动当作有效资源。静态表情可以相对绑定姿态变化但帧间不动。
- `sc2_graph_analyze` 分页预览并记录特征。默认项目纹理，limit 在 1–500 之间，offset 从 0 开始。官方资源按需选择 scope=official 和 query。未分析的官方模型不提供完整反查。请核对 failed、errors 与 truncated。
- `sc2_graph_examples` 支持 Catalog 类名、中文机制词、关系链（范围伤害、持续伤害、周期召唤、光环、连锁效果）及已有 GUI 案例（攻击波、任务目标、胜负、对白、镜头等）。最多追踪 4 层效果、5 万条路径。名称候选、跨组件结构与静态案例均需回到实际项目复核。
- `sc2_graph_similar` 和 `sc2_graph_recommend` 默认从前 1500 条路径候选中按文件名及来源排序。mode=visual 按已分析纹理的感知哈希和颜色直方图比较，query 使用唯一逻辑路径。mode=semantic 支持中文颜色、领域别名及可选本地向量。默认纹理，候选上限 10 万条，按 scope、component 和 kind 收窄。

## 安装、更新与性能

安装器使用集成锁中的 imageio-ffmpeg，Galaxy 前端在 integrations/galaxy-frontend 执行 `pnpm run build` 更新本地产物。使用套件 CLI 或已注册的 MCP 入口。直接在虚拟环境启动 Python 时可能无法打开 CASC。项目索引合并本地依赖、TriggerLib、已验证 MPQ 成员名和双语名称。输入变化触发缓存更新，配置的主项目允许使用现有 Catalog 查询刷新过期库。其他目标须提供匹配的 Catalog。

只读快速查询使用来源身份、选择配置、构建、依赖解析和目录元数据。freshness=metadata 不覆盖同大小且修改时间未变的内容替换，精确校验使用 refresh 的 verify=true。明确的 source_context_id 仍走完整来源验证。记录的索引状态不能授权任何写入。

Galaxy 的 symbols 和 trace 共用符号库。已知函数名时可直接调用 trace，无需先查 status 或 symbols。普通查询按项目和来源选择复用解析结果，每次仍核对文件清单、依赖解析和游戏构建。来源上下文及前端文件摘要匹配时，跳过脚本收集和静态编译。隐式来源过期会重新解析，显式指定的过期上下文仍报错。带 build_id 的查询单独验证构建和 GUI 输入。

本地固定 NTFS 卷上的隐式来源检查首次计算完整 SHA-256。验证成功后，项目运行目录下的 sc2graph 保存绑定来源上下文的文件变更记录，供后续只读查询跨进程复用。逐文件比较卷标识、文件 ID、大小、创建时间、写入时间和 NTFS 变更时间，重算变化文件的哈希。目录清单外的来源指纹和游戏构建仍逐次校验。缺少或损坏记录、卷不支持或读不到可靠信息时，自动完整校验。文件变更记录不能防范伪造文件元数据。需要逐字节复核时显式传入 source_context_id，生成、写入和验收仍使用各自的严格检查。

## 本地向量配置

默认无模型。可通过 SC2_GRAPH_MODEL 指向本地 JSON 绝对路径，最多 128 MiB。tokens 为词表，vectors 为等长数值向量矩阵，每行对应一个词，维度 1–4096。可选 color_projection 为 64 行、同维度的 RGB 直方图投影矩阵。检索使用词向量均值和归一化余弦分数。每个模型 SHA-256 单独缓存向量。不会自动联网下载模型。颜色标签和相似度属于推断结果。

```json
{"tokens":["能量","energy","stone"],"vectors":[[1,0],[1,0],[0,1]]}
```

这是接口测试用的最小词表。实际语义质量取决于所选模型与词表覆盖。

### 定向验证缺失的依赖

在 CLI 或 MCP 的 `actor_timeline.world` 中传入 `reference_ids`，只读取指定的 StarCoop 对象及其父项、直接创建的 Actor 和声音链接。支持 1 到 64 个 Actor、Validator 或 Sound 标识，递归访问上限为 512 个。活动定义优先，不能同时启用 `starcoop_reference`。用返回值 `world.reference_sources` 区分 `active`、官方虚拟路径和 `missing`。预览不会写入项目或改变游戏依赖。

```json
{"reference_ids":["Actor:SIBarracksBuild","Actor:SIFactoryBuild","Actor:SIStarportBuild","Actor:SICivilianStructure_UpgradedSound","Validator:IsHyperionVoidCoop"]}
```

独立探针的银行记录可以证明武器、效果回调和单位状态变化。Actor 引用非空不能证明接收者存在。重复销毁、玩家战队徽标和奖杯条件需要分别核对现场实例。仅凭预览派发成功不能判为游戏已执行消息。

### 独立地图的 Actor 日志

在测试副本中为每次运行分配唯一前缀。用同条件的 `Print` 记录规则匹配，在接收者的信号或销毁事件中单独记录回执。以本次探针归档内的 `Alerts.txt` 增量调用 `sc2_mcp.graph_capture.actor_markers(log, prefix)`。先核对已知命中和不应触发的对照，再按帧、实例和类型配对。发送前打印仅证明条件匹配或目标可达。两个销毁请求共享一次销毁事件时，只能记录一次销毁。测试驱动显式创建的接收者需要单列。

### 本地 CASC 读取

原生 DLL 身份验证通过、所有候选解释器均返回 `CascOpenStorage (ansi) failed: 2` 时，Windows 上的 SC2Graph 会尝试创建临时只读视图。前提是 Python 能读取安装目录，且临时卷支持稀疏文件。视图支持 SC2 本地 v7 索引（9 字节键前缀、30 位偏移），复制配置和索引，按需填充归档块。原生 CascLib 负责解码、查找和枚举。退出读取上下文后清理视图。建库时 SQLite 在内存中排序，需预留内存。

如果视图初始化失败，已知路径仍可使用[本地托管后端](../../integrations/sc2-editor-mcp/tools/casc/README.md)。它核对安装构建与提取文件摘要。强制建库会报告原生失败原因，保留原索引。核验时对同一构建比较全部枚举行的摘要和已知文件的内容摘要。

独立测试图的 SG22 采集使用 `graph_capture.field_receipts` 校验完成银行、正负对照、日志前缀及 Actor ID。每条回执保留实例和帧号，只证明监听条件命中。目标消息需另核对接收端，测试中替换过的武器、验证器或引用也需单独标注。效果回调和单位创建不能单独证明 Actor 收到事件。

在同一帧中，较早的动画关闭消息可能立即销毁 Actor，导致后续监听项无法执行。用 `marker_sequences` 按帧号、类型、Actor ID 和实例代次核对顺序。在可疑消息前后分别打印，并记录接收端状态，避免把条件成立误报为消息完成。

对不存在的引用，`ActorScopeRefGet` 也可能返回非空句柄。用已注册名称、待查名称和不存在的名称向接收者发送只读 Print 探针，核对接收者身份。回放发现全局 Signal 缺少对应的 ActorCreation 注册时，`unbound global signal` 会列出同名信号监听者及其注册名称。默认预览不按监听者名称猜绑定。显式启用占位实例后仍要区分预览与现场证据。

按 `reference_ids` 选择 StarCoop 的 `CValidatorUnitType` 时，SC2Graph 同时解析其 Value 指向的单位及父对象。检查 `reference_sources` 中的 active、来源路径或 missing。读取外部参考不会改变地图的活动依赖。

升级后重启旧 MCP 服务才能加载新操作。对资源读取和游戏表现分别取证。
