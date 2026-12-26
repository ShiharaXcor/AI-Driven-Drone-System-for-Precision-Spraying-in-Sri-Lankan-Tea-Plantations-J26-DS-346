"""Spray plan for the drone operator: how much area, liquid, tank loads and time.

Pure maths (no database), so it is easy to test and to explain in the report.

Units:  rate L/ha  ->  L/m2 = rate / 10 000
        flow needed (L/min) = rate/10 000 * swath (m) * speed (m/s) * 60
        max speed the pump allows (m/s) = (pump L/min / 60) / (rate/10 000 * swath)
"""
import math
from dataclasses import asdict, dataclass

from pyproj import Geod
from shapely.geometry import shape

GEOD = Geod(ellps="WGS84")

# PLACEHOLDERS until the real sprayer is built and TRI gives the application rate.
DEFAULT_SPRAYER = {
    "tank_l": 5.0,           # tank size (litres)
    "swath_m": 2.0,          # width sprayed in one pass (metres)
    "pump_lpm": 1.0,         # pump flow at full power (litres per minute)
    "rate_l_per_ha": 100.0,  # application rate (litres per hectare)
    "speed_ms": 1.0,         # planned flight speed while spraying (m/s)
    "height_m": 3.0,         # planned height above the canopy (m)
    "reserve_pct": 10.0,     # extra liquid for turns, priming, mistakes (%)
}


@dataclass
class SprayerSettings:
    tank_l: float = DEFAULT_SPRAYER["tank_l"]
    swath_m: float = DEFAULT_SPRAYER["swath_m"]
    pump_lpm: float = DEFAULT_SPRAYER["pump_lpm"]
    rate_l_per_ha: float = DEFAULT_SPRAYER["rate_l_per_ha"]
    speed_ms: float = DEFAULT_SPRAYER["speed_ms"]
    height_m: float = DEFAULT_SPRAYER["height_m"]
    reserve_pct: float = DEFAULT_SPRAYER["reserve_pct"]

    @property
    def is_placeholder(self) -> bool:
        return asdict(self) == DEFAULT_SPRAYER


def area_m2(geometry: dict) -> float:
    """True area of a lon/lat polygon in square metres (on the WGS84 ellipsoid)."""
    area, _ = GEOD.geometry_area_perimeter(shape(geometry))
    return abs(area)


def centroid(geometry: dict) -> tuple[float, float]:
    c = shape(geometry).centroid
    return round(c.x, 7), round(c.y, 7)


def make_plan(cells: list[dict], events: list[dict], s: SprayerSettings,
              gis_applied: bool) -> dict:
    """cells: operator-map features (with final_decision); events: safety events GeoJSON features."""
    spray = [c for c in cells if c["properties"]["final_decision"] == "SPRAY"]
    uncertain = [c for c in cells if c["properties"]["final_decision"] == "UNCERTAIN"]
    spray_m2 = sum(area_m2(c["geometry"]) for c in spray)
    total_m2 = sum(area_m2(c["geometry"]) for c in cells)
    spray_ha = spray_m2 / 10_000

    litres = spray_ha * s.rate_l_per_ha
    litres_reserve = litres * (1 + s.reserve_pct / 100)
    tank_loads = math.ceil(litres_reserve / s.tank_l) if litres_reserve > 0 else 0

    l_per_m2 = s.rate_l_per_ha / 10_000
    flow_needed_lpm = l_per_m2 * s.swath_m * s.speed_ms * 60
    max_speed_ms = (s.pump_lpm / 60) / (l_per_m2 * s.swath_m)
    spray_time_min = spray_m2 / (s.swath_m * s.speed_ms) / 60 if spray_m2 else 0.0

    warnings = []
    if s.is_placeholder:
        warnings.append("PLACEHOLDER sprayer settings: replace with the real tank, swath, pump and TRI rate")
    if s.speed_ms > max_speed_ms:
        warnings.append(f"Speed {s.speed_ms:g} m/s is too fast for the pump: it can only give "
                        f"{s.rate_l_per_ha:g} L/ha up to {max_speed_ms:.2f} m/s")
    if not gis_applied:
        warnings.append("No GIS layers for this estate: field boundary and buffers were NOT applied")
    if uncertain:
        warnings.append(f"{len(uncertain)} UNCERTAIN cells: check them by eye before spraying")
    if events:
        warnings.append(f"{len(events)} people/animals were seen during the survey: "
                        "check the area is clear before the spray flight")

    return {
        "settings": {**asdict(s), "is_placeholder": s.is_placeholder},
        "area": {
            "surveyed_m2": round(total_m2, 1),
            "spray_m2": round(spray_m2, 1),
            "spray_ha": round(spray_ha, 4),
            "spray_pct_of_surveyed": round(100 * spray_m2 / total_m2, 1) if total_m2 else 0.0,
        },
        "liquid": {
            "needed_l": round(litres, 2),
            "with_reserve_l": round(litres_reserve, 2),
            "tank_loads": tank_loads,
            "refills": max(tank_loads - 1, 0),
            "saved_vs_blanket_l": round((total_m2 - spray_m2) / 10_000 * s.rate_l_per_ha, 2),
        },
        "flight": {
            "flow_needed_lpm": round(flow_needed_lpm, 3),
            "max_speed_ms": round(max_speed_ms, 2),
            "speed_ok": s.speed_ms <= max_speed_ms,
            "spray_time_min": round(spray_time_min, 1),
        },
        "uncertain_cells": [{"cell_id": c["properties"]["cell_id"],
                             "lon": centroid(c["geometry"])[0], "lat": centroid(c["geometry"])[1]}
                            for c in uncertain],
        "safety_events": [{"kind": e["properties"]["kind"], "label": e["properties"]["label"],
                           "lon": e["geometry"]["coordinates"][0], "lat": e["geometry"]["coordinates"][1],
                           "t": e["properties"]["t"]} for e in events],
        "warnings": warnings,
    }