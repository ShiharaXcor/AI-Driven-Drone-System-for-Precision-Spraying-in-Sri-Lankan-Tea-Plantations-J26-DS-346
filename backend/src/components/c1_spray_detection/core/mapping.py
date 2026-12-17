"""
Analyse a whole flight (video + .SRT) into a spray map.

Used by the API background job and by scripts. All settings come in as one
dictionary (a "settings snapshot") that is saved with every analysis run, so
any run can be repeated exactly or compared with another run.
"""
import copy
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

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

# Simple names the API accepts for "analyse again" -> where they live in the snapshot
OVERRIDES = {
    "sample_fps": ("video", "sample_fps"),
    "use_enhancement": ("decision", "use_enhancement"),
    "landcover_backend": ("landcover", "backend"),
    "cell_size_m": ("grid", "cell_size_m"),
    "hfov_deg": ("camera", "hfov_deg"),
    "ground_offset_m": ("camera", "ground_offset_m"),
    "heading_mode": ("telemetry", "heading_mode"),
    "tea_spray_conf": ("decision", "tea_spray_conf"),
    "tea_min_fraction": ("decision", "tea_min_fraction"),
}


def build_settings(overrides: dict | None = None) -> dict:
    """Current defaults from constants.py + any overrides for this run."""
    settings = {
        "video": copy.deepcopy(VIDEO),
        "telemetry": copy.deepcopy(TELEMETRY),
        "camera": copy.deepcopy(CAMERA),
        "grid": copy.deepcopy(GRID),
        "decision": copy.deepcopy(DECISION),
        "shadow": copy.deepcopy(SHADOW),
        "landcover": copy.deepcopy(LANDCOVER),
        "safety": {"enabled": True, "model": Path(SAFETY["model"]).name,
                   "imgsz": SAFETY["imgsz"], "thresholds": dict(SAFETY["thresholds"])},
    }
    for key, value in (overrides or {}).items():
        if value is None:
            continue
        if key == "use_safety":
            settings["safety"]["enabled"] = bool(value)
        elif key in OVERRIDES:
            section, name = OVERRIDES[key]
            settings[section][name] = value
        else:
            raise ValueError(f"Unknown setting: {key}")
    return settings


class NoSafety:
    """Stand-in when people/animal detection is switched off for a run."""

    def __init__(self, thresholds: dict):
        self.thresholds = thresholds

    def detect(self, image):
        return []


@dataclass
class FlightResult:
    grid: SprayGrid
    frames: list[dict] = field(default_factory=list)
    summary: dict = field(default_factory=dict)


def analyse_flight(video: Path, srt: Path, settings: dict, safety_detector,
                   progress: Callable[[float], None] | None = None) -> FlightResult:
    """Run the full C1 analysis on one flight. `progress(0..1)` is called as it goes."""
    track = Track(read_srt(srt), settings["telemetry"])
    first = track.points[0]
    projector = GeoProjector.for_point(first.lon, first.lat, settings["camera"])
    analyzer = FrameAnalyzer(safety_detector, get_landcover_model(settings["landcover"]),
                             settings["shadow"], settings["decision"])
    grid = SprayGrid(projector, settings["grid"], settings["decision"])

    info = video_info(video)
    sample_fps = settings["video"]["sample_fps"]
    expected = max(1, int(info["duration"] * sample_fps))
    result, start = FlightResult(grid=grid), time.perf_counter()

    for frame in sample_frames(video, sample_fps, track):
        analysis = analyzer.analyse(frame.image)
        grid.add_frame(frame.index, frame.t, frame.pose, analysis)
        d, p = analysis.decision, frame.pose
        result.frames.append({
            "frame_index": frame.index, "t": round(frame.t, 3),
            "lat": p.lat, "lon": p.lon, "rel_alt": p.rel_alt, "heading": round(p.heading_deg, 1),
            "decision": d.decision, "reason": d.reason,
            "tea_fraction": d.tea_fraction, "shadow_ratio": analysis.shadow.ratio,
        })
        if progress and len(result.frames) % 10 == 0:
            progress(min(0.99, len(result.frames) / expected))

    result.summary = {**grid.summary(), "seconds": round(time.perf_counter() - start, 1),
                      "video_duration_s": round(info["duration"], 1),
                      "video_size": [info["width"], info["height"]]}
    if progress:
        progress(1.0)
    return result