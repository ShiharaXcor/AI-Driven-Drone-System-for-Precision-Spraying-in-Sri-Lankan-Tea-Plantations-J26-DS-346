"""
Drone telemetry: read the DJI .SRT subtitle file that DJI Fly writes next to each
video (Camera settings -> Video Subtitles ON) and give a GPS position for any
moment in the video.

Supported line formats (DJI changes them between drones / app versions):
  new:  [latitude: 6.953400] [longitude: 80.789100] [rel_alt: 10.200 abs_alt: 1250.300]
  old:  GPS(80.789100,6.953400,19) ... H 10.20m      (lon, lat order!)

The SRT has no heading. We estimate it from the direction of travel ("course"),
or use a fixed heading if the pilot kept the drone facing one way.
"""
import re
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path

from pyproj import Geod

GEOD = Geod(ellps="WGS84")

_TIME = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->")
_LAT = re.compile(r"latitude\s*:\s*(-?\d+(?:\.\d+)?)", re.I)
_LON = re.compile(r"longi?tude\s*:\s*(-?\d+(?:\.\d+)?)", re.I)
_REL = re.compile(r"rel_alt\s*:\s*(-?\d+(?:\.\d+)?)", re.I)
_ABS = re.compile(r"abs_alt\s*:\s*(-?\d+(?:\.\d+)?)", re.I)
_OLD_GPS = re.compile(r"GPS\s*\(\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)")
_OLD_H = re.compile(r"\bH\s*(-?\d+(?:\.\d+)?)\s*m", re.I)


@dataclass
class TelemetryPoint:
    t: float                 # seconds from the start of the video
    lat: float
    lon: float
    rel_alt: float | None    # metres above the TAKE-OFF point (not above the ground!)
    abs_alt: float | None    # metres above sea level (less accurate)


@dataclass
class Pose:
    t: float
    lat: float
    lon: float
    rel_alt: float | None
    heading_deg: float       # 0 = north, 90 = east (clockwise)


def _seconds(h: str, m: str, s: str, ms: str) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")[:3]) / 1000


def parse_srt_text(text: str) -> list[TelemetryPoint]:
    """Parse the text of a DJI .SRT file. Blocks without GPS are skipped."""
    points = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        time_match = _TIME.search(block)
        if not time_match:
            continue
        t = _seconds(*time_match.groups())

        lat_m, lon_m = _LAT.search(block), _LON.search(block)
        if lat_m and lon_m:
            lat, lon = float(lat_m.group(1)), float(lon_m.group(1))
        else:
            old = _OLD_GPS.search(block)
            if not old:
                continue
            lon, lat = float(old.group(1)), float(old.group(2))   # old format is lon,lat

        if lat == 0.0 and lon == 0.0:     # no GPS fix yet
            continue

        rel = _REL.search(block) or _OLD_H.search(block)
        abs_ = _ABS.search(block)
        points.append(TelemetryPoint(
            t=t, lat=lat, lon=lon,
            rel_alt=float(rel.group(1)) if rel else None,
            abs_alt=float(abs_.group(1)) if abs_ else None,
        ))
    points.sort(key=lambda p: p.t)
    return points


def read_srt(path: str | Path) -> list[TelemetryPoint]:
    return parse_srt_text(Path(path).read_text(encoding="utf-8", errors="ignore"))


class Track:
    """A GPS track you can ask: where was the drone at time t?"""

    def __init__(self, points: list[TelemetryPoint], settings: dict):
        if len(points) < 2:
            raise ValueError("Need at least 2 GPS points to build a track")
        self.points = points
        self.times = [p.t for p in points]
        self.settings = settings
        self._headings = self._compute_headings()

    @property
    def duration(self) -> float:
        return self.times[-1] - self.times[0]

    def _compute_headings(self) -> list[float]:
        if self.settings["heading_mode"] == "fixed":
            return [self.settings["fixed_heading_deg"]] * len(self.points)

        headings, last = [], None
        for i in range(len(self.points)):
            a = self.points[max(i - 1, 0)]
            b = self.points[min(i + 1, len(self.points) - 1)]
            azimuth, _, distance = GEOD.inv(a.lon, a.lat, b.lon, b.lat)
            if distance >= self.settings["min_move_m"]:
                last = azimuth % 360
            headings.append(last)
        # hovering at the start: copy the first real heading backwards
        first = next((h for h in headings if h is not None), 0.0)
        return [first if h is None else h for h in headings]

    def pose_at(self, t: float) -> Pose:
        """Linear interpolation between the two nearest GPS points."""
        i = bisect_right(self.times, t)
        if i <= 0:
            p, h = self.points[0], self._headings[0]
            return Pose(t, p.lat, p.lon, p.rel_alt, h)
        if i >= len(self.points):
            p, h = self.points[-1], self._headings[-1]
            return Pose(t, p.lat, p.lon, p.rel_alt, h)

        a, b = self.points[i - 1], self.points[i]
        f = (t - a.t) / (b.t - a.t) if b.t > a.t else 0.0
        rel = None
        if a.rel_alt is not None and b.rel_alt is not None:
            rel = a.rel_alt + f * (b.rel_alt - a.rel_alt)
        ha, hb = self._headings[i - 1], self._headings[i]
        diff = (hb - ha + 180) % 360 - 180          # shortest turn, e.g. 350 -> 10
        return Pose(t, a.lat + f * (b.lat - a.lat), a.lon + f * (b.lon - a.lon),
                    rel, (ha + f * diff) % 360)