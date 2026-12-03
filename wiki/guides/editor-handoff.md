# 编辑器交接清单

[English](editor-handoff.en.md)

仅需要原生编辑器操作时，使用本清单完成交接。智能体应在实现任务结束时给出与本次修改相关的步骤，不必重复整份编辑器说明。

## 离线优先验收

用于明确要求的原生操作、必须原生保存、专项编辑器验收，以及先诊断并尝试补齐离线生成器后仍受阻、或必须取得原生样本的步骤。默认先完成任务需要的离线生成、检查和运行验收；原生控制按 `agent-desktop` → `computer-use` 回退。启动前记录目标、已尝试的补全或缺失证据，以及具体原生操作原因；取得所需证据后回到离线流程。普通 GUI 制作、静态检查和地图运行测试按[离线流程](offline-testing.md)选择证据。

生命周期的 `Editor accepted` 是按需分支；离线运行可从 `static validation passed` 直接达到有范围的 `packaged runtime passed`，不冒充编辑器验收。账本 `Validation Route: offline` 需要 `Offline Validation` 和实际运行证据；旧账本缺省走 `editor`。

## 打开地图和模组

1. 从 `agent-config.json` 的 `paths.sc2_install_dir` 定位 `Support64\SC2Editor_x64.exe`。将 `.SC2Map` 或 `.SC2Mod` 归档解析为文件的绝对路径。Components 目录使用目录内 `ComponentList.SC2Components` 的绝对路径。目标文件、组件清单或编辑器程序缺失时，报告缺失路径并停止打开。
2. 按下方工具发现步骤枚举窗口。按 PID 和可执行文件路径确认实例。已有本任务获准操作的匹配实例时，在该窗口通过 **File → Open** 选择上述文件。需要切换控制工具时按下方接续要求处理。
3. 需要新启动时，已登记的组件地图走 `sc2_validate_open_editor`，保留地图外壳预检和会话协调。其余目标在确认无会话冲突后，使用下方命令启动。预检阻止启动或其他会话占用时，报告原因并保留现有会话和未保存文档。
4. 启动或打开后，重新观察目标窗口和当前文档，检查载入错误。遇到同名文档时，将本轮实际选择的绝对路径及打开记录与观察结果核对。仅要求打开时，到载入验证为止。获准保存时核对保存位置和格式，读回目标组件并重开确认。触发器变更再复核官方脚本，按受影响范围审计字符串锚点。

`$desktopExe` 和 `$editorExe` 是已核实的程序绝对路径，`$sc2Install` 是 SC2 安装根目录，`$targetPath` 是第 1 步选定的文件，`$product` 取该安装已核实的产品标识。

```powershell
& $desktopExe launch --no-attach --cwd $sc2Install --arg=-loadfile --arg $targetPath --arg=-product --arg SC2 --arg=-uid --arg $product $editorExe
```

### 桌面工具发现

在当前桌面会话运行 `Get-Command agent-desktop -CommandType Application -ErrorAction SilentlyContinue`。找到程序后，用核实的路径运行 `--version`、`skills get desktop`、`skills get platform` 和 `list-windows --help`。根据当前版本执行窗口枚举。个人技能可用于补充阅读。

### 桌面控制接续

<!-- eval:desktop-handoff -->
`agent-desktop` 未安装或无法定位窗口、验证焦点、操作必要控件时，检查当前宿主是否提供 `computer-use`，可用时按宿主说明接续。已有窗口时，在同一获准会话重新选择目标窗口和文档，核对已有动作与对话框后接续。需要新启动的已登记地图仍走第 3 步，启动后重新定位；其余目标通过已核实指向同一配置安装的 Windows 启动入口打开编辑器，再从已核对的窗口选择明确文件。沿用同一启动预检、会话归属和操作授权。截图可用时，仍须确认有可靠的输入能力和操作结果。遇到共享锁、其他会话占用或预检阻断，先解决原阻塞。两种控制工具均无法安全完成时，交接受阻步骤、目标路径及保存后的读回要求。
<!-- /eval:desktop-handoff -->

### 本机窗口枚举经验

专用计划任务属于本机可选配置。如果本机已有授权的窗口枚举任务，核对它为本次执行生成的结果，并在实际操作会话重新确认窗口。缺少可用桌面控制时，交接具体的打开、保存或读回步骤，以及目标绝对路径。

## 问题生命周期门槛

编辑器交接是问题生命周期的第五个门槛：`reported` → `root cause confirmed` → `source fixed` → `static validation passed` → **`Editor accepted`** → `packaged runtime passed`。

仅静态测试通过不能证明游戏运行；离线路线按上文收集实际运行证据。原生路线中，执行编辑器验证的人必须确认正确的模组/地图依赖配置、检查警告、保存为 Components，并记录测试场景与结果。

交接报告必须明确写出当前最高状态。例如：`static validation passed；等待 Editor accepted`。未实际执行游戏内验收时，不使用“彻底完成”或“已经完全修复”。

## 源文件与部署模式

