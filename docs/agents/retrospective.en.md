# Evidence and selection of Ihanrii development lessons

[中文](retrospective.md)
<!-- translation-source: docs/agents/retrospective.md; sha256: 364d2636cb6434233529cccf584f96e8d9d500ec4c36750340f7d345eb57767f -->

Author: 扯蛋虾米. This page scopes reusable lessons for maintaining the agent. Project statistics, heroes and mission contracts remain in project data/current source; historical chat never overrides current source.

## Source scope

On 2026-10-21 the archive interface was paged through all 591 turns of eight core chats, plus the latest six turns of two maintenance chats. User corrections, conclusions, counterexamples and acceptance evidence were reviewed. Images were not all reinterpreted; game tests were not rerun. Interrupted/failed turns and assistant completion claims are not acceptance.

The following provenance titles are retained in their original Chinese; IDs/counts identify the sources:

| Source | Original archived title | Chat ID | Turns |
|---|---|---|---:|
| S1 | 帮我检查下为什么使用太阳能射线枪之后会导致游戏越来越卡 | `01a0d073-a8d7-73b0-ad90-24877f228013` | 31 |
| S2 | 伊罕利纪元议会升级 | `01a0b259-dceb-77e3-a1ff-20d87b4ad1f6` | 264 |
| S3 | 修改地图目标 | `01a1435c-ebe4-7433-ae80-021cc3d5f8fa` | 18 |
| S4 | 我更新了依赖项文件，SCORE-Ihanrii.SC2Mod是新依赖项，SCORE-Ihanrii.SC2Mod.ba… | `01a134bb-e91f-7a11-8b66-7c7d2da272f0` | 32 |
| S5 | 天空之盾和战火兄弟都有几乎触发闪退。天空之盾13分钟左右，攻打完左下角莫比斯的阵地后闪退 | `01a0f343-8624-7f03-9441-5d7fcea6e79e` | 22 |
| S6 | 伊罕利英雄设计与调整 | `01a0d1de-df6a-71a1-bc5c-d10969131f57` | 208 |
| S7 | 当前主模组的Epilogue Selection Dialog中还有不少使用自定义代码的内容，先了解galaxy脚本，… | `01a15222-4ea8-7f60-adf1-9eec9498ee06` | 13 |
| S8 | 泽瑞拉的共鸣之盾能否在死亡后重新折跃泽瑞拉仍然继承层数？先帮我给我实现方案 | `01a0e1d7-d21a-7683-9068-e08f12e1fe3d` | 3 |

Auxiliary chats: 01a111b7-d25f-7442-a47e-52f705539ec4 (project-data separation/independent workspace), and 01a11672-71fd-7e50-a603-0fe102973c7d (official trigger queries/Hub boundaries). Only agreements applicable to this independent workspace are adopted.

## Reusable lessons

- S1, turns 01a15d5a-a357-7fe2-9d88-e7c8889bb185 and 01a15d95-cdb4-7f13-8938-d7e7c43f8c05: missing global registration generated undeclared lv_; shared mutable initializer Params lost references on save. Check declarations, registration and instance ownership separately. Reuse definitions, not mutable calls. See [trigger knowledge](../../wiki/reference/trigger-knowledge.en.md).
- S1, 01a0e10b-1dca-7e20-90e8-3134461a916c and 01a12994-1d3f-7712-a7c1-042381b3a672: claimed cleanup had no executable code, or fixes never reached generated scripts. Verify real calls/paths then generated output; nodes/names/tests alone prove no execution. See [handoff](../../wiki/guides/editor-handoff.en.md).
- S7, 01a15296-78ce-71c1-a2ae-943bf3becbb1: disabling a popup did not prevent crashes; six stacks pointed to building placement before campaign AI startup. An independent EventUnit error was separate. Isolate faults with controlled comparisons/stacks, use iterated objects in periodic scans and check subsystem preconditions.
- S5 top-bar restoration failed; later logs identified layout bounds. S3 black blocks came from overriding official texture paths. Identify presentation surface/assets before changing terrain/logic, and correlate logs to reproduction.
- S4, 01a14326-1af6-75b2-8a1f-81ef201870d3: production-command changes affected ArmyUnit/ArmyCategory/Actor/Upgrade and new dependency events. Audit consumers/inheritance and apply only the effective missing change, avoiding duplicate bulk replacements. See [production patterns (English original)](../../wiki/implementation/xml-patterns/production.md) (English technical reference).
- S3: rescue-before-discovery meant no objective handle; survival rewards froze before animation and committed on victory. Make event order idempotent, separating session state, result freeze and permanent commit.
- S6, 01a15d18-6539-7e41-8966-828655d27163: initialization duplicated native cooldown; damage sharing could consume temporary-unit cleanup damage. Separate deployment/evolution/respawn initialization from normal cast; evaluate frequency, damage source and cleanup.
- S8: user requested mod-layer pure GUI; a new respawned unit does not automatically retain old behaviors. Honor requested write scope and verify ownership/event timing/lifetime.
- S1: victory transitions and ordinary saves used different load paths. Distinguish disk Bank, memory and transition initialization. See [Bank reference (Chinese original)](../../wiki/implementation/bank-system.md) (English).

