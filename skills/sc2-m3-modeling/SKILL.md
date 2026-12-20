---
name: sc2-m3-modeling
description: 制作、改造和验收 SC2 的 M3 模型。用于生成新模型、Blender 导出、材质与队伍色匹配、调整炮台挂载、整舰拼装、炮弹没有对准炮口、动画或光束错位、制作动态肖像、排查模型导致闪退。Create, adapt, export, and troubleshoot SC2 M3 models (Blender, materials, team color, turret mounts, muzzle alignment, animations, portrait rigs, crashes).
---

# SC2 模型制作与验收

查模型路径、覆盖来源、相似贴图或预览动画时，按需使用 [sc2-graph](../sc2-graph/SKILL.md)。

先读[项目入口](../sc2-project-entry/SKILL.md)确认当前项目与编辑边界。定位玩家看到的对象和实际镜头。若只是询问差异或原因，先给证据和判断，保留原资源。

| 当前任务 | 按需阅读 |
|---|---|
| 生成新模型、修改网格、骨骼或贴图，匹配原单位质感 | [选材、制作和回读](references/production.md) |
| 调整炮台挂载，解决旋转漂移、炮弹没有对准炮口或特效残留 | [拼装与发射](references/mounts.md)和[Actor 系统](../sc2-actor-system/SKILL.md) |
| 制作动态肖像、攻击与移动抢动作、双治疗光束串位 | [角色动画和肖像](references/character.md)，涉及肖像时结合[单位肖像](../sc2-unit-portrait/SKILL.md) |
| 模型导致闪退、空白、缺图、预览和实机不一致，或准备交付 | [排障与验收](references/acceptance.md) |

## 工作顺序

1. 由 Unit、形态和皮肤查有效 Actor、Model、材质替换、比例与动画包，分别标明本地声明、继承和实际读取来源。历史候选文件同名或外形相似时，以当前引用链确认。优先用现有 [共享工具](../sc2-shared-tools/SKILL.md)。
2. 保存原资源哈希、基准画面与预期变化。在独立目录制作候选，保留源工程、生成参数、依赖和恢复路径。场景副本按工作区临时副本规则管理。
3. 重新读取导出物并实际查看渲染。仅改接线时复用未变的模型证据。按问题选择动画时刻、观察角度和队伍色。将未知项留给相应层级的测试。
4. 物编优先。接入前复查共有父对象和虚拟路径冲突，优先使用专用 ID 与资源路径。按任务范围检查正式引用、打包运行及回滚。修改模型不默认调整单位数值、射程或碰撞。
5. 交付时区分候选、已接入、已部署及有运行证据的范围。用 `python tools/project-paths.py --ui-language zh-CN` 找项目资料，存在 `docs/implementation/m3-model-cases.md` 时按对象查阅。项目截图及专有参数留在项目资料中。
