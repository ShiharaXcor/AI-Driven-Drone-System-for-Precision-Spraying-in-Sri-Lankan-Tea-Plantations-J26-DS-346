# Component 1 (Spray Detection) Output Contract

Status: DRAFT v0.1. Changes need agreement from all members.

## 1. Spray decision (one per analysed frame)
Sent to: common/spraying (coordinator), dashboard

```json
{
  "mission_id": "string",
  "frame_id": "string",
  "timestamp": "2026-12-05T10:15:30.000Z",
  "position": {"lat": 6.9534, "lon": 80.7891, "rel_alt_m": 10.2},
  "decision": "SPRAY | NO_SPRAY | UNCERTAIN",
  "reason": "tea_confident | person_detected | animal_detected | non_tea_surface | low_confidence | poor_image | shadow_uncertain",
  "confidences": {"tea": 0.91, "person": 0.05, "animal": 0.00, "anomaly": 0.08},
  "shadow_ratio": 0.34,
  "source": "video | simulation | live"
}
```

## 2. Safety event (person or animal seen)
Sent to: common/alerts, dashboard

```json
{
  "mission_id": "string",
  "timestamp": "ISO 8601",
  "type": "person | animal",
  "label": "dog",
  "confidence": 0.87,
  "position": {"lat": 6.9534, "lon": 80.7891}
}
```
People and animals are events, not permanent no-spray zones.

## 3. Spray map (one per mapping mission)
Sent to: common/missions, C3 (route), C4 (prescription), dashboard
GeoJSON FeatureCollection of 2 m x 2 m cells:

```json
{
  "type": "Feature",
  "geometry": {"type": "Polygon", "coordinates": [[[80.7891, 6.9534], [80.7891, 6.9535], [80.7892, 6.9535], [80.7892, 6.9534], [80.7891, 6.9534]]]},
  "properties": {
    "cell_id": "r12_c40",
    "decision": "SPRAY | NO_SPRAY | UNCERTAIN",
    "dominant_class": "tea | bare_soil | road | water | ...",
    "tea_fraction": 0.82,
    "observations": 7
  }
}
```

## 4. Integration rules
1. If C1 says NO_SPRAY or UNCERTAIN, the pump stays OFF, whatever other components say.
2. Emergency stop overrides everything.
3. C4's spray rate only applies where C1 says SPRAY.