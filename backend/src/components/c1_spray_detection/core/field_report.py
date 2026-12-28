"""Estate Manager Field Report (S7-F): measured tea area per field.

For each GIS field boundary:
  registered area   -> from the boundary polygon
  surveyed area     -> drone cells whose centre is inside the field
  coverage %        -> surveyed / registered
  tea / gap area    -> cells whose dominant class is tea / not tea
  foliar product    -> manager's rate (kg/ha, L/ha) x estimated tea area

Decision SUPPORT only: the main (soil) fertilizer dose follows TRI's
Site-Specific Fertiliser Recommendation (soil test + potential yield),
so the report gives the tea area as an input and does not guess a dose.
"""
from dataclasses import dataclass

from shapely import STRtree
from shapely.geometry import mapping, shape
from shapely.ops import unary_union

from src.components.c1_spray_detection.core.plan import area_m2, centroid

SSFR_NOTE = ("Main (soil) fertilizer: dose = TRI Site-Specific Fertiliser Recommendation "
             "(soil test + potential yield). Use the tea area below as the area input.")


@dataclass
class FoliarInput:
    product: str = "Zinc sulphate"
    kg_per_ha: float = 1.5        # TRI example: 1.5 kg in 400 L per ha per application
    water_l_per_ha: float = 400.0
    min_coverage_pct: float = 80.0
    min_gap_m2: float = 8.0       # ignore gaps smaller than this (2 cells)


def _ha(m2: float) -> float:
    return round(m2 / 10_000, 4)


def field_report(cells: list[dict], fields: list[dict], inp: FoliarInput) -> dict:
    """cells: camera map features (dominant_class); fields: GeoJSON field_boundary features."""
    polys = [shape(f["geometry"]) for f in fields]
    tree = STRtree(polys) if polys else None
    members: dict[int, list[dict]] = {i: [] for i in range(len(fields))}
    outside = 0
    for c in cells:
        geom = shape(c["geometry"])
        hits = tree.query(geom.centroid, predicate="intersects") if tree is not None else []
        if len(hits):
            members[int(min(hits))].append(c)
        else:
            outside += 1

    rows = []
    for i, f in enumerate(fields):
        registered = area_m2(f["geometry"])
        mine = members[i]
        tea = [c for c in mine if c["properties"]["dominant_class"] == "tea"]
        gaps = [c for c in mine if c["properties"]["dominant_class"] != "tea"]
        surveyed = sum(area_m2(c["geometry"]) for c in mine)
        tea_m2 = sum(area_m2(c["geometry"]) for c in tea)
        gap_m2 = surveyed - tea_m2
        coverage = 100 * surveyed / registered if registered else 0.0
        tea_pct = 100 * tea_m2 / surveyed if surveyed else 0.0
        enough = coverage >= inp.min_coverage_pct

        # Estimate for the whole field: measured tea % x registered area (only if well covered)
        est_tea_ha = round(tea_pct / 100 * registered / 10_000, 4) if enough else None
        warnings = []
        if not mine:
            warnings.append("Field not flown")
        elif not enough:
            warnings.append(f"Only {coverage:.0f}% of the field was flown "
                            f"(need {inp.min_coverage_pct:g}%): fly again before planning")

        patches = []
        if gaps:
            merged = unary_union([shape(c["geometry"]) for c in gaps])
            parts = getattr(merged, "geoms", [merged])
            for p in parts:
                a = area_m2(mapping(p))
                if a >= inp.min_gap_m2:
                    lon, lat = centroid(mapping(p))
                    patches.append({"area_m2": round(a, 1), "lon": lon, "lat": lat})
            patches.sort(key=lambda g: -g["area_m2"])

        product_kg = round(est_tea_ha * inp.kg_per_ha, 3) if est_tea_ha is not None else None
        rows.append({
            "field": f["properties"].get("name") or f"Field {i + 1}",
            "registered_ha": _ha(registered),
            "surveyed_ha": _ha(surveyed),
            "coverage_pct": round(coverage, 1),
            "tea_ha_measured": _ha(tea_m2),
            "tea_pct": round(tea_pct, 1),
            "gap_ha_measured": _ha(gap_m2),
            "gap_pct": round(100 - tea_pct, 1) if surveyed else 0.0,
            "tea_ha_estimated": est_tea_ha,
            "foliar": {
                "product": inp.product,
                "product_kg": product_kg,
                "water_l": round(est_tea_ha * inp.water_l_per_ha, 1) if est_tea_ha is not None else None,
                "product_kg_if_registered_area": round(registered / 10_000 * inp.kg_per_ha, 3),
                "saved_kg": (round(registered / 10_000 * inp.kg_per_ha - product_kg, 3)
                             if product_kg is not None else None),
            },
            "gap_patches": patches,
            "warnings": warnings,
        })

    report_warnings = []
    if not fields:
        report_warnings.append("No field boundaries imported for this estate: import a "
                               "field_boundary GIS layer first")
    if outside:
        report_warnings.append(f"{outside} cells are outside every field boundary (not counted)")
    return {
        "inputs": {"product": inp.product, "kg_per_ha": inp.kg_per_ha,
                   "water_l_per_ha": inp.water_l_per_ha,
                   "min_coverage_pct": inp.min_coverage_pct},
        "fields": rows,
        "totals": {
            "fields": len(rows),
            "tea_ha_estimated": round(sum(r["tea_ha_estimated"] or 0 for r in rows), 4),
            "product_kg": round(sum(r["foliar"]["product_kg"] or 0 for r in rows), 3),
            "water_l": round(sum(r["foliar"]["water_l"] or 0 for r in rows), 1),
        },
        "main_fertilizer_note": SSFR_NOTE,
        "warnings": report_warnings,
    }