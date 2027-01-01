"""Import GIS layers and combine them with a spray map.

All geometry maths happens in Python (shapely + pyproj), in UTM metres, so
buffers are real metres and the logic works with any database.
"""
from dataclasses import dataclass

import numpy as np
import shapely
from geoalchemy2.shape import from_shape, to_shape
from pyproj import Transformer
from shapely import STRtree
from shapely.geometry import shape
from shapely.ops import unary_union

from src.components.c1_spray_detection.gis.models import DEFAULT_BUFFERS_M, GIS_LAYERS, GisFeature

# Layers that BLOCK spraying (with their buffer). field_boundary works the other way.
BLOCKING_LAYERS = ("water", "building", "road", "no_spray", "other")


def _project(geom, tr: Transformer):
    """Reproject a shapely geometry with pyproj (vectorised, shapely 2.x way)."""
    return shapely.transform(geom, lambda xy: np.column_stack(tr.transform(xy[:, 0], xy[:, 1])))


def utm_epsg(lon: float, lat: float) -> int:
    return (32600 if lat >= 0 else 32700) + int((lon + 180) // 6) + 1


def parse_geojson(data: dict, layer: str | None, default_source: str | None) -> list[dict]:
    """GeoJSON FeatureCollection -> list of feature dicts ready to store.
    Each feature's layer comes from the `layer` argument, or its own
    properties["layer"]. Raises ValueError with a clear message on bad input."""
    if data.get("type") != "FeatureCollection":
        raise ValueError("File must be a GeoJSON FeatureCollection")
    out = []
    for i, feature in enumerate(data.get("features", [])):
        props = feature.get("properties") or {}
        feature_layer = layer or props.get("layer")
        if feature_layer not in GIS_LAYERS:
            raise ValueError(f"Feature {i}: layer must be one of {GIS_LAYERS}, got {feature_layer!r}")
        try:
            geom = shape(feature["geometry"])
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"Feature {i}: invalid geometry ({exc})") from exc
        if geom.is_empty or not geom.is_valid:
            raise ValueError(f"Feature {i}: empty or invalid geometry")
        if feature_layer == "field_boundary" and geom.geom_type not in ("Polygon", "MultiPolygon"):
            raise ValueError(f"Feature {i}: a field_boundary must be a Polygon, got {geom.geom_type}")
        buffer_m = props.get("buffer_m", DEFAULT_BUFFERS_M[feature_layer])
        out.append({"layer": feature_layer, "name": props.get("name"),
                    "buffer_m": float(buffer_m), "source": props.get("source", default_source),
                    "geom": geom})
    if not out:
        raise ValueError("No features found in the file")
    return out


def to_rows(estate_id: int, parsed: list[dict]) -> list[GisFeature]:
    return [GisFeature(estate_id=estate_id, layer=p["layer"], name=p["name"],
                       buffer_m=p["buffer_m"], source=p["source"],
                       geom=from_shape(p["geom"], srid=4326)) for p in parsed]


@dataclass
class GisZones:
    """Ready-to-test zones in UTM metres."""
    field: object | None               # union of field boundaries (None = no boundary given)
    blocks: list[tuple[object, str]]   # (buffered geometry, reason)
    to_utm: Transformer

    @classmethod
    def build(cls, features: list[GisFeature], lon: float, lat: float) -> "GisZones":
        tr = Transformer.from_crs(4326, utm_epsg(lon, lat), always_xy=True)
        fields, blocks = [], []
        for f in features:
            g = _project(to_shape(f.geom), tr)
            if f.layer == "field_boundary":
                fields.append(g)
            elif f.layer in BLOCKING_LAYERS:
                zone = g.buffer(f.buffer_m) if f.buffer_m > 0 else g
                label = f.name or f.layer
                reason = (f"within {f.buffer_m:g} m of {label}" if f.buffer_m > 0
                          else f"inside {label}")
                blocks.append((zone, f"{f.layer}: {reason}"))
        return cls(unary_union(fields) if fields else None, blocks, tr)


def apply_gis(cells: list[dict], zones: GisZones) -> tuple[list[dict], dict]:
    """Add `gis_ok`, `gis_reason` and `final_decision` to each GeoJSON cell feature.

    final_decision:
      camera NO_SPRAY / UNCERTAIN  -> unchanged (camera wins when it says no)
      outside every field boundary -> NO_SPRAY_GIS ("outside field")
      touches a buffered zone      -> NO_SPRAY_GIS (with the zone's reason)
      otherwise                    -> camera decision (SPRAY)
    """
    tree = STRtree([z for z, _ in zones.blocks]) if zones.blocks else None
    counts = {"SPRAY": 0, "NO_SPRAY": 0, "UNCERTAIN": 0, "NO_SPRAY_GIS": 0}
    blocked_spray = 0
    out = []
    for cell in cells:
        poly = _project(shape(cell["geometry"]), zones.to_utm)
        reason = None
        if zones.field is not None and not zones.field.intersects(poly.centroid):
            reason = "outside field boundary"
        elif tree is not None:
            hits = tree.query(poly, predicate="intersects")
            if len(hits):
                reason = zones.blocks[int(min(hits))][1]
        camera = cell["properties"]["decision"]
        final = camera if (camera != "SPRAY" or reason is None) else "NO_SPRAY_GIS"
        if camera == "SPRAY" and reason is not None:
            blocked_spray += 1
        counts[final] += 1
        props = {**cell["properties"], "camera_decision": camera,
                 "gis_ok": reason is None, "gis_reason": reason, "final_decision": final}
        out.append({**cell, "properties": props})
    camera_spray = counts["SPRAY"] + blocked_spray
    summary = {**{k.lower() + "_cells": v for k, v in counts.items()},
               "camera_spray_cells": camera_spray,
               "blocked_by_gis_cells": blocked_spray,
               "blocked_by_gis_pct": round(100 * blocked_spray / camera_spray, 1) if camera_spray else 0.0}
    return out, summary