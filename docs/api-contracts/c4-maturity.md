# Component 4 (Maturity) Output Contract

Status: DRAFT v0.1. Changes need agreement from all members.
Owner: C4. Reviewers: C1 (input), lead (coordinator), C3 (operator package).

## 0. What C4 uses from C1
- Frame decision (C1 contract section 1): `mission_id`, `frame_id`, `position`, `decision`.
- Spray map cells (C1 contract section 3): `cell_id`, `decision`, `tea_fraction`.
C4 only classifies cells/frames that C1 marked SPRAY.
C4 classifies the same centre footprint C1 uses for its tea decision (`roi_frac`),
so the maturity result belongs to the cell under the nozzle.

## 1. Cell prescription (one per C1 SPRAY cell or frame)
Sent to: common/spraying (coordinator), dashboard

```json
{
  "mission_id": "string",
  "cell_id": "r12_c40",
  "frame_id": "string",
  "maturity": "young | medium | mature | unknown",
  "confidence": 0.88,
  "spray_level": "low | normal | high",
  "rate_multiplier": 0.7,
  "needs_review": false,
  "reason": "maturity_rule | low_confidence | unknown_class",
  "rule_version": "v1",
  "model_version": "c4-effnet-b0-v1"
}
```

## 2. Prescription map (one per mapping mission)
Sent to: common/missions, C3 (route and refills), dashboard, operator export
GeoJSON FeatureCollection. Same 2 m x 2 m cells as the C1 spray map,
plus merged zones (neighbouring cells with the same spray level).

```json
{
  "type": "Feature",
  "geometry": {"type": "Polygon", "coordinates": [[[80.7891, 6.9534], [80.7891, 6.9535], [80.7892, 6.9535], [80.7892, 6.9534], [80.7891, 6.9534]]]},
  "properties": {
    "zone_id": "Z07",
    "block_id": "B03",
    "spray_level": "low | normal | high | none",
    "cells": 48,
    "area_m2": 192.0,
    "mean_confidence": 0.84,
    "review_cells": 3,
    "rule_version": "v1"
  }
}
```
`none` = no-spray: C1 not SPRAY, or inside a GIS buffer zone (water, buildings, roads).

## 3. Operator mission package (one per block, before the spray flight)
Sent to: dashboard (Operator Brief page), file export (GeoJSON / KML / shapefile)

```json
{
  "mission_id": "string",
  "block_id": "B03",
  "area_ha": {"low": 0.21, "normal": 0.48, "high": 0.13, "none": 0.06},
  "estimated_litres": 41.6,
  "tank_loads": 3,
  "review_cells": 12,
  "no_spray_zones": 4,
  "rule_version": "v1",
  "rates_validated": false
}
```
`estimated_litres` uses placeholder rates until TRI validates them (`rates_validated: false`).
Tank and refill planning is shared with C3.

## 4. Integration rules
1. C4 never switches the pump. Only C1 SPRAY can lead to ON.
2. C4's spray level only applies where C1 says SPRAY.
3. If C4 fails, times out or returns `needs_review`, the coordinator uses `normal` and logs it.
4. Emergency stop overrides everything.

## 5. Open questions
- C1: can the spray map list the `frame_id`s seen in each cell, so C4 can pick the best image per cell?
- Lead: is a C4 failure logged as an alert or only as an event?
- C3: who owns tank and refill numbers in the operator package?