先读取 `agent-config.json` 的 `project.source_mode`：

- `in_place`：配置的 `paths.mods_dir/<primary_mod>` 就是唯一权威源。直接编辑并验证该目录；`deploy-mod.py` 只报告安全的 no-op。不要创建另一份可编辑模组副本。
- `workspace_copy`：`project.source_mod` 指定的主模组副本是唯一权威源；路径相对工作区或为绝对路径，缺失时停止写入。先运行 `python tools/deploy-mod.py --dry-run` 核对方向，再部署到SC2目录；禁止反向从部署目录覆盖工作区源。

部署方式由初始化后的项目配置决定。自动部署保留 `project.primary_mod` 子目录；显式 `--source` 按文件夹名部署。先核对 dry-run 的完整目标路径。已配置源缺失时停止，不寻找同名旧副本。

---

## 需要原生重新生成 Galaxy 时

1. 保存手写脚本源码。`workspace_copy` 模式先运行 `python tools/deploy-mod.py --dry-run` 核对方向，再复制组件；`in_place` 模式跳过部署。
2. 在 SC2 编辑器中打开 `<ModName>.SC2Mod`，确认触发器编辑器中的自定义脚本块或 `include` 引用指向预期源码。
3. 编译触发器，然后选择 **File → Save**，将模组保存为 **Components**。由编辑器重新生成 `Lib*.galaxy`；不要手工向编译库粘贴脚本。

### 通过触发器树完整重编译

需要原生完整重编译时，用当前已验证的桌面控制工具确认焦点在目标文档的触发器树内，并选中目标库中的一个触发器。逐步执行并观察结果。

1. 按 `Ctrl+W`，确认树中新增了临时元素。
2. 按 `Ctrl+Z`，确认刚新增的元素已撤销。
3. 按 `Ctrl+S` 保存，按[源码到运行时的核对](#源码到运行时的核对)检查生成脚本。

当前窗口或选区与预期不符时，先重新定位。`Ctrl+W` 未新建元素时，先核对当前上下文和菜单命令，再决定下一步。

---

## 需要 Mod XML 或 GUI 的编辑器验收时

1. 在 SC2 编辑器中打开 `<ModName>.SC2Mod`。
2. 检查编辑器输出面板中的 XML 警告；保存前解决 catalog 类型或 ID 问题。
3. 选择 **File → Save**，将模组保存为 **Components**。
4. 如果直接编辑了地图的 `Triggers` XML，请在编辑器中重新打开受影响的 `.SC2Map` 并保存为 **Components**，让 `MapScript.galaxy` 重新干净生成。

---

## 需要地图组件原生验收时

1. 按[打开地图和模组](#打开地图和模组)选择配置路径 `paths.campaign_maps_dir/<Category>/<MapName>.SC2Map/` 下的组件清单。
2. 确认 **Modules → Dependencies** 中包含 `<ModName>.SC2Mod`。
3. **绝不**在项目模组作为外部 override 激活时打开 Blizzard 地图。
4. 选择 **File → Save**，将地图保存为 **Components**。

---

## 从编辑器运行地图

需要从编辑器启动游戏测试时，确认当前活动文档是目标地图，再按 `Ctrl+F9` 执行 **Test Document**。验证模组改动时，在引用该模组的目标地图中运行。确认客户端实际载入地图，再执行本轮验证场景。日常地图运行验收按[离线优先验收](#离线优先验收)执行。

## 游戏测试后

1. 提取运行时警告/错误：`python tools/extract-playtest-bugreport.py`。
2. 按[测试反馈工作流](../implementation/testing-feedback-workflow.md)进行分诊。
3. 在[活动问题账本](../implementation/bug-reports/latest.md)中记录并跟踪缺陷。

## 源码到运行时的核对

命令行入口遵循[打开地图和模组](#打开地图和模组)。在 B98370 的独立模组实验中，直接传文件夹会被按归档目标打开，普通保存可能将其替换成失败的 MPQ；显式组件入口的保存则保留文件夹。首次使用新入口须在完整独立副本验证；仅“另存为”也可能保留旧生成库，仍按下文核对实际代码。

外部编辑前关闭受影响的文档并备份，避免编辑器旧缓冲覆盖磁盘修改；用户已确认关闭且未重新打开时复用该确认。若重生成包含依赖模组，先重载、编译并保存受影响的依赖，再保存引用它的主模组及地图。

保存后只读核对生成代码中本次关键动作、全局声明、事件注册和初始化顺序。不能只看修改时间；若仍是旧循环、缺少新动作或出现未声明的 lv_，本次运行尚未验证新源码。先处理生成链，不继续叠加候选修复。GUI 中存在空自定义动作也不证明清理已执行。案例见[归档经验 S1](../../docs/agents/retrospective.md)。

保存后的 Triggers 若被编辑器整理，复查改变的引用及本次结构，再按实际目标、语言执行字符串锚点审计。全新开局与旧存档分开验证；普通存档与胜利转场分开验证。只通过一个静置或显示场景时，记录该场景结果，保持其他验收项待验证。
