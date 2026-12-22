# 项目资料与运行数据

[English](project-data.en.md)

## 临时副本

用 `python tools/runtime-storage.py <命令> --ui-language zh-CN` 管理可重建的临时内容。

- `start "天赋调整" --purpose development` 默认选用当前项目，可传 `--source <Components目录>`。返回任务 `id` 和 `path`，按项目、用途、日期、序号、名称分组。用途还可选 `validation`、`offline-test`、`diagnostics`。同一任务内的副本共用父目录，工具状态放在该任务的 `_state` 下。
- 交付、恢复资料和正式源码留在任务目录之外。需要长期保留时执行 `pin <id>`，取消用 `unpin <id>`。确认所有使用者退出后执行 `finish <id>`，失败或中断后用 `finish <id> --failed`。未结束的任务不会自动删除。
- 固定时建议使用 `pin <id> --reason "保留界面验证基线" --reference "外部验收记录"`。可重复传入 `--reference`。省略原因时记录手动固定和任务用途，旧记录无原因时显示 `legacy_unknown`。实际访问、心跳、完成、正式库恢复及导出记录时间，访问路径与人工声明分开保存。同路径访问可合并 5 分钟内的重复记录。
- `pin-review` 只读复核当前项目，返回固定任务与固定归档、最近使用证据、文件活动、引用、阻塞及错误。扫描范围为当前路由、项目配置、工作区/项目/运行目录根部及运行目录下一级的入口脚本，外部工具或动态拼接路径需另行核查。每周首次触发任务维护时复核并缓存在 `.runtime/.storage/pin-reviews`。连续 30 天无活动且未新固定的条目进入复核，时间以 Unix 秒计。扫描失败、原因不明、存在引用或未决探针时保留，复核本身不解除固定或删除内容。
- `archive-pin <key> --reason "回滚基线"` 固定正式库中的单份归档。迁移时须同时保留工作区同级 `<工作区名>-data/archive-pins/` 下的管理记录。确认全部使用者退出并逐条核销引用后，才可用 `unpin <id>` 或 `archive-unpin <key>` 解除本地固定。快照内原有固定不能通过此命令撤销。解除后再次访问任务或从正式库恢复归档会重新固定。清理仍需通过原有保留规则及备份校验。
- `list` 查看登记记录，`usage --inventory` 只读统计历史目录及来源。总量按文件逻辑大小计算，跳过链接，部分无法访问的目录列入 `incomplete`。历史分类仅供人工复查。使用 `cleanup --dry-run` 预览，`cleanup --apply` 重新核对并回收符合条件的登记目录。
- 清理结果的 `projected_bytes` 统计所有保留记录的登记大小，含跳过项。用 `usage` 的 `managed.projects` 查看实测逻辑大小 `measured_bytes` 和超额状态 `measured_over_limit`。若 `measurement_incomplete` 为真且已知大小未超额，状态为 `null`。实测值参与配额判断，受保护任务仍不可自动清理。
- 开始和结束任务时按项目自动回收，每种用途保留最近 3 次成功结果，超过 32 GiB 时优先清理旧结果，各用途至少留最近一次。失败保留 7 天，成功的集成测试夹具立即释放。被固定、仍在使用、发生变化、含恢复文件或无法确认归属的目录受保护。超限查看 `projects` 和 `skipped`。
- 任务开始、结束及清理时按项目检查占用。查看 `cleanup.projects`（清理命令直接看 `projects`）的 `quota_bytes`、`pressure` 和 `excess_bytes`。达到 80% 提醒，超过配额优先回收可清理结果。若 `quota_incomplete` 为真，先用 `usage --inventory` 排查。保护项可能使占用持续超限。
- `list` 和 `usage` 的 `idle_review` 列出至少连续 7 天没有心跳或目录内容变化的未固定活动任务，仅供复核。长时间只读使用时执行 `heartbeat <id>` 续期。核查进程、脚本引用和恢复需要，无法确认时保留或固定。
- `archive <id>` 预览，加 `--apply` 归档。新归档位于工作区同级的 `<工作区名>-data/archives/<项目名>/`。每个快照都有完整清单。按文件 SHA-256 复用 `blobs/` 下已验证的压缩内容，只有新内容需要写入。改名、移动或上一版删除的文件不影响其他快照。保留 `idle/` 的校验记录和 `objects/` 的清单。单独复制清单 ZIP 无法恢复文件，请用 `archive-export`。
- `archive-compact <新库目录>` 将已有归档转为独立的文件级去重库，需预留重建空间。完成校验后才发布新目录，不覆盖或切换原库。用 `archives --library <新库目录> --verify` 检查，`restore <key> <新目录> --library <新库目录>` 恢复。新旧库并存会增加磁盘占用。比较 `before_bytes` 和 `after_bytes` 时按逻辑文件大小计算。
- 正式库默认在项目归档根目录。迁移后，若存在直接子目录 `active-files-v1/`，读写统一使用该库。其 `library.json` 必须匹配项目目录名和 `files-v1` 格式，标记无效时停止访问。旧 ZIP、独立备份及其占用另行保留和统计。切换前逐份恢复并验证独立备份。回滚前先核对新增快照，补齐并校验原库，再在存储锁内将新库完整移出项目归档根目录。不要单独删除标记文件。
- `archives` 列出当前项目的归档键 `key`、占用和未识别 ZIP。`archives --verify` 校验压缩包及内容，旧 Zstandard 归档需支持该格式的 Python 3.14 以上版本。归档独立配额为每项目 16 GiB，达到 80% 预警。含清单和未识别文件，按文件大小统计，共享文件只计一次。任务维护和 `usage` 返回 `archive_usage`。新增归档超限时停止写入并保留任务。
- `restore <key> <新目录>` 校验后恢复到项目、运行区和归档库以外的新目录，不覆盖已有文件，不注册或运行。新格式恢复文件内容及空目录，时间戳不作为去重依据。用 `archive-export <key> <新备份目录>` 导出完整备份，建议选择其他磁盘。可用 `restore <key> <新目录> --backup <备份目录>` 独立恢复。
- `archive-cleanup <key> --dry-run` 预览单份归档回收。确认已停用、无外部引用、备份可恢复后使用 `archive-cleanup <key> --backup <备份目录> --confirm-unused --apply`。保留登记中、固定、原件仍在、校验不全或归属不明的内容。共享清单和文件对象仅在最后一条引用移出时释放。
- `retire <id>` 重新核验归档。仅确认所有使用者退出且无外部引用后执行 `retire <id> --apply --confirm-inactive`。活动恢复、固定、占用、探针未结束或核验失败均阻止回收。自动清理保留未确认停用的任务和所有归档。
- 使用 `sc2.py` 传入登记任务路径、打开任务内项目或经 MCP 访问项目时自动续期。5 分钟内合并重复心跳，重新使用已确认停用的任务立即撤销确认。列出项目不续期。编辑器和外部程序长期只读时请固定任务或手动续期。
- 任务开始、结束和 `cleanup --apply` 会在常规回收后检查长期停用任务，每项目每次最多处理一个。占用仍达 80% 时优先归档长期无活动的副本，未确认停用的保留原件。用 `cleanup --dry-run` 查看 `automatic` 计划，执行后核对 `archives`、`removed` 和 `skipped`。
- 正常交付仍用 `finish`。需要延后归档回收时，核对没有读写者、外部引用或恢复需求后，改用 `release <id> --confirm-inactive` 登记当前快照。距上次活动满 7 天后，下一次维护优先自动归档、验证并回收该快照，无需等到配额告警。续期、固定或取消固定会撤销确认。内容变化、核验不全或空间不足时保留原件。
- 普通离线打包校验后释放组装目录，运行探针保留到最终状态，以支持稍后启动。带运行标记的构建不复用。旧项目 ID 与历史产物路径保持有效。

