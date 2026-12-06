"""
Video input: take a few frames per second from a drone video and attach the
drone's GPS pose to each one.

This is the "frame source" for offline mapping. Later the same Frame objects
come from Gazebo (simulation) or the Pi camera (real drone), so the rest of
the pipeline never changes.
"""
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import cv2
import numpy as np

from src.components.c1_spray_detection.core.telemetry import Pose, Track


@dataclass
class Frame:
    index: int            # frame number in the video
    t: float              # seconds from the start
    image: np.ndarray     # BGR
    pose: Pose | None     # GPS + altitude + heading (None if no telemetry)


def video_info(path: str | Path) -> dict:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError(f"Cannot open video: {path}")
    info = {
        "fps": cap.get(cv2.CAP_PROP_FPS) or 0.0,
        "frames": int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),
        "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
        "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
    }
    cap.release()
    info["duration"] = info["frames"] / info["fps"] if info["fps"] else 0.0
    return info


def sample_frames(path: str | Path, sample_fps: float,
                  track: Track | None = None) -> Iterator[Frame]:
    """Yield `sample_fps` frames per second of video, each with its GPS pose."""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError(f"Cannot open video: {path}")
    fps = cap.get(cv2.CAP_PROP_FPS)
    if not fps or fps <= 0:
        cap.release()
        raise ValueError(f"Video has no frame rate: {path}")

    step = max(1, round(fps / sample_fps))
    index = 0
    try:
        while True:
            if index % step == 0:
                ok, image = cap.read()       # decode only the frames we keep
                if not ok:
                    break
                t = index / fps
                yield Frame(index, t, image, track.pose_at(t) if track else None)
            else:
                if not cap.grab():           # skip without decoding (fast)
                    break
            index += 1
    finally:
        cap.release()