# Galaxy Scripting – Points, Regions & Geometry

## Key References

| Resource | URL |
|---|---|
| Native function reference | https://mapster.talv.space/galaxy/reference |
| Galaxy syntax definition | https://github.com/Talv/vscode-sc2-galaxy/blob/master/syntaxes/galaxy.json |
| **SC2-IngameDevTools (community example)** | https://github.com/abrahamYG/SC2-IngameDevTools/tree/main/DevToolsIngame.SC2Mod/Script |
| SSF codebase (secondary style) | https://github.com/Cristall/SC2-SwarmSpecialForces/tree/main/SwarmSpecialForces.SC2Map/scripts |
| SC2 editor guides | https://s2editor-guides.readthedocs.io |
| SC2Mapster wiki | https://sc2mapster.wiki.gg/ |

---

## Points

A `point` is a 2D (or 3D with height) map coordinate.

### Creating points

```galaxy
point lv_p = Point(16.5, 32.0);                          // x, y
point lv_p3 = libNtve_gf_PointFromXYZ(16.5, 32.0, 4.0); // x, y, z

// Named point from map (placed in editor)
point lv_named = PointFromName("StartLocation1");
```

### Modifying points

```galaxy
// Move a point in place
PointSet(lv_p, 20.0, 40.0);

// Set facing angle on a point
PointSetFacing(lv_p, 90.0);

// Set height
PointSetHeight(lv_p, 2.0);
```

### Reading point components

```galaxy
fixed lv_x = PointGetX(lv_p);
fixed lv_y = PointGetY(lv_p);
fixed lv_facing = PointGetFacing(lv_p);
fixed lv_height = PointGetHeight(lv_p);
```

### Measurements between points

```galaxy
fixed lv_dist  = DistanceBetweenPoints(lv_a, lv_b);
fixed lv_angle = AngleBetweenPoints(lv_a, lv_b);  // degrees, from lv_a toward lv_b
```

### Offsets and movement

```galaxy
// Create new point offset by x/y
point lv_offset = PointWithOffset(lv_origin, lv_dx, lv_dy);

// Move in a direction (polar)
point lv_ahead  = PointWithOffsetPolar(lv_origin, lv_distance, lv_angleDegrees);

// Step from A toward B by a distance
point lv_step   = libNtve_gf_PointOffsetTowardsPoint(lv_a, lv_b, lv_dist);

// Add Z offset (above terrain)
point lv_above  = libNtve_gf_PointWithZOffset(lv_p, 2.5);

// Point at the facing angle of another point
point lv_front  = libNtve_gf_PointFacingAngle(lv_p, lv_range);
```

### Terrain queries at a point

```galaxy
fixed lv_h      = WorldHeight(lv_p);            // terrain height
string lv_tex   = TerrainTexture(lv_p);         // terrain texture id
int    lv_cliff = CliffLevel(lv_p);             // cliff height level (int)
fixed  lv_cliff2 = PointPathingCliffLevel(lv_p); // cliff level (fixed)
bool   lv_pass  = PointPathingPassable(lv_p);   // is ground passable?
bool   lv_conn  = PointPathingIsConnected(lv_a, lv_b); // are pts connected?
int    lv_cost  = PointPathingCost(lv_a, lv_b); // pathing cost
```

---

## Regions

A `region` is an area shape (rectangle, circle, polygon) that can be placed in the editor or created in code.

### Useful predefined regions

```galaxy
region lv_all  = RegionEntireMap();     // the whole map
region lv_play = RegionPlayableMap();   // playable area only
region lv_emp  = RegionEmpty();         // zero-size region
region lv_named = RegionFromName("MySpawnRegion");
```

### Creating regions in code

```galaxy
// Rectangle (from two corners)
region lv_rect = RegionRect(lv_minPt, lv_maxPt);

// Circle
region lv_circle = RegionCircle(lv_center, 8.0);

// Add/subtract regions
RegionAdd(lv_dest, lv_addRegion);
RegionRemove(lv_dest, lv_removeRegion);
```

### Region measurements

```galaxy
point lv_center = RegionGetCenter(lv_region);
point lv_min    = RegionGetBoundsMin(lv_region);
point lv_max    = RegionGetBoundsMax(lv_region);
fixed lv_width  = PointGetX(lv_max) - PointGetX(lv_min);
fixed lv_height = libNtve_gf_HeightOfRegion(lv_region);
```

### Point-in-region tests

```galaxy
bool lv_in = RegionContainsPoint(lv_region, lv_point);
```

### Random point inside a region

```galaxy
point lv_rand = RegionRandomPoint(lv_region);
```

### Region events

```galaxy
// Fire when a unit enters or leaves
TriggerAddEventUnitRegion(myTrigger, null, lv_region, true);   // enter
TriggerAddEventUnitRegion(myTrigger, null, lv_region, false);  // leave

// Inside handler
unit   lv_ent = EventUnit();
region lv_reg = EventUnitRegion();  // which region triggered
```

---

## Pathing

```galaxy
// Does a line cross a cliff edge?
bool lv_cross = CrossCliff(lv_from, lv_to);

// Pathing type constants (returned by PathingType)
c_pathingTypeAny
c_pathingTypeGround
c_pathingTypeAir
c_pathingTypeWalkable
```

---
