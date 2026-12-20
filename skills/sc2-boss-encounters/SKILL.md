---
name: sc2-boss-encounters
description: Design, analyze, build, or playtest StarCraft II Boss encounters. Use for combining attack mechanics, telegraphs, projectiles and ground impacts, dodge routes, interrupt cleanup, phase transitions, and Boss health bars. 用于 Boss 战设计、技能预警、转阶段机制、Boss 血条绑定与实机测试。
---

# SC2 Boss Encounters

Use the bundled reference notes for design. RWDR, SOTP and campaign paths identify historical source material. Open those components only when the user requests a source recheck and supplies access to the relevant files. For a new encounter, trace timing, Catalog overrides, Actor links and triggers in the selected map and its active dependencies.

## Locate the encounter

On the explicit map, identify its entry (region, objective or cinematic completion), the combat unit or encounter health pool, and its victory and defeat paths. Follow normal and skipped cinematics to the same entry. For a survey, inspect objective and death handlers as well as Boss names and bar calls. Escort targets can use Boss bars, and recurring commanders can have encounter logic without one.

Use [GUI trigger context](../sc2-map-triggers/SKILL.md) for events, conditions, action order and definition IDs. Check `TriggerStrings` for names and generated Galaxy for the actual order and wait semantics. Follow the active dependencies from the map's document info. Trace each key attack from its trigger through its Ability command or direct Effect to the damage, behavior, validators and player-visible Actor events. Record inherited values and map overrides where they change the encounter. Generated Galaxy is read-only evidence.

## Design or implement an attack

- To invent a mechanic or combine parts of several attacks, use [Compose Boss attacks](references/attack-composition.md). Start with the player's decision and specify what the warning, delivery, damage and cancellation share.
- To trace an existing attack or turn a design into GUI, Catalog and Actor objects, use [Boss attacks and telegraphs](references/attack-implementation.md).
- For an encounter built from delayed ground strikes, a locked cone and a timed debuff, use the [frost encounter](references/frost-encounter.md).
- To borrow one mechanic from a campaign, use the [case index by design part](references/attack-composition.md#find-a-campaign-mechanic), or browse campaign case notes directly in [RWDR/SOTP case studies](references/rwdr-sotp-case-studies.md) and [Supreme case studies](references/supreme-case-studies.md). To diagnose something a player saw, start with the [symptom table](references/playtest-acceptance.md#diagnose-what-the-player-saw).

## Build the fight

1. **Start once.** Use one guarded GUI trigger or action for normal and skipped intros. Initialize the Boss reference, difficulty-scaled maximum and starting life, and encounter phase before displaying UI or starting attacks. Store the bar, quest and arena resources that cleanup will need.
2. **Bind the bar to the health source.** For a plain life bar, set its maximum and current value from the unit and refresh on that unit's life-change event. With a bound campaign bar, inspect what the library already refreshes. If shields are shown, account for shield changes and document whether the display is separate or combined. When a morph, replacement or challenge variant changes the unit handle, verify the health source, bars and event references still resolve. Refresh maximum values if they change and hide the bar when the encounter ends.
3. **Schedule attacks in map GUI.** A rotation is sufficient for fixed attack order. Set when an attack may start and whether its orders replace or append. Use the cast's gameplay event to drive the warning and its cleanup. Reuse the same point, direction or unit for warning and impact.
4. **Give each phase one owner.** Use GUI life-change events for prompt thresholds or check life at defined rotation boundaries when attacks should finish first. Commit the phase before starting any action that waits. Cancel the old rotation and explicitly cancel or finish its queued orders and persistent effects. Recheck phase and target validity after waits, before issuing more attacks. For takeoff or landing, issue the morph, wait for its ability-complete event and only then start the next form's rotation. In a mechanic phase with adds or objects, resolve the required targets once each and specify what reopens the damage window. Choose how a hit that crosses multiple thresholds interacts with mandatory mechanic phases.
5. **End once.** Resolve lethal damage or the terminal objective through a guarded end path. If a damage-response behavior defers death, handle the resulting behavior event and complete the scripted kill in the intended order. Stop attacks and phase listeners, remove or transfer ownership of summons and effects, clear the bar and pings, and restore any encounter-specific player or arena state. Bind reward and mission progression to the confirmed outcome and guard against duplicate payouts.

Use the [GUI authoring contract](../../wiki/guides/trigger-author.md) for editable triggers and [catalog XML guidance](../sc2-catalog-xml/SKILL.md) for effective data and XML changes. A map calling mod logic uses an exported GUI action. [Check data coverage](../sc2-catalog-xml/SKILL.md#implementation-choice) for abilities, targeting and persistent effects before planning a rotation. Coordinate remaining encounter logic in GUI. Custom Script is available for [isolated test maps](../sc2-map-triggers/references/gui-first.md#test-maps).

## Encounter worksheet

| Field | Fill in before authoring |
|---|---|
| Entry | Map, arena, Boss unit or pool, start trigger, cinematic-skip path |
| Health bar | Players, source of life and shields, update event, replacement behavior, hide point |
| Phase | Entry and exit conditions, attack rotation, invulnerability, active form, mandatory objectives and threshold policy |
| Attack | Player response, target lock, warning and impact events, area and timing, recovery and cancellation |
| Transition | Previous phase work to stop, morph or objective completion signal, next phase to start |
| Resolution | Victory and defeat conditions, cleanup, reward and progression callbacks |

## Verify

- For isolated attack testing, use [Boss attack playtest and acceptance](references/playtest-acceptance.md). Record launches, impacts and damage separately. Use player-view evidence for cue visibility and frame timing.
- Establish an open, level baseline before checking the same attack on encounter terrain. Use the open baseline for boundary probes, controlled movement and frame comparison.
- Trace normal and skipped entries into the same initialized state. Check that a repeated entry creates one bar and one rotation.
- Walk a hit across multiple thresholds, a form change during an attack wait, and victory or defeat while a telegraph or spawn is pending. Check that old actions cannot fire in the new phase and rewards resolve once.
- Test initial, updated and hidden bar states for life-only and shielded units as applicable. If the unit can be replaced, verify a hit on the replacement updates the intended bar.
- Follow [offline testing](../../wiki/guides/offline-testing.md) for an authored map. Record whether the observed evidence is source inspection, static candidate validation or a packaged game run.
