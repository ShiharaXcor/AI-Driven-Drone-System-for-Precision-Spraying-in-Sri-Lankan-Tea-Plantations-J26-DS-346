"""Files for the drone operator.

KML  -> opens in Google Earth and Google My Maps (the Google Maps connection,
        no API key or billing needed).
QGC  -> a QGroundControl .plan file with geofence keep-out zones.

No-spray is NOT the same as no-fly: the drone may fly over a road or a stream,
it just must not spray there (the pump handles that). So by default only
buildings and manual no-spray zones become keep-out zones.
"""
from xml.sax.saxutils import escape

from geoalchemy2.shape import to_shape
from pyproj import Transformer
from shapely.geometry import MultiPolygon, Polygon, mapping, shape
from shapely.ops import unary_union

from src.components.c1_spray_detection.core.plan import area_m2
from src.components.c1_spray_detection.gis.service import GisZones, _project

# KML colours are aabbggrr (alpha, blue, green, red)
STYLES = {
    "SPRAY": ("9900c800", "Spray"),
    "NO_SPRAY": ("990000dc", "No spray (camera)"),
    "UNCERTAIN": ("9900d7ff", "Uncertain: check by eye"),
    "NO_SPRAY_GIS": ("99b0308e", "Blocked by GIS"),
}
DEFAULT_KEEP_OUT = ("building", "no_spray")


def _polygons(geom) -> list[Polygon]:
    if isinstance(geom, Polygon):
        return [geom]
    if isinstance(geom, MultiPolygon):
        return list(geom.geoms)
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon)]


def _kml_ring(coords) -> str:
    return " ".join(f"{x:.7f},{y:.7f},0" for x, y in coords)


def _kml_polygon(poly: Polygon) -> str:
    inner = "".join(f"<innerBoundaryIs><LinearRing><coordinates>{_kml_ring(r.coords)}"
                    f"</coordinates></LinearRing></innerBoundaryIs>" for r in poly.interiors)
    return (f"<Polygon><outerBoundaryIs><LinearRing><coordinates>{_kml_ring(poly.exterior.coords)}"
            f"</coordinates></LinearRing></outerBoundaryIs>{inner}</Polygon>")


def _placemark(name: str, style: str, geometry_kml: str, description: str = "") -> str:
    return (f"<Placemark><name>{escape(name)}</name><description>{escape(description)}</description>"
            f"<styleUrl>#{style}</styleUrl>{geometry_kml}</Placemark>")


def _gis_geometry_kml(geom) -> str:
    if geom.geom_type == "Point":
        return f"<Point><coordinates>{geom.x:.7f},{geom.y:.7f},0</coordinates></Point>"
    if geom.geom_type == "LineString":
        return f"<LineString><coordinates>{_kml_ring(geom.coords)}</coordinates></LineString>"
    polys = _polygons(geom)
    if len(polys) == 1:
        return _kml_polygon(polys[0])
    return "<MultiGeometry>" + "".join(_kml_polygon(p) for p in polys) + "</MultiGeometry>"


def to_kml(name: str, cells: list[dict], events: list[dict], gis_features: list[dict]) -> str:
    """cells: operator-map features; events and gis_features: GeoJSON features."""
    styles = "".join(
        f'<Style id="{key}"><LineStyle><color>ff{colour[2:]}</color><width>1</width></LineStyle>'
        f"<PolyStyle><color>{colour}</color></PolyStyle></Style>"
        for key, (colour, _) in STYLES.items())
    styles += ('<Style id="gis"><LineStyle><color>ffffff00</color><width>3</width></LineStyle>'
               "<PolyStyle><fill>0</fill></PolyStyle></Style>"
               '<Style id="event"><IconStyle><color>ff0000ff</color><scale>1.2</scale></IconStyle></Style>')

    folders = []
    for key, (_, label) in STYLES.items():
        geoms = [shape(c["geometry"]) for c in cells if c["properties"]["final_decision"] == key]
        if not geoms:
            continue
        merged = unary_union(geoms)          # neighbouring cells -> one shape (small file)
        marks = "".join(_placemark(f"{label} area {i + 1}", key, _kml_polygon(p),
                                   f"{area_m2(mapping(p)):.0f} m2")
                        for i, p in enumerate(_polygons(merged)))
        folders.append(f"<Folder><name>{escape(label)} ({len(geoms)} cells)</name>{marks}</Folder>")

    if gis_features:
        marks = "".join(_placemark(f'{f["properties"]["layer"]}: {f["properties"].get("name") or ""}',
                                   "gis", _gis_geometry_kml(shape(f["geometry"])),
                                   f'buffer {f["properties"].get("buffer_m", 0):g} m')
                        for f in gis_features)
        folders.append(f"<Folder><name>GIS layers</name>{marks}</Folder>")

    if events:
        marks = "".join(_placemark(f'{e["properties"]["label"]} ({e["properties"]["kind"]})', "event",
                                   f'<Point><coordinates>{e["geometry"]["coordinates"][0]:.7f},'
                                   f'{e["geometry"]["coordinates"][1]:.7f},0</coordinates></Point>',
                                   f'seen at t={e["properties"]["t"]:.1f} s')
                        for e in events)
        folders.append(f"<Folder><name>People / animals seen</name>{marks}</Folder>")

    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
            f"<name>{escape(name)}</name>{styles}{''.join(folders)}</Document></kml>\n")


def to_qgc_plan(zones: GisZones | None, gis_rows: list, home_lon: float, home_lat: float,
                keep_out_layers=DEFAULT_KEEP_OUT, field_as_inclusion: bool = False,
                cruise_speed_ms: float = 1.0) -> dict:
    """QGroundControl .plan (JSON) with an empty mission and geofence polygons.
    Keep-out polygons = buffered features of `keep_out_layers`.
    field_as_inclusion=True also adds the field boundary as a stay-inside fence
    (only if the drone takes off INSIDE the field, or PX4 will refuse to arm)."""
    polygons = []
    if zones is not None:
        to_ll = Transformer.from_crs(zones.to_utm.target_crs, 4326, always_xy=True)
        for row in gis_rows:
            if row.layer not in keep_out_layers:
                continue
            g = _project(to_shape(row.geom), zones.to_utm)
            zone = g.buffer(row.buffer_m) if row.buffer_m > 0 else g
            for poly in _polygons(zone.simplify(0.5)):
                ll = _project(poly, to_ll)
                polygons.append({"inclusion": False, "version": 1,
                                 "polygon": [[round(y, 7), round(x, 7)] for x, y in ll.exterior.coords[:-1]]})
        if field_as_inclusion and zones.field is not None:
            for poly in _polygons(zones.field.simplify(0.5)):
                ll = _project(poly, to_ll)
                polygons.append({"inclusion": True, "version": 1,
                                 "polygon": [[round(y, 7), round(x, 7)] for x, y in ll.exterior.coords[:-1]]})
    return {
        "fileType": "Plan",
        "groundStation": "QGroundControl",
        "version": 1,
        "geoFence": {"circles": [], "polygons": polygons, "version": 2},
        "mission": {"cruiseSpeed": cruise_speed_ms, "hoverSpeed": cruise_speed_ms,
                    "firmwareType": 12, "vehicleType": 2, "globalPlanAltitudeMode": 1,
                    "items": [], "plannedHomePosition": [home_lat, home_lon, 0], "version": 2},
        "rallyPoints": {"points": [], "version": 2},
    }