套件保存通用规则、工具、技能和参考；项目事实跟随项目资料目录，运行文件集中到 runtime/。

## 定位与初始化

运行 `python tools/project-paths.py` 只读取得资料、文档、账本、索引、报告与临时目录；不会创建它们。没有活动项目时项目路径为 null，参考索引使用套件旁 `<套件目录名>-data/reference/`。

`python tools/init-project.py "<主.SC2Mod>"` 默认记录主模组旁 `<模组名>.agent`。可用 `--project-data-dir "<目录>"` 指定其他位置；project.data_dir 的相对值以套件根目录解析，同盘优先保存相对路径。初始化只写本机配置，不建立资料空目录。

同一项目重新初始化保留明确的数据路径，切换项目重新推导；编辑副本保持所选主项目的数据归属。数据目录必须位于套件和 SC2Mod/SC2Map Components 之外。无效配置或写入失败直接报告，不回退套件 wiki/。

## 保存范围

| 内容 | 项目资料目录内位置 | 创建条件 |
|---|---|---|
| 项目设计 | docs/design/ | 有需持久保存的设计事实 |
| 机制约定 | docs/implementation/ | 有项目专属实现契约 |
| 设计来源 | docs/sources.md | 摄入项目设计材料 |
| 跨次问题 | docs/issues.md | 问题需要跨次跟踪 |
| 索引 | runtime/catalog/ | 实际构建时 |
| 游戏日志报告 | runtime/reports/bugreport.txt | 用户要求提取时 |
| 临时调查文件 | runtime/tmp/ | 需要文件暂存时 |

问题模板见 [模板](../../wiki/implementation/bug-reports/latest.md)。不为每次小修改新建账本或日志；主题直接描述当前约定，Git 与对话保留修改过程。项目文档可加入项目版本管理，runtime/ 不进入版本库。

默认构建/报告工具首次实际建立资料目录时排他创建仅含 runtime/ 的 .gitignore，已有文件保持原样。智能体首次保存项目文档也应沿用这一约定；若已有忽略文件未忽略 runtime/，提示用户或在授权范围内补充，不覆盖其规则。

Catalog 构建与查询共用默认路径，--out、--db、--graph 继续允许显式位置。临时检查其他主组件时其默认索引归属于该组件旁，查询使用显式索引位置。旧套件索引原地保留，可显式指定历史调查；首次需要新默认索引时重建。

`audit-issue-lifecycle.py --ledger "<文件>"` 检查明确账本；未指定时检查活动项目账本，尚未建立则显示 SKIP。显式缺失文件是错误。纯 docs scope 只检查套件文档/技能，mod 或完整检查包含项目账本审计。

历史备份、旧报告与旧索引不自动移动或删除；部署恢复文件继续遵循原工具位置约定。没有项目归属证据的资料保留，等待明确范围后处理。

## 本地缓存复核

将 \`python tools/runtime-storage.py audit\` 的 JSON 输出以 UTF-8 保存。用 \`cleanup --manifest FILE --dry-run\` 预览，改用 \`--apply\` 复核后只清除 tools 或 skills 下有源码、超过一天且未变化的字节码。历史目录与受管任务分别统计。不同测试地图中的纹理即使哈希相同也不能单独删除。
