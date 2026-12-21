# 离线优先的构建与测试

[English](offline-testing.en.md)

唯一的 Galaxy 编译器无法运行时，打包流程会尝试从已校验的本地 ZIP 恢复一次。基础编译失败、恢复失败、输入过期或强制规则确认错误会阻止打包。仅当基础编译通过、附加强制规则未完成时允许隔离测试。包报告的 `validation.restricted` 和运行记录的 `galaxy_validation.restricted` 保留限制，即使已观察到运行标记，也不能报告整体验收通过。恢复后重新检查、打包和验证，旧记录保留原状态。详见[统一检查](trigger-pipeline.md)。

默认执行顺序是 **离线生成、检查和按任务需要的运行验收 → agent-desktop → computer-use**。后两项是需要原生操作时的回退，不是每次都要执行的验收阶段。离线证据已满足任务时即完成；用户明确要求原生操作或需要专项编辑器验收时，直接走对应分支。

普通工具、文档和静态检查任务不启动编辑器或游戏。需要运行地图时，默认使用 `sc2_validate_run_test(project_id, installation, product="s2_cn", sample_seconds=5, startup_timeout=120, probe_timeout=120)`。它返回后台任务 ID，通过 `sc2_job_status` 查询，并可用返回的 `probe_id` 调用 `sc2_probe_result` 恢复收集。

入口检查明确地图及其依赖，离线生成 GUI 对应的 Galaxy、检查类型、生成并回读独立 MPQ，再直接启动游戏。源码及其生成文件保持只读。Mod 可离线检查；运行测试需提供实际依赖它的地图，不自动挑选生产地图。旧 `sc2_validate_launch_test` 只归档并启动已有产物，不负责重编译。

每次冒烟测试使用唯一 Bank，记录运行身份、地图初始化事件和指定游戏时间后的心跳，并保留离线执行消息标记。结果绑定输入指纹、构建与归档哈希、Bank 和本次增量日志。已有游戏或编辑器会阻止测试；取消、超时、旧 Bank、失去运行身份或源码变化不能得到通过结论。只终止核实归属的测试进程。

`packaged_runtime_passed=true` 的范围以结果的 `scope` 为准。默认 `map_smoke` 只覆盖代码执行、短时间游戏推进和相关脚本错误检查。玩法探针覆盖其配置的断言，任务胜利、画面、存档兼容和复杂玩法各需对应观测。

## 隔离地图的 UI 资源

需要核对命令卡或界面资源时，给 `sc2_validate_run_test` 传入可选的 `ui_requirements`。三个字段均可单独使用。

```json
{
  "buttons": {"PassiveList": "Assets/Textures/PassiveList.dds"},
  "icons": ["Assets/Textures/NextPage.dds"],
  "layouts": ["Base.SC2Data/UI/Layout/PassiveList.SC2Layout"]
}
```

`buttons` 按钮目录 ID 对应期望图标，`icons` 用于其他贴图，`layouts` 列出明确需要的布局。预检在打包后、启动前读取成品地图与活动依赖。响应和恢复结果中的 `ui_preflight` 记录成品哈希、按钮实际图标、资源组件与成员。失败在 `phase=ui_preflight` 报告具体缺项、图标不符或来源无法解析。若同一组件内有多个同名成员，用带 `.SC2Data` 或 `.SC2Assets` 前缀的完整成员路径明确要求。预检通过后，在游戏中观察图标、角标、点击和翻页。

## 正式战役地图命令卡验收

隔离图与正式战役表现不一致时，对照地图声明的依赖、受影响字段的组件来源，以及客户端实际显示和执行的结果。批量覆盖后，给有效命令卡审计重复传入明确的地图路径。

```powershell
python tools/audit-actor-and-card-integrity.py --mode effective --mod-dir "<地图一.SC2Map>" --mod-dir "<地图二.SC2Map>" --mods-dir "<SC2 Mods 目录>" --unit "<单位ID>" --strict --json --ui-language zh-CN
```

