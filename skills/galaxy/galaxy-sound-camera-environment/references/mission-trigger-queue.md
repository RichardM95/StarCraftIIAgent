# Galaxy Scripting – Sound, Camera & Environment

## Mission Trigger Queue

The trigger queue serializes long-running cinematic/narrative sequences so they don't overlap.

```galaxy
// Enter / exit the queue (wraps around a cinematic trigger body)
TriggerQueueEnter();
// ... all the cinematic steps ...
TriggerQueueExit();

// Pause / resume queue (blocks next trigger from starting)
TriggerQueuePause(true);
TriggerQueuePause(false);

// Discard pending queue items
TriggerQueueClear(c_triggerQueueRemove);

// Check if the queue is empty (no pending triggers)
bool lv_done = TriggerQueueIsEmpty();
```

---

## Environment – Skybox / Background

```galaxy
// Set the skybox (background) for all players
GameSetBackground(c_backgroundFixed, "ShakurasSkyBox", 100.0);
// (mode, name, weight)

// Clear the skybox (restore default)
GameSetBackground(c_backgroundFixed, null, 100.0);

// Time of day (affects lighting/shadows)
GameTimeOfDaySet("08:00:00");
GameTimeOfDayPause(true);   // freeze time of day
GameTimeOfDayPause(false);  // unfreeze
```

---

## Video Recording (Briefings)

Used for in-engine cutscene recording passed directly to a video player (campaign briefings):

```galaxy
// Start recording a named video clip
MovieStartRecording("BriefingVideo");

// ... play the scene ...

// Stop recording
MovieStopRecording();
```

---

## Campaign Mission Completion

```galaxy
// Run the standard mission victory cinematic + score screen
libCamp_gf_RunMissionVictorySequence(lv_trigger);
```
