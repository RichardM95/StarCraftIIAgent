# 离线优先的构建与测试

[English](offline-testing.en.md)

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

实机记录附客户端构建、地图或归档身份、依赖组件、前置状态、操作和结果。用截图记录显示，用 Bank 或增量日志记录玩法结果。将批量静态范围与实机代表图范围写入验收记录。

## 共享并发保护

`open_editor` 与 `launch_test` 共用同一互斥，同时检查编辑器与游戏；默认在被占用时立即返回 `heavy_activity_busy`，不自动排队或等待。

`sc2_validate_run_test` 在生成前检查启动环境。查看 `phase=launch_preflight` 的错误，锁访问失败是 `heavy_activity_access_denied`，任务占用、已运行的客户端或编辑器、启动器交接见 `heavy_activity_busy` 的 `reason`。若准备成品后才遇到阻塞，结果带上 `probe_id`、归档哈希和 `resume_available`。恢复启动环境后，调用 `sc2_probe_run` 启动同一成品。工具重新校验源、成品和构建清单。进程已经启动时用 `sc2_probe_result` 收集原运行证据。

隔离的单位数据测试图可显式传 `catalog_only: true`，GUI 编写请求也可使用同名字段。数据按地图声明的依赖加载，生成阶段只编译地图自己的 GUI 与原生定义。此范围适合核对由 Catalog 实现的单位能力，报告记录 `script_scope: catalog_only`。

内部流程可用 `wait_for_activity(task, timeout=..., interval=..., include_editors=True)` 做显式有界等待；只有获取锁阶段会重试，业务异常原样传出、不重放；其他公共 API 是否等待仍由各自调用方决定。

涉及专用 Bank 时，同一租约覆盖备份、启动、观察和恢复，等待阶段不改 Bank；只关闭核实归属的本轮客户端。已加载旧模块的长期服务需安全重新加载后才使用新代码，手动或外部入口不自动遵守此互斥。

## 玩法断言

给 `sc2_validate_run_test` 传入可选的 `gameplay_probe`，从隔离地图的 GUI 读取观测值。在地图里通过真实的授予或下令入口操作，用全局整型变量记录操作前后的实际值。确认采集完毕后把 `observed` 对应变量设为 1。生成器在 `sample_seconds` 后把值和差量写入本轮唯一 Bank，证据范围为所选场景。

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

离线生成器已覆盖一种限定的全局目录链接数组：`gamelink` 的 `Unit`／`Weapon` 选择器、单维字面最大下标 0—8191，以及实际 `Ntve/C9DCA6C0` 的 None／null 初值。编辑器最大下标 20 生成 `string[21]`，保留 null 默认值，不生成整数组赋值。动态维度、其他目录类型、非 null 或缺失初值继续拒绝；这不代表完整依赖闭包已通过编译。字段形状与拒绝边界见[独立回归](../../integrations/sc2-editor-mcp/tests/test_trigger_codegen_global_gamelink_arrays.py)。

用户明确要求原生操作、需要原生保存或专项编辑器验收时，说明具体原因并进入[编辑器交接](editor-handoff.md#打开地图和模组)。

收到 `trigger_generation_unsupported` 时，按 `next_action=diagnose_offline_generation` 核对目标工作副本、活动定义、报错文件和节点。`editor_required=false` 表示工具没有代为决定编辑器路线。确认目标逻辑所需结构超出当前生成器能力后，记录缺口和具体原生步骤，从已核实的工作副本接续。生成器缺口单独记录，供后续维护。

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
