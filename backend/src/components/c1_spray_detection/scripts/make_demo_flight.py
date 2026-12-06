"""Make a FAKE drone flight (video + DJI-style .SRT) from still photos.

Until the real DJI Mini 3 footage exists, this lets you test video input,
GPS mapping and the full pipeline. The photos are stacked into one long strip
and a camera window "flies" north over it at a constant speed and height.

Run inside the backend container:
    python -m src.components.c1_spray_detection.scripts.make_demo_flight \
        --source data/samples --out data/demo_flight/demo
Creates data/demo_flight/demo.mp4 and data/demo_flight/demo.SRT
"""
import argparse
from pathlib import Path
import math
import cv2
import numpy as np
from pyproj import Geod
from src.components.c1_spray_detection.constants import CAMERA

IMAGE_TYPES = {".jpg", ".jpeg", ".png"}
GEOD = Geod(ellps="WGS84")


def srt_time(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_strip(source: Path, width: int) -> np.ndarray:
    tiles = []
    for path in sorted(p for p in source.iterdir() if p.suffix.lower() in IMAGE_TYPES):
        img = cv2.imread(str(path))
        if img is None:
            continue
        h, w = img.shape[:2]
        tiles.append(cv2.resize(img, (width, int(h * width / w)), interpolation=cv2.INTER_AREA))
    if not tiles:
        raise ValueError(f"No images found in {source}")
    return np.vstack(tiles[::-1])   # last photo on top: the drone flies "up" the strip


def main(source: Path, out: Path, lat: float, lon: float, altitude: float,
         speed: float, ground_width: float, fps: int, width: int, height: int) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    strip = build_strip(source, width)
    metres_per_px = ground_width / width
    px_per_frame = speed / fps / metres_per_px
    n_frames = int((strip.shape[0] - height) / px_per_frame)
    if n_frames < fps:
        raise ValueError("Not enough photos for a flight; add more images")

    writer = cv2.VideoWriter(str(out.with_suffix(".mp4")),
                             cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    srt = []
    for i in range(n_frames):
        top = int(strip.shape[0] - height - i * px_per_frame)
        writer.write(strip[top:top + height])

        t = i / fps
        lon_i, lat_i, _ = GEOD.fwd(lon, lat, 0.0, speed * t)   # azimuth 0 = flying north
        srt.append(
            f"{i + 1}\n{srt_time(t)} --> {srt_time(t + 1 / fps)}\n"
            f'<font size="28">FrameCnt: {i + 1}, DiffTime: {1000 // fps}ms\n'
            f"[iso: 100] [shutter: 1/1000.0] [fnum: 1.7] [ev: 0] "
            f"[latitude: {lat_i:.6f}] [longitude: {lon_i:.6f}] "
            f"[rel_alt: {altitude:.3f} abs_alt: {altitude + 1200:.3f}] </font>\n"
        )
    writer.release()
    out.with_suffix(".SRT").write_text("\n".join(srt), encoding="utf-8")

    print(f"Frames     : {n_frames} ({n_frames / fps:.1f} s at {fps} fps)")
    print(f"Distance   : {speed * n_frames / fps:.1f} m north at {speed} m/s, {altitude} m high")
    print(f"Ground     : {ground_width} m wide view ({metres_per_px * 100:.1f} cm per pixel)")
    print(f"Saved      : {out.with_suffix('.mp4')} + {out.with_suffix('.SRT')}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--source", required=True, help="Folder with photos")
    p.add_argument("--out", required=True, help="Output path without extension")
    p.add_argument("--lat", type=float, default=6.9497, help="Start latitude (Talawakele area)")
    p.add_argument("--lon", type=float, default=80.6588, help="Start longitude")
    p.add_argument("--altitude", type=float, default=10.0, help="Metres above take-off")
    p.add_argument("--speed", type=float, default=2.0, help="Metres per second")
    p.add_argument("--ground-width", type=float, default=None,
                   help="Metres of ground across the frame width "
                        "(default: from CAMERA['hfov_deg'] and --altitude)")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--width", type=int, default=1280)
    p.add_argument("--height", type=int, default=720)
    a = p.parse_args()
    if a.ground_width is None:   # same camera geometry the mapping code uses
        a.ground_width = 2 * a.altitude * math.tan(math.radians(CAMERA["hfov_deg"]) / 2)
    main(Path(a.source), Path(a.out), a.lat, a.lon, a.altitude, a.speed,
         a.ground_width, a.fps, a.width, a.height)