逐图核对预期字段是否来自正确的地图或共用依赖，记录缺少覆盖、未确认依赖和读取失败的地图。按依赖组合和任务专用例外选代表图。保留正式入口的依赖声明与加载方式，并观察实际卡页、格位、可见和灰显状态。通过玩家命令卡发出指令，核对训练入队、实际效果或拒绝结果。涉及解锁时比较解锁前后，涉及形态时分别观察相关形态。

实机记录附客户端构建、地图或归档身份、依赖组件、前置状态、操作和结果。将批量静态范围与实机代表图范围分别写入验收记录。

### 命令卡操作与证据

测试前先记录正式根卡、前置科技和预期路径。隔离图若借用格位、开放隐藏页或直接发令，在截图和结果旁标明临时改动及用途。由临时入口测得的扣费只能说明对应指令的表现。验证正式界面时撤掉覆盖，按新输入重新打包，核对原格、入口和返回操作。设计隐藏的页面应确认入口仍不可见。保留的科技注入和脚本发令也要注明。

批量生产和变异按[分阶段测量](../implementation/xml-patterns/production.md#batch-and-morph-measurements)取样。比较同一科技状态下的提示、有效值与实际变化，记录游戏时间的采样间隔和人口精度。

| 证据 | 可以确认的范围 |
| --- | --- |
| 有效 Catalog 审计 | 字段来源、继承、能力挂载和需求。共格判定见[审计说明](../../skills/sc2-tools-validation/SKILL.md#audit-actor-and-card-integritypy) |
| 客户端截图 | 当时的格位、图标、可见与灰显状态 |
| 脚本发令、原生事件及 Bank 或增量日志 | 分开记录命令被接受、实际开始、完成或中断及观察到的效果 |
| 玩家点击及结果 | 所点格位能否操作、切换后显示什么、恢复后能否再次使用。热键另记，脚本发令不能替代点击 |

- 同格按钮按适用状态从空闲进入选目标、持续施法、变形或载员，点击取消或卸载后复查原格并再次操作。双取消需在同一时刻确认施法可取消且队列有待取消项，逐次核对订单和队列变化。
- 自动施放保持正式默认值复现。卸载后记录同一施法者、目标、距离和载员变化，在保护期内加入第二个合法目标，期满后再查原目标资格。双自动技能按[共享能力检查](../implementation/xml-patterns/catalog-rules.md#state-transitions-and-shared-abilities)分别建立单项对照和重叠场景。
- 未建立目标状态或未捕获施法窗口的分支保留待验。仅对实际观察到预期结果的场景记录 `packaged runtime passed`。

## 共享并发保护

`open_editor` 与 `launch_test` 共用同一互斥，同时检查编辑器与游戏；默认在被占用时立即返回 `heavy_activity_busy`，不自动排队或等待。

`sc2_validate_run_test` 在生成前检查启动环境。查看 `phase=launch_preflight` 的错误，锁访问失败是 `heavy_activity_access_denied`，任务占用、已运行的客户端或编辑器、启动器交接见 `heavy_activity_busy` 的 `reason`。若准备成品后才遇到阻塞，结果带上 `probe_id`、归档哈希和 `resume_available`。恢复启动环境后，调用 `sc2_probe_run` 启动同一成品。工具重新校验源、成品和构建清单。进程已经启动时用 `sc2_probe_result` 收集原运行证据。

Windows 上遇到 `heavy_activity_access_denied` 时，在已授权的主机会话中核对同一用户、同一锁路径和解释器。若仅工作区虚拟环境启动器无法读写，可按 `.venv/pyvenv.cfg` 的 `executable` 核对同版本基础解释器，在本次进程的 `PYTHONPATH` 中加载工作区 `tools`、`integrations/sc2-editor-mcp/src` 和该虚拟环境的 `Lib/site-packages`。先验证 `heavy_activity(..., include_editors=True)` 可获取和释放，再走原来的受控启动接口。不要删除锁、改共享目录权限或另设锁目录。桌面工具独立核对 `status` 的可访问性和 `state_root_privacy.ok`，私有状态目录受阻时可让工具在当前用户目录新建独立状态目录。

B98370 原生保存时，多行自定义脚本动作（Ntve 00000123）可能丢失未缩进的行首。离线生成会拦截换行开头且存在顶格代码行的这种动作。独立测试图按编辑器保存格式给代码块保留 12 个空格基础缩进，正式图继续使用 GUI。已声明的 `CustomAI` 即便没有启动动作也要核对本图 AI 脚本。原生保存脚本与带探针的离线包入口和依赖可能不同，分别记录诊断和测量，不能据此认定临界跳转或总容量已通过原生边界验证。

隔离的单位数据测试图可显式传 `catalog_only: true`，GUI 编写请求也可使用同名字段。数据按地图声明的依赖加载，生成阶段只编译地图自己的 GUI 与原生定义。此范围适合核对由 Catalog 实现的单位能力，报告记录 `script_scope: catalog_only`。

此选项不重新生成依赖 GUI，也不保证游戏不会运行依赖已发布的触发器。测试图显式引用依赖触发器句柄时，生成器核对其 GUI 身份和已发布 `Lib*_h.galaxy` 中的声明，只向静态检查提供声明；不会向运行包重复写入声明或初始化。头文件缺失或名称不符时拒绝构建，声明来源的哈希参与新鲜度检查。该支持限于触发器句柄，不开放任意依赖 GUI 函数调用；实际开关状态和相关事件仍须由运行证据确认。

完整 GUI 生成会记录实际重新生成的库，并核对有效 `CGame/Dflt/TriggerLibs`。打包时只在独立运行副本的 `Base.SC2Data/GameData/GameData.xml` 中移除这些库的自动加载项，避免原有 `Lib*.galaxy` 与新代码重复定义；官方外部库、未重新生成的库及 Catalog-only 依赖保留。注册表和相关 Catalog 文件参与构建新鲜度检查，原始模组与初始化顺序不变。B98370 对照中，已有 typed GameData 时仅追加独立 manifest Catalog 仍发生重复定义，原位追加相同移除项通过；不要把这项局部运行证据扩大为所有项目初始化验收。字段保留、归档依赖及变更失效边界见[回归](../../integrations/sc2-editor-mcp/tests/test_trigger_runtime_libraries.py)。

触发器回调的 GUI 局部变量须在条件和 `runActions` 检查之前初始化，与原生生成顺序一致；条件可能直接读取这些变量。动作内循环和缓存的赋值仍留在原动作位置。遇到条件读取空单位等运行错误时，先对照原生回调的初始化顺序，不通过改动玩法条件掩盖生成差异。该顺序及初始化只执行一次由[回归用例](../../integrations/sc2-editor-mcp/tests/test_trigger_local_initializer_order.py)约束。

内部流程可用 `wait_for_activity(task, timeout=..., interval=..., include_editors=True)` 做显式有界等待；只有获取锁阶段会重试，业务异常原样传出、不重放；其他公共 API 是否等待仍由各自调用方决定。

涉及专用 Bank 时，同一租约覆盖备份、启动、观察和恢复，等待阶段不改 Bank；只关闭核实归属的本轮客户端。已加载旧模块的长期服务需安全重新加载后才使用新代码，手动或外部入口不自动遵守此互斥。

## 玩法断言

### 基础指令反查

```powershell
python tools/audit-actor-and-card-integrity.py --mode effective --mod-dir "<组件>" --unit "<形态ID>" --basic-commands --json --ui-language zh-CN
```

重复传入 `--unit` 覆盖站立、埋地、扎根和拔起形态。按实际生产入口核对依赖、父对象和地图覆盖。检查主卡移动、停止、原地防御、巡逻及攻击，无攻击能力时检查搜索移动。只有停止能力的形态只要求停止。速度为零不能单独证明缺少移动资格。

- `basic_commands.checks` 按能力类和原生命令推断。区分缺能力、缺主卡入口、隐藏或无效、条件受限和已配置。对照 `buttons` 中的索引、来源、Show / Use 及 `collisions`。继承残留的 `unmounted_button` 不代表应补能力。检查 `main_index_gaps` 和 `removed_buttons`，特别注意删除索引后被截断的后续按钮及换槽后沿用的旧需求。
- 用 `--basic-policy rules.json` 指定例外，例如 `{"DemoBurrowed":{"require":["ReturnHome,Execute"],"ignore":["move,Patrol"]}}`。同项以 ignore 为准。出地和拔起按常见能力名识别，自定义返回命令用 require 指明。核对 `review_return_for` 提示，并沿实际变形目标验证双向返回同一品系。
- 报告为只读建议，保留原有退出码判定。继承不完整、脚本显隐和科技限制需另查。分别测试解锁前后和共享格位的每个状态，检查点击、快捷键和取消后入口恢复。

### 实机证据边界

下令被接受、最终状态生效、界面显示正确分别取证。按施法、飞行、变形和动画时长设置超时，在窗口内轮询目标形态、位置、费用及效果。超时记录最后状态和时间，单次过早采样不能判失败。脚本下令不能证明按钮可见或可点击。

放置时分别观察占地网格、模型、随鼠标移动、可达与不可达提示、取消清理和实际落点。变异后独立检查模型、世界悬停名、选择面板和头像。用户接手时保留窗口，不切图、不注入操作。用户确认需标明来源与范围。静态检查只记 `static validation passed`，实际打包运行有步骤和结果的范围才记 `packaged runtime passed`，编辑器验收另记。

[独立测试地图](../../skills/sc2-map-triggers/references/gui-first.md#test-maps)可以直接用自定义脚本或 GUI 布置场景和采样。验证正式功能时，保留正式物编或 GUI 实现，通过真实授予或下令入口操作。给 `sc2_validate_run_test` 传入可选的 `gameplay_probe`，用全局整型变量记录操作前后的实际值。确认采集完毕后把 `observed` 对应变量设为 1。生成器在 `sample_seconds` 后把值和差量写入本轮唯一 Bank，证据范围为所选场景。

| `kind` | `globals` 中的观测键 | `expected` 中的断言键 |
| --- | --- | --- |
| `reward_grant` | `observed`、`units_before`、`units_after` | `units_granted` |
| `command_effect` | `observed`、`submitted`、`resource_before`、`resource_after`、`charges_before`、`charges_after`、`effects_before`、`effects_after` | `submitted` 固定为 1，另给出 `resource_spent`、`charges_spent`、`effects_applied` |
| `coverage_mask` | `observed`、`matched_mask` | `matched_mask` 为正的 32 位有符号整数，精确比较 |

`globals` 的值填写实际生成的 `gv_` 整型符号，`expected` 的值填写非负整数。命令提交后仍需核对所选场景的实际扣费、充能与效果。界面操作由场景驱动，使用足够长的采样窗口记录结果。

多挂点或多分支测试优先共用一张隔离图。为每项分配唯一位，从零开始累计实际通过的项，完成采集后设置 `observed=1`。九项完整覆盖的期望掩码为 `511`，`255` 表示还有一项未通过。需要比较动作前后数值时，使用 `command_effect` 的差量断言。

发射场景宜分别采集发射效果、逻辑出生坐标、弹体首次可见时的模型坐标和命中。核对首帧时，将同一运行中的炮口挂点和弹体自身模型原点对照，记录每项编号、采样时刻与误差。将客户端增量日志或截图和运行身份、归档哈希绑定。测试图可加炮口定位标记。发布候选用正常命令和正式呈现再走一次发射与命中。

## 耗时与较长场景

结果返回 `stage_seconds`，分别记录依赖、静态检查、生成、打包和运行耗时。错误保留原始代码与 GUI 节点定位，补充 `phase` 和 `editor_required`；未知错误不会自动成为编辑器回退理由。

`sample_seconds` 支持 0.25—600 游戏秒。长场景应相应提高 `probe_timeout`；默认仍为 5 秒冒烟。采样时长覆盖场景不等于玩法结果通过，业务 Bank 仍需单独核对。

收集结果时先完整核验来源内容、文件清单及依赖解析。只有这些指纹覆盖本次构建的全部输入和脚本来源时，才复用该检查，省去重复解析触发器；覆盖不足则走原有完整解析路径。结果的 `freshness_validation` 区分两条路径，不使用跨次过期缓存。

## 何时使用编辑器

离线生成器支持已核对原生输出的 GUI 巡逻记录结构：全局标量或一维记录数组，`int/fixed/bool/unit/point` 标量成员及一维字面长度成员数组；保留成员初值、数组最大下标加一和结构成员访问。嵌套结构、结构参数和可执行成员初值仍明确拒绝。结构体、同名局部变量、根作用域常量及拒绝边界见[结构体回归](../../integrations/sc2-editor-mcp/tests/test_trigger_codegen_structures.py)。这些静态能力不证明任务流程或游戏运行通过。

部分新版官方原生函数只出现在 GUI 定义中，缺少匹配的 Galaxy 头声明。`TransmissionSendForPlayerSelect` 等受限补充仅提供静态类型检查，保留官方定义来源与指纹，绝不把推导声明加入游戏入口；客户端 ABI 必须通过实际运行验证。

离线生成器已覆盖一种限定的全局目录链接数组：`gamelink` 的 `Unit`／`Weapon` 选择器、单维字面最大下标 0—8191，以及实际 `Ntve/C9DCA6C0` 的 None／null 初值。编辑器最大下标 20 生成 `string[21]`，保留 null 默认值，不生成整数组赋值。动态维度、其他目录类型、非 null 或缺失初值继续拒绝；这不代表完整依赖闭包已通过编译。字段形状与拒绝边界见[独立回归](../../integrations/sc2-editor-mcp/tests/test_trigger_codegen_global_gamelink_arrays.py)。

用户明确要求原生操作、需要原生保存或专项编辑器验收时，说明具体原因并进入[编辑器交接](editor-handoff.md#打开地图和模组)。

收到 `trigger_generation_unsupported` 时，按 `next_action=diagnose_offline_generation` 核对目标工作副本、活动依赖、报错文件、节点和定义。`editor_required=false` 表示工具没有代为决定编辑器路线。先区分依赖、引用、项目源码和环境错误；确认为生成器能力缺口后，优先尝试补齐生成器：建立最小失败回归，依据活动定义、模板或匹配的官方脚本实现通用能力或受约束兼容规则，验证当前项目及既有项目夹具，再重新生成、检查并完成任务需要的运行验收。沿用[项目隔离与缺口修复流程](trigger-pipeline.md#新模组接入与多项目隔离)，保持其他项目的映射与源码边界。

缺少语义证据时，记录无法确认的结构和所需样本；修复尝试仍受阻时，记录具体失败及剩余步骤。需要原生样本、保存或观察才能推进时，才按 `agent-desktop` → `computer-use` 执行必要步骤，取得证据后回到离线补全与验证。生成器缺口本身不是立即转入编辑器的理由；可执行产物须保留完整逻辑，生成文件继续作为只读证据。

依赖缺失、引用错误、Galaxy 编译错误和环境故障按各自阶段诊断。遇到共享锁或其他会话占用，保留现有会话。仅启动受阻且源、活动依赖、构建清单和归档都仍匹配时，用原 `probe_id` 续跑。修复候选或依赖后，按新输入指纹重新生成并验证受影响的候选。已启动的进程用原探针收集证据。

## 验收记录

保留现有状态名称。离线路线允许 `static validation passed` 直接到有明确范围的 `packaged runtime passed`，不授予 `Editor accepted`。

账本填写 `Validation Route: offline`，并记录 `Validation`、`Offline Validation`（构建、归档及执行证明）与 `Runtime Validation`（目标、复现步骤、观察和范围）。编辑器路线填写 `editor`；旧记录缺省按 `editor` 审计，仍要求真实的 `Editor Validation`。缺失证据不以 skipped 或空占位替代。

交付时给出组件或归档身份、实际验证入口、观察到的变化和该证据支持的状态。引用本轮指纹、Bank、增量日志或截图。候选已实测时说明部署进度；已部署时用相关成员的读回哈希确认正式与候选的对应关系。

| 当前证据 | 交付示例 |
|---|---|
| 正式源通过静态检查 | 正式组件的 Catalog 回读确认潜地形态有该命令，`static validation passed`，仍待进游戏操作。 |
| 隔离候选通过运行验收 | 隔离地图从潜地形态的原命令卡点地后，充能从 2 降为 1 并生成两只召唤物，达到此施放场景的 `packaged runtime passed`，候选待部署。 |
| 正式包与实测候选一致 | 同一施放场景的候选已通过，正式包的相关成员哈希与实测候选一致，实际操作及观察范围见候选 Bank。 |
