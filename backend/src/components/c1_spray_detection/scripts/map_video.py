"""Turn a drone video + its .SRT into a spray map.

For every sampled frame: full C1 analysis (shadow, land cover, safety, decision),
then every frame votes into a 2 m grid. Outputs:
    spray_map.geojson     grid cells with SPRAY / NO_SPRAY / UNCERTAIN
    safety_events.geojson people / animals seen, with their ground position
    frames.csv            per-frame decision + GPS
    map.html              open in a browser to see the map on satellite imagery

Run inside the backend container:
    python -m src.components.c1_spray_detection.scripts.map_video \
        --video data/demo_flight/demo.mp4 --out data/outputs/map_demo
Add --no-safety to skip the people/animal model (much faster, for testing).
"""
import argparse
import csv
import json
import time
from pathlib import Path

from src.components.c1_spray_detection.constants import (
    CAMERA,
    DECISION,
    GRID,
    LANDCOVER,
    SAFETY,
    SHADOW,
    TELEMETRY,
    VIDEO,
)
from src.components.c1_spray_detection.core.analyzer import FrameAnalyzer
from src.components.c1_spray_detection.core.geo import GeoProjector
from src.components.c1_spray_detection.core.grid import SprayGrid
from src.components.c1_spray_detection.core.landcover import get_landcover_model
from src.components.c1_spray_detection.core.telemetry import Track, read_srt
from src.components.c1_spray_detection.core.video import sample_frames, video_info

HTML = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>C1 spray map</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css">
<script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>
<style>html,body,#map{height:100%;margin:0}
.legend{background:#fff;padding:8px 10px;font:13px sans-serif;border-radius:6px;line-height:20px}
.legend i{display:inline-block;width:14px;height:14px;margin-right:6px;vertical-align:-2px}</style>
</head><body><div id="map"></div><script>
const cells = __CELLS__;
const events = __EVENTS__;
const summary = __SUMMARY__;
const colour = {SPRAY:"#1a9850", NO_SPRAY:"#d73027", UNCERTAIN:"#fee08b"};
const map = L.map("map");
L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
  {maxZoom: 22, maxNativeZoom: 19, attribution: "Imagery &copy; Esri"}).addTo(map);
const layer = L.geoJSON(cells, {
  style: f => ({color: colour[f.properties.decision], weight: 0.5,
                fillColor: colour[f.properties.decision], fillOpacity: 0.55}),
  onEachFeature: (f, l) => l.bindPopup(
    `<b>${f.properties.decision}</b><br>cell ${f.properties.cell_id}<br>` +
    `tea ${(f.properties.tea_fraction*100).toFixed(0)}%<br>` +
    `seen in ${f.properties.observations} frames`)
}).addTo(map);
L.geoJSON(events, {pointToLayer: (f, ll) => L.circleMarker(ll,
  {radius: 7, color: "#000", weight: 1, fillColor: f.properties.kind === "person" ? "#e41a1c" : "#ff7f00",
   fillOpacity: 1}).bindPopup(`${f.properties.label} ${f.properties.confidence} at ${f.properties.t}s`)}).addTo(map);
if (cells.features.length) map.fitBounds(layer.getBounds()); else map.setView([6.95, 80.66], 17);
const legend = L.control({position: "bottomright"});
legend.onAdd = () => { const d = L.DomUtil.create("div", "legend");
  d.innerHTML = `<b>Spray map</b><br><i style="background:${colour.SPRAY}"></i>SPRAY (${summary.spray_cells})<br>` +
    `<i style="background:${colour.NO_SPRAY}"></i>NO_SPRAY (${summary.no_spray_cells})<br>` +
    `<i style="background:${colour.UNCERTAIN}"></i>UNCERTAIN (${summary.uncertain_cells})<br>` +
    `<i style="background:#e41a1c;border-radius:50%"></i>person / animal (${summary.safety_events})<br>` +
    `${summary.area_m2} m&sup2;, ${summary.frames} frames`; return d; };
legend.addTo(map);
</script></body></html>"""


class NoSafety:
    """Stand-in when --no-safety is used: never detects anything."""
    thresholds = SAFETY["thresholds"]

    def detect(self, image):
        return []


def find_srt(video: Path) -> Path:
    for suffix in (".SRT", ".srt"):
        if video.with_suffix(suffix).exists():
            return video.with_suffix(suffix)
    raise FileNotFoundError(f"No .SRT file next to {video.name}: GPS is needed for a map")


def main(video: Path, out_dir: Path, use_safety: bool) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    info = video_info(video)
    track = Track(read_srt(find_srt(video)), TELEMETRY)
    first = track.points[0]
    projector = GeoProjector.for_point(first.lon, first.lat, CAMERA)
    print(f"Video   : {info['width']}x{info['height']}, {info['duration']:.1f} s, "
          f"UTM EPSG:{projector.epsg}")

    if use_safety:
        from src.components.c1_spray_detection.core.safety import SafetyDetector
        safety = SafetyDetector(SAFETY)
    else:
        safety = NoSafety()
        print("Safety  : OFF (--no-safety)")

    analyzer = FrameAnalyzer(safety, get_landcover_model(LANDCOVER), SHADOW, DECISION)
    grid = SprayGrid(projector, GRID, DECISION)
    rows, start = [], time.perf_counter()

    for frame in sample_frames(video, VIDEO["sample_fps"], track):
        analysis = analyzer.analyse(frame.image)
        grid.add_frame(frame.index, frame.t, frame.pose, analysis)
        d, p = analysis.decision, frame.pose
        rows.append({"frame": frame.index, "t": round(frame.t, 2),
                     "lat": round(p.lat, 7), "lon": round(p.lon, 7),
                     "rel_alt": p.rel_alt, "heading": round(p.heading_deg, 1),
                     "decision": d.decision, "reason": d.reason,
                     "tea_fraction": d.tea_fraction, "ms": analysis.timings_ms["total"]})
        if len(rows) % 20 == 0:
            print(f"  ... {len(rows)} frames, t = {frame.t:.0f} s")

    cells, events, summary = grid.to_geojson(), grid.events_geojson(), grid.summary()
    (out_dir / "spray_map.geojson").write_text(json.dumps(cells), encoding="utf-8")
    (out_dir / "safety_events.geojson").write_text(json.dumps(events), encoding="utf-8")
    (out_dir / "map.html").write_text(
        HTML.replace("__CELLS__", json.dumps(cells))
            .replace("__EVENTS__", json.dumps(events))
            .replace("__SUMMARY__", json.dumps(summary)), encoding="utf-8")
    with open(out_dir / "frames.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    elapsed = time.perf_counter() - start
    print(f"Frames  : {len(rows)} in {elapsed:.0f} s ({elapsed / max(len(rows), 1):.2f} s per frame)")
    print(f"Map     : {summary['cells']} cells ({summary['area_m2']:.0f} m2): "
          f"SPRAY {summary['spray_cells']}, NO_SPRAY {summary['no_spray_cells']}, "
          f"UNCERTAIN {summary['uncertain_cells']}")
    print(f"Safety  : {summary['safety_events']} person/animal events")
    print(f"Saved   : {out_dir} (open map.html in your browser)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--no-safety", action="store_true",
                        help="Skip the people/animal model (faster, for testing only)")
    args = parser.parse_args()
    main(Path(args.video), Path(args.out), use_safety=not args.no_safety)