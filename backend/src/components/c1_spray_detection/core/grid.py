"""
Spray map: combine many analysed frames into a grid of square cells
(default 2 m x 2 m) and decide SPRAY / NO_SPRAY / UNCERTAIN for every cell.

Each frame is sampled at a regular set of points. Every point is projected to
the ground and "votes" for its cell: tea, non_tea or unsure. A cell seen by
several frames collects many votes, which makes the map robust to one bad frame.

People and animals are NOT painted into the map (they move). They are stored
as separate events with their ground position.
"""
from dataclasses import dataclass, field

import numpy as np

from src.components.c1_spray_detection.constants import NO_SPRAY, SPRAY, UNCERTAIN
from src.components.c1_spray_detection.core.analyzer import FrameAnalysis
from src.components.c1_spray_detection.core.geo import GeoProjector
from src.components.c1_spray_detection.core.telemetry import Pose


@dataclass
class CellStats:
    tea: int = 0
    non_tea: int = 0
    unsure: int = 0
    tea_prob_sum: float = 0.0     # summed over the tea votes
    frames: set = field(default_factory=set)

    @property
    def votes(self) -> int:
        return self.tea + self.non_tea + self.unsure


@dataclass
class SafetyEvent:
    t: float
    frame: int
    kind: str           # "person" | "animal"
    label: str
    confidence: float
    lon: float
    lat: float


class SprayGrid:
    def __init__(self, projector: GeoProjector, grid_settings: dict, decision_settings: dict):
        self.projector = projector
        self.size = grid_settings["cell_size_m"]
        self.samples_x = grid_settings["samples_x"]
        self.min_votes = grid_settings["min_votes"]
        self.decision_settings = decision_settings
        self.cells: dict[tuple[int, int], CellStats] = {}
        self.events: list[SafetyEvent] = []
        self.frames_added = 0

    def _sample_points(self, width: int, height: int):
        nx = self.samples_x
        ny = max(2, round(nx * height / width))
        us = (np.arange(nx) + 0.5) * width / nx
        vs = (np.arange(ny) + 0.5) * height / ny
        uu, vv = np.meshgrid(us, vs)
        return uu.ravel(), vv.ravel()

    def add_frame(self, frame_index: int, t: float, pose: Pose, analysis: FrameAnalysis) -> None:
        lc = analysis.landcover
        height, width = lc.tea_prob.shape
        us, vs = self._sample_points(width, height)
        iu, iv = us.astype(int), vs.astype(int)

        tea = lc.masks["tea"][iv, iu]
        non_tea = lc.masks["non_tea"][iv, iu]
        prob = lc.tea_prob[iv, iu]
        if not analysis.quality.ok:                 # bad frame: every vote is "unsure"
            tea = np.zeros_like(tea)
            non_tea = np.zeros_like(non_tea)

        e, n = self.projector.pixels_to_utm(us, vs, width, height, pose)
        cols = np.floor(e / self.size).astype(np.int64)
        rows = np.floor(n / self.size).astype(np.int64)

        for r, c, is_tea, is_non, p in zip(rows, cols, tea, non_tea, prob):
            cell = self.cells.setdefault((int(r), int(c)), CellStats())
            if is_tea:
                cell.tea += 1
                cell.tea_prob_sum += float(p)
            elif is_non:
                cell.non_tea += 1
            else:
                cell.unsure += 1
            cell.frames.add(frame_index)

        for d in analysis.detections:
            if d.confidence < self.decision_settings.get("event_min_conf", 0.5):
                continue
            cu, cv = d.center
            lon, lat = self.projector.pixels_to_lonlat([cu], [cv], width, height, pose)
            self.events.append(SafetyEvent(t, frame_index, d.group, d.label,
                                           round(d.confidence, 3), float(lon[0]), float(lat[0])))
        self.frames_added += 1

    # ---- decisions per cell ----
    def cell_decision(self, cell: CellStats) -> tuple[str, str, float]:
        s = self.decision_settings
        tea_fraction = cell.tea / cell.votes
        if cell.unsure / cell.votes > s["max_unsure_fraction"]:
            return UNCERTAIN, "unsure", tea_fraction
        if tea_fraction < s["tea_min_fraction"]:
            return NO_SPRAY, "non_tea", tea_fraction
        if cell.tea_prob_sum / max(cell.tea, 1) < s["tea_spray_conf"]:
            return UNCERTAIN, "tea", tea_fraction
        return SPRAY, "tea", tea_fraction

    def _cell_polygon(self, r: int, c: int) -> list[list[float]]:
        e = np.array([c, c + 1, c + 1, c, c]) * self.size
        n = np.array([r, r, r + 1, r + 1, r]) * self.size
        lon, lat = self.projector.to_lonlat(e, n)
        return [[round(float(x), 8), round(float(y), 8)] for x, y in zip(lon, lat)]

    def to_geojson(self) -> dict:
        features = []
        for (r, c), cell in sorted(self.cells.items()):
            if cell.votes < self.min_votes:
                continue
            decision, dominant, tea_fraction = self.cell_decision(cell)
            features.append({
                "type": "Feature",
                "geometry": {"type": "Polygon", "coordinates": [self._cell_polygon(r, c)]},
                "properties": {
                    "cell_id": f"r{r}_c{c}",
                    "decision": decision,
                    "dominant_class": dominant,
                    "tea_fraction": round(tea_fraction, 3),
                    "observations": len(cell.frames),
                    "votes": cell.votes,
                },
            })
        return {"type": "FeatureCollection", "features": features}

    def events_geojson(self) -> dict:
        return {"type": "FeatureCollection", "features": [
            {"type": "Feature",
             "geometry": {"type": "Point", "coordinates": [round(e.lon, 8), round(e.lat, 8)]},
             "properties": {"kind": e.kind, "label": e.label, "confidence": e.confidence,
                            "t": round(e.t, 2), "frame": e.frame}}
            for e in self.events]}

    def summary(self) -> dict:
        counts = {SPRAY: 0, NO_SPRAY: 0, UNCERTAIN: 0}
        for f in self.to_geojson()["features"]:
            counts[f["properties"]["decision"]] += 1
        total = sum(counts.values())
        area = total * self.size ** 2
        return {"frames": self.frames_added, "cells": total, "area_m2": area,
                "spray_cells": counts[SPRAY], "no_spray_cells": counts[NO_SPRAY],
                "uncertain_cells": counts[UNCERTAIN], "safety_events": len(self.events)}