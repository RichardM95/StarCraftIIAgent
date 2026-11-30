# 项目问题模板

此文件是通用模板，不记录活动问题。需要跨次追踪时按模板写入项目 docs/issues.md，路径用 tools/project-paths.py 查询。

## Issue Template

### ISSUE-001: 问题标题

- **Status:** reported
- **Map / Context:**
- **Reproduction:**
- **Observed:**
- **Expected:**
- **Root Cause:**
- **Fix:**
- **Validation:**
- **Editor Validation:**
- **Runtime Validation:**
- **Resume Checkpoint:**

`Validation` 记录静态检查的对象、命令/范围与结果。`Editor Validation` 从 `Editor accepted` 起必填，记录受影响组件、重载/编译/保存操作及警告结果；`Runtime Validation` 从 `packaged runtime passed` 起必填，记录运行版本/目标、复现操作与实际结果。未执行的阶段留空并保持相应状态，不用计划步骤代替验收证据。

`Resume Checkpoint` 用于需要跨会话的事项。记录待接手的候选或成品、相关成员指纹、已通过场景及证据链接，以及下一项必测和当前阻塞。随进度更新这一行。

例如，候选 A 实测通过训练与待机恢复。随后正式地图的 `UnitData.xml` 改动了训练入口。续作时，候选 A 的记录仍可证明当时的训练结果。先核对待机恢复关联的脚本、对象和依赖指纹，匹配则沿用该场景证据。正式地图的训练入口另行验证。
