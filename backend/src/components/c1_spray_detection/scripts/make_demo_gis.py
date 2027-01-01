"""Make DEMO GIS layers around a flight, until real estate GIS data arrives.

Reads the flight's .SRT and writes a GeoJSON with:
  - a field boundary that covers the middle of the flight (both ends fall outside)
  - a stream crossing the flight path (10 m no-spray buffer)
  - a building beside the flight path (10 m buffer)
  - a road crossing near the end (2 m buffer)

Run inside the backend container:
    python -m src.components.c1_spray_detection.scripts.make_demo_gis \
        --srt data/demo_flight/demo.SRT --out data/demo_flight/demo_gis.geojson
"""
import argparse
import json
from pathlib import Path

from pyproj import Transformer

from src.components.c1_spray_detection.gis.service import utm_epsg
from src.components.c1_spray_detection.core.telemetry import read_srt


def main(srt: Path, out: Path) -> None:
    points = read_srt(srt)
    if len(points) < 2:
        raise ValueError("Need a .SRT with GPS points")
    lon0, lat0 = points[0].lon, points[0].lat
    epsg = utm_epsg(lon0, lat0)
    to_utm = Transformer.from_crs(4326, epsg, always_xy=True)
    to_ll = Transformer.from_crs(epsg, 4326, always_xy=True)

    xs, ys = to_utm.transform([p.lon for p in points], [p.lat for p in points])
    e_min, e_max, n_min, n_max = min(xs), max(xs), min(ys), max(ys)
    e_mid, length = (e_min + e_max) / 2, max(n_max - n_min, 20.0)

    def ll(coords):
        lons, lats = to_ll.transform([c[0] for c in coords], [c[1] for c in coords])
        return [[round(x, 7), round(y, 7)] for x, y in zip(lons, lats)]

    def feature(layer, name, geom_type, coords, buffer_m=None):
        props = {"layer": layer, "name": name, "source": "demo (make_demo_gis.py)"}
        if buffer_m is not None:
            props["buffer_m"] = buffer_m
        if geom_type == "Polygon":
            geometry = {"type": "Polygon", "coordinates": [ll(coords)]}
        elif geom_type == "LineString":
            geometry = {"type": "LineString", "coordinates": ll(coords)}
        else:
            geometry = {"type": "Point", "coordinates": ll(coords)[0]}
        return {"type": "Feature", "geometry": geometry, "properties": props}

    f0, f1 = n_min + 0.10 * length, n_min + 0.90 * length       # field covers 10%..90%
    stream_n = n_min + 0.40 * length
    road_n = n_min + 0.80 * length
    features = [
        feature("field_boundary", "Demo block A", "Polygon",
                [(e_mid - 9, f0), (e_mid + 9, f0), (e_mid + 9, f1), (e_mid - 9, f1), (e_mid - 9, f0)]),
        feature("water", "Demo stream", "LineString",
                [(e_mid - 30, stream_n - 3), (e_mid, stream_n), (e_mid + 30, stream_n + 4)], 10.0),
        feature("building", "Demo line room", "Point",
                [(e_mid + 8, n_min + 0.65 * length)], 10.0),
        feature("road", "Demo estate road", "LineString",
                [(e_mid - 30, road_n), (e_mid + 30, road_n)], 2.0),
    ]
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"type": "FeatureCollection", "features": features}, indent=1),
                   encoding="utf-8")
    print(f"Flight     : {length:.0f} m long, UTM EPSG:{epsg}")
    print("Layers     : field boundary, stream (10 m), building (10 m), road (2 m)")
    print(f"Saved      : {out}")
    print("Tip        : open it at geojson.io to see it on a map")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--srt", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    main(Path(args.srt), Path(args.out))