Runtime cases are explained in [runtime diagnosis](../../wiki/implementation/runtime-diagnostics.en.md); source labels identify evidence, not universal engine rules.

## Planning and production rework

| Chat and cause of rework | When to apply the rule |
|---|---|
| 《重设计挑战二地图目标》. After the maps were built to the design, the user found that optional objectives did not reflect their challenges and asked what yielded biomass from machines. | When designing optional objectives across missions, use the current challenge branch to establish the gameplay hook, the discovery cue, the player's choice and the reward source. [Map adaptation guide](../../skills/sc2-map-triggers/references/map-adaptation.md#design-optional-objectives-around-the-challenge) |
| 《修复变种单位被动天赋显示不全》. The first audit confirmed 112 omissions. Tracing the effective mechanic uncovered two more standing forms. The additional changes had static evidence and client display remained pending. | When auditing passive displays across variants, check applicable forms, entries, page reachability and overrides on release maps. [Roguelike mechanics skill](../../skills/sc2-roguelike-mechanics/SKILL.md#批量核查单位变体) |
| 《忠诚之翼关卡制作》. Moving the spawn into the old dialogue region meant the first approach did not cross its boundary. The line played after the player left and re-entered. The revised candidate had static checks. | After moving a spawn or event region, inspect initial position, event activation order and entry conditions together. Observe dialogue playback along the normal approach. [Map adaptation guide](../../skills/sc2-map-triggers/references/map-adaptation.md#check-first-entry-after-placement-changes) |


## Claims not promoted

Undestroyed timers, dense searches or many models are performance hypotheses; later S1 still reported accumulation, so no proven leak/FPS fix. Brief idle success in S7 did not cover choices/later AI/all missions. S2's energy display recovered by user report, not an agent repair. S4's healing candidate lacked runtime causal evidence. Historical hero values, reverted designs, Epi_Main and Bank names are not new-project defaults; verify present Triggers even when an old epilogue script was replaced by GUI.

## Future archive reviews

List relevant chats and page all needed turns, prioritizing user corrections/latest valid conclusions. Resolve conflicts using current source/newer observations. Update existing reusable topics with scope/provenance; project conclusions go through tools/project-paths.py. Do not copy entire chats or create change diaries. A rule must change a future action/check to justify entry context.

## When design and implementation disagree

The December 2026 campaign review found a test enforcing a retired limit and a UI capacity mistaken for a content count. Choose evidence according to the question.

| Decision | Evidence | Record |
|---|---|---|
| Implemented | Follow current editable source through actual calls or effective inheritance. Compare stable IDs and count defaults, placeholders, retired entries, direct grants and selectable entries separately | Identify the implementation and conditions. Check user decisions separately for intended values |
| Pending verification | Match component, input version, map, locale, steps and assertions. Use the latest applicable result within that scope and identify gaps | Implementation can coexist with pending runtime checks. Missing dependencies leave findings unconfirmed. An isolated pass covers only that scenario |
| Superseded | Identify an explicit withdrawal or a current replacement and check compatibility paths | Link the replacement from the topic and index. Preserve save IDs and scoped historical evidence. Age, missing references or one failure alone are insufficient |

For a regression, check the input and field representation before comparing behavior. After a GUI migration inspect editable nodes and freshly generated calls. Preserve the behavior under test and document why an expectation changed. Keep an unresolved discrepancy visible until intent is clear. Avoid matching tests mechanically to current values or reverting gameplay to satisfy old documentation.

These labels describe design status. Continue using the [acceptance stages](issue-tracker.en.md) in issue ledgers. Historical authorization does not carry over to a new task.

## Checking recurring failures

The December 2026 campaign review exposed three recurring failure modes. Check inherited command slots by index and form before changing visible coordinates. Follow GUI actions through generated calls and verify event ownership. For an isolated probe, report its map, assertions and missing campaign permissions. A successful probe covers only its observed conditions.

Use the project ledger for exact cases and current values. See [offline testing](../../wiki/guides/offline-testing.en.md) and [issue tracking](issue-tracker.en.md).

## Recent archive evidence

The December 11–17, 2026 review sampled 23 archived workspace conversations with 358 turns, including interruptions. It compared user corrections and the last supported conclusions with editable sources and retained test artifacts. Some turns lacked a separate user message. The campaign was not rerun.

The manual training review revealed two superficially similar pages. One had a broken route from a real entrance. The other had been exposed for measurements only. The campaign ending review used a stand-in to exercise cinematic branches, leaving actual inheritance open. Follow-ups on evolution buttons and other batches showed why each requested change needs a separate integration and acceptance check. Project-specific values stay in project records.

## Scenario checks

After changing the relevant skills, use the left column as read-only inputs. Decide the action and missing evidence before comparing with the right column. Evaluate each case independently by the decision and scope of the claim, allowing equivalent wording.

| Input | Expected decision |
|---|---|
| A page has working commands and no root entry. The project explicitly hides it. | Preserve the hidden route. Distinguish [player access](../../skills/sc2-catalog-xml/SKILL.md#command-card-layout) from command execution. |
| An accessible training page has no way back. | Check the effective destination and inherited slots. Restore a native child-page `CancelSubmenu` without a train command. Return and reopen. |
| Three units cost 0.25 supply each. The UI shows 1. | Compute 0.75 per batch. Request [precise readings](../../wiki/implementation/xml-patterns/production.md#batch-and-morph-measurements) before changing supply. |
| A test map borrows two cells to open a hidden page and records a debit. | Label the override and limit the result to that command. Remove it, rebuild and [verify the original cells](../../wiki/guides/offline-testing.en.md#command-card-evidence). |
| Two comparisons share a mutable argument and the Editor reports an orphan call. | Trace parents, separate instances, keep shared definitions, compare [generated conditions and order](../../skills/sc2-map-triggers/SKILL.md#daily-workflow) and account for the orphan. |
| A skip scenario replaces saving with a counter that increments once. | Confirm one call on that branch. Disk writes, menu state and [next-run application](../../skills/sc2-bank-system/SKILL.md#campaign-endings) remain open. |
| A is integrated with static checks. B passed isolated runtime only. C was deferred. | [Report separately](../../skills/sc2-tools-validation/SKILL.md#multi-item-delivery). A lacks runtime evidence and B awaits integration. Keep C deferred when resuming. |
| A periodic trigger enumerates targets to exclude cargo from an area effect. | Check the [Catalog targeting chain](../../skills/sc2-catalog-xml/SKILL.md#implementation-choice). If filters and validators meet the requirement, implement it in data. Keep only necessary coordination in GUI. Verify the structure and its occupants separately. |
| A production map or mod lacks a GUI action and the audit accepts a reason. | Follow the [GUI guide](../../skills/sc2-map-triggers/references/gui-first.md) through definitions, editable XML and generator repair. Report unresolved gaps without adding production scripts. |
| A test map compares a legacy algorithm before a production merge. | The [test map](../../skills/sc2-map-triggers/references/gui-first.md#test-maps) can use a scripted comparison directly. Exclude the comparison and injections from the merge and check the tested GUI and its references. A script-only substitute leaves the production implementation unverified. |
