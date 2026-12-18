# 共享本地工具、MCP 与 Skill

[English](shared-tools.en.md)

现有工具负责成熟工作流；新增能力由本地命令和 MCP 共享实现，Skill 负责路由、复核和验收。[技能入口](../../skills/sc2-shared-tools/SKILL.md)、[能力对应表](../../integrations/CAPABILITIES.json)、[技能合并记录](../../integrations/SKILL-MERGE.json)分别描述调用策略与来源。

## 安装与诊断

使用 Python 3.12 或更新版本。安装器为 SC2 Editor MCP 建立独立环境，优先使用锁定依赖；可显式选择包索引。

```powershell
python tools/sc2-integration.py --ui-language zh-CN install --index-url https://pypi.org/simple
python tools/sc2-integration.py --ui-language zh-CN configure
python tools/sc2-integration.py --ui-language zh-CN diagnose
python tools/sc2-integration.py --ui-language zh-CN register
```

`configure` 保存本机配置。`register` 注册 `sc2-editor` MCP 和技能入口。注册前备份本机配置。

## 能力归属

| 任务 | 默认入口 |
|---|---|
| Catalog 有效值、GUI 触发器、字符串锚点 | 现有 Catalog、触发器和本地化工具 |
| 地形与单位迁移 | 现有地形和迁移工具，按各自能力证据执行 |
| 官方皮肤、模型和素材链 | 官方资源技能与共享实现 |
| 地图外壳、地区环境、编辑器警告 | 共享诊断与候选工具 |
| 候选差异、提交、恢复 | 同一共享事务入口完成整个修改 |

新增能力优先调用已连接 MCP；连接不可用时使用同一实现的 CLI。业务拒绝不能通过切换入口绕过。提交状态不确定时先查询已有任务或事务，禁止盲目重复提交。

## 本地调用

CLI 等待本次提交的任务完成。执行成功返回退出码 `0`，任务失败、取消或中断返回 `1`，非法请求返回 `2`。`sc2_job_status` 和 `sc2_job_cancel` 只返回本次查询或取消请求的结果。即使查询成功，也要检查任务的 `state`。

提交响应丢失时，用原候选 ID 调用 `sc2_changes_inspect`，查看 `application.change_id` 和 `application.state`。已提交或已回滚的候选再次调用 `sc2_changes_apply` 会返回原提交记录。回滚使用提交 ID。旧普通候选可能没有关联记录。

项目共用状态目录时，新事务的 `owner.json` 记录地图归属。若清单损坏，保留现场并按诊断路径核对备份。能确认属于另一张地图的坏清单不阻断当前地图；旧记录归属不明或两份记录矛盾时仍会阻断。

空间引用保留类型边界：`Objects` 中的 `Group` 与放置对象可以使用相同编号，例如 `UnitFromId(1)` 和 `UnitGroupFromId(1)` 分别指向单位与单位组。不要为消除这种误报重编号地图对象。同类重复编号仍会被拒绝，组成员必须指向对应类型的实际对象，单位组不能代替缺失单位。见[引用回归](../../integrations/sc2-editor-mcp/tests/test_cross_validation.py)。

大结果返回 `report_name` 和正文字符数 `characters`。调用 `sc2_report_read` 时从 `offset=0` 开始，将每页的 `next_offset` 用作下一次偏移，直到它为 `null`。

```powershell
python tools/sc2-local.py --ui-language zh-CN capabilities
python tools/sc2-local.py --ui-language zh-CN tools
python tools/sc2-local.py --ui-language zh-CN call sc2_project_open --arguments-file open.json
```

`open.json` 指定明确目标，不默认选择另一个项目的 LoyalWOL：

```json
{"path":"<Components绝对路径>","writable":false,"search_roots":["<SC2安装绝对路径>"]}
```

随后使用实际返回的 project_id，通过 `sc2_official_assets_search`、`sc2_validate_map_shell`、`sc2_validate_data_warnings` 等接口调查。`tools --operation <operation>` 输出指定操作的参数 schema。复杂、多行或含 shell 特殊字符的输入使用 JSON 文件。

CLI 和 MCP 共用业务函数与参数校验，返回 `ok/result`；CLI 错误返回 `ok:false/error`，退出码 0 表示成功、1 表示业务拒绝、2 表示请求无效。CLI 的长任务由该命令进程持有并等待完成，可使用智能体 exec 会话；MCP 通过任务 ID 查询。数据结果与验收规则共用，交付时序可以不同。


## 测试 Bank 预载

独立测试副本更换 Bank 名称后，核对 `DocumentInfo/Preload` 和 `BankList.xml`。`sc2_bank_preload_rename(project_id, old_name, new_name, source_context_id?)` 为既有预载生成统一事务候选；同一玩家的新旧条目只有在其余属性和内容相同时才去重。通过 `sc2_changes_inspect` 审查后，沿用 `sc2_changes_apply` 和原回滚机制。

该入口仅处理预载元数据；实际 Bank 调用仍通过 GUI 源码修改。依赖、DocumentHeader、其他预载、玩家 Bank 文件和生成脚本保持原状。提交前后分别核对源码调用、预载清单和测试存档名称。普通候选导入对这些受保护组件的限制继续有效。

## 长任务与来源诊断

先查询当前能力及实际后端，再判断能力缺失。Windows MPQ读写使用工具内置、指纹绑定的StormLib子进程后端；格式转换入口沿用 `tools/sc2-archive.py`，无需寻找外部工具箱DLL。

来源解析分别报告本地文件缺失、官方来源身份未验证和战网身份未验证。本地联合引用已解析时，战网提示不代表本地依赖缺失。来源物化缓存在套件数据目录按项目分区；报告、候选和事务备份继续使用项目状态目录，旧记录不自动迁移。

自定义 Components 与 MPQ 使用相同的来源身份判定；存放在客户端安装目录内，不会使自定义模组变成官方组件。归档仍须通过内置后端读取、成员闭包、元数据和 SHA-256 核对。本地 `bnet+file` 成功解析时保留远端身份未验证提示，不据此否定本地闭包；已识别的官方同名组件仍须核对官方身份，损坏归档或缓存继续拒绝。来源规则版本变化会使旧上下文失效，必须重新准备后再提交。

候选准备可传 `background=true` 和稳定 `request_id`，提交可传 `background=true`；同步调用保持兼容。任务状态包含实际阶段、处理对象数、耗时和最近进度时间。CLI继续持有后台任务直至完成，MCP按原任务ID查询；客户端或所属进程退出不等于已提交。

提交响应不确定时，先查询原候选的application及任务owner，核对实际文件指纹。确认原进程退出且未提交后恢复同一候选。已提交重复调用返回原记录；晚到的取消请求不表示已回滚。

准备阶段的引用验证结果绑定完整来源及候选内容、加载上下文和验证实现。提交仍检查结构、权限、编辑器占用和指纹；匹配时复用引用结果，凭证失效时重算或报告冲突。大型未解析引用列表以带哈希的独立报告提供，`unresolved_external`明确标识外置内容。

进度反馈使用阶段变化、处理数量、失败或需处理的事项。无新进度时检查任务状态与中断原因；CPU活动不能证明检查进度，也不能据此报告即将完成。已有写入授权持续有效，例行查询不重新索取确认。

具体项目的运行报告、性能测量与验收记录保存在本机项目资料目录；仓库仅分发通用恢复规则和回归测试。

- [Offline-first map smoke tests](offline-testing.md): `sc2_validate_run_test` builds new scripts and collects run-bound results without the Editor.
