"""Check video + GPS input: sample frames from a drone video, attach the GPS
pose from its .SRT file, save a CSV track and a few example frames.

Run inside the backend container:
    python -m src.components.c1_spray_detection.scripts.run_video_frames \
        --video data/demo_flight/demo.mp4 --out data/outputs/video_frames
(The .SRT with the same name next to the video is used automatically.)
"""
import argparse
import csv
from pathlib import Path

import cv2

from src.components.c1_spray_detection.constants import TELEMETRY, VIDEO
from src.components.c1_spray_detection.core.telemetry import Track, read_srt
from src.components.c1_spray_detection.core.video import sample_frames, video_info


def find_srt(video: Path) -> Path | None:
    for suffix in (".SRT", ".srt"):
        candidate = video.with_suffix(suffix)
        if candidate.exists():
            return candidate
    return None


def main(video: Path, out_dir: Path, save_every: int) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    info = video_info(video)
    print(f"Video     : {info['width']}x{info['height']}, {info['fps']:.2f} fps, "
          f"{info['duration']:.1f} s")

    srt = find_srt(video)
    track = None
    if srt:
        points = read_srt(srt)
        track = Track(points, TELEMETRY)
        print(f"GPS       : {len(points)} points from {srt.name}, {track.duration:.1f} s")
    else:
        print("GPS       : no .SRT found next to the video (frames will have no position)")

    rows = []
    for frame in sample_frames(video, VIDEO["sample_fps"], track):
        p = frame.pose
        rows.append({"frame": frame.index, "t": round(frame.t, 3),
                     "lat": round(p.lat, 7) if p else "", "lon": round(p.lon, 7) if p else "",
                     "rel_alt": round(p.rel_alt, 2) if p and p.rel_alt is not None else "",
                     "heading": round(p.heading_deg, 1) if p else ""})
        if len(rows) % save_every == 1:
            cv2.imwrite(str(out_dir / f"frame_{frame.index:06d}.jpg"), frame.image)

    with open(out_dir / "track.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["frame"])
        writer.writeheader()
        writer.writerows(rows)

    print(f"Sampled   : {len(rows)} frames ({VIDEO['sample_fps']} per second)")
    if rows and track:
        print(f"First     : {rows[0]['lat']}, {rows[0]['lon']}  heading {rows[0]['heading']}")
        print(f"Last      : {rows[-1]['lat']}, {rows[-1]['lon']}  heading {rows[-1]['heading']}")
    print(f"Saved to  : {out_dir}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--save-every", type=int, default=10,
                        help="Save one example frame every N sampled frames")
    args = parser.parse_args()
    main(Path(args.video), Path(args.out), args.save_every)