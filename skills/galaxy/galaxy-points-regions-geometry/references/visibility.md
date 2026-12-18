# Galaxy Scripting – Points, Regions & Geometry

## Visibility

```galaxy
// Reveal area for a player (removes FoW)
VisRevealArea(lv_player, lv_region, 0.0, false);

// Explore (permanent reveal without sight)
VisExploreArea(lv_player, lv_region, true, false);

// Check if a point is currently visible
bool lv_vis = VisIsVisibleForPlayer(lv_player, lv_point);

// Enable/disable FoW
VisEnable(lv_player, false);  // disable fog of war for player

// FoW alpha (0 = fully transparent)
VisSetFoWAlpha(0.5);
VisResetFoWAlpha();

// Revealer (persistent vision source at a point)
VisRevealerCreate(lv_player, lv_point, 12.0);
revealer lv_rev = VisRevealerLastCreated();
VisRevealerEnable(lv_rev, true);   // enable/disable without destroying
VisRevealerDestroy(lv_rev);
```

---

## Creep

```galaxy
// Check if Zerg creep is present at a point
bool lv_hasCreep = CreepIsPresent(lv_point);

// Add or remove creep in a radius
CreepModify(lv_point, 5.0, true,  false);  // add creep (spread = false)
CreepModify(lv_point, 5.0, false, false);  // remove creep
```

---

## Minimap Pings

```galaxy
PingCreate(PlayerGroupAll(), lv_point, 5.0, ColorWithAlpha(1.0, 0.0, 0.0, 1.0), "");
ping lv_ping = PingLastCreated();
PingSetDuration(lv_ping, 8.0);
PingDestroy(lv_ping);
PingDestroyAll();
```

---

## Text Tags (Floating World-Space Text)

Display floating text above a map location:

```galaxy
TextTagCreate();
int lv_tag = TextTagLastCreated();

TextTagSetText(lv_tag, StringToText("+50"), 14, false, PlayerGroupAll());
TextTagSetColor(lv_tag, ColorWithAlpha(1.0, 0.9, 0.0, 1.0), PlayerGroupAll());
TextTagSetPosition(lv_tag, lv_point, 1.0, false);
TextTagSetVelocity(lv_tag, 0.0, 45.0, 0.5, false);   // float upward
TextTagSetLifespan(lv_tag, 2.5);                       // disappear after 2.5s
TextTagSetFadeTime(lv_tag, 1.0);                       // fade last 1s
TextTagShow(lv_tag, true, PlayerGroupAll());

// Attach to a unit (floats with the unit)
TextTagAttachToUnit(lv_tag, lv_unit, 1.0, false);
```
