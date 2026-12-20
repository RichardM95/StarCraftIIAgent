---
name: sc2-editor-handoff
description: StarCraft II native Editor handoff. Use when the user requests opening the Editor, when a native Components save is required, or when acceptance depends on an operation observed in the Editor. 用于打开星际 2 原生编辑器、保存 Components 与执行编辑器验收交接。
---

# SC2 Editor Handoff

For a native Editor step, follow the relevant sections of the [handoff checklist](../../wiki/guides/editor-handoff.md). Open the explicit target and record the action and observed result. For validation route selection, use [sc2-tools-validation](../sc2-tools-validation/SKILL.md).

Discover `agent-desktop` using the repository guide and read the installed CLI help. If it is unavailable or cannot perform the step, use the host-provided `computer-use` when available and reacquire the same authorized Editor window and document. Report the exact manual step and path when there is no usable controller. Use the checklist for launch preflight, controller handoff and user handoff.

## Evidence and status

The [feedback workflow](../../wiki/implementation/testing-feedback-workflow.md) owns lifecycle gates and evidence fields. Static checks cannot establish Editor or runtime acceptance. Keep unresolved symptoms separate from candidate-patch validation; record durable defects in the selected project's ledger using the [issue rules](../../docs/agents/issue-tracker.md).

## Source protection

- Edit the configured source and respect `in_place` versus `workspace_copy`. Only deploy a copy after checking the dry-run destination.
- Close affected Editor documents before external edits and retain a backup. Reuse the user's closure confirmation while it remains valid.
- When a native save or Editor acceptance is required, reload, compile and save Components in the Editor using verified GUI control. The Editor writes official Galaxy during native saves. The offline generator writes independent build and package artifacts. In either route, treat generated `Lib*.galaxy` and `MapScript.galaxy` as read-only evidence.
- Before interpreting a retest, follow [source-to-runtime verification](../../wiki/guides/editor-handoff.md#源码到运行时的核对): verify the generated actions, variable declarations, event registration and initialization order.
- Never open Blizzard maps with the project mod active as an external override. Verify the map's actual dependencies.
- After an Editor save, audit string anchors for the explicit target/locale; use `--fill` only for the intended restoration and review its diff.

For terrain, map expansion, scene composition and bridge/tunnel connections, [sc2-terrain-editing](../sc2-terrain-editing/SKILL.md) owns the explicit map target, supported operations, controlled experiments and scoped Editor/runtime evidence. Follow its evidence procedure before restoring anchors; folder persistence or compilation does not establish appearance, passage or mission acceptance. Cinematics require an actual Editor workflow.
