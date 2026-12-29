import cv2
import numpy as np
import pytest

from src.components.c1_spray_detection.constants import TELEMETRY
from src.components.c1_spray_detection.core.telemetry import Track, parse_srt_text
from src.components.c1_spray_detection.core.video import sample_frames, video_info

NEW_FORMAT = """1
00:00:00,000 --> 00:00:00,033
<font size="28">FrameCnt: 1, DiffTime: 33ms
2026-12-10 10:15:32.123
[iso: 100] [shutter: 1/1000.0] [fnum: 1.7] [ev: 0] [latitude: 6.949700] [longitude: 80.658800] [rel_alt: 10.000 abs_alt: 1210.000] </font>

2
00:00:01,000 --> 00:00:01,033
<font size="28">FrameCnt: 31, DiffTime: 33ms
[iso: 100] [latitude: 6.949718] [longitude: 80.658800] [rel_alt: 12.000 abs_alt: 1212.000] </font>
"""

OLD_FORMAT = """1
00:00:00,000 --> 00:00:01,000
HOME(80.6588,6.9497) 2026.12.10 10:15:32
GPS(80.658800,6.949700,19) ISO:100 Shutter:60 EV: F-num:2.2
D 0.00m, H 10.00m, H.S 0.00m/s, V.S 0.00m/s
"""

NO_FIX = """1
00:00:00,000 --> 00:00:00,033
[latitude: 0.000000] [longitude: 0.000000] [rel_alt: 0.000 abs_alt: 0.000]
"""


def test_parse_new_dji_format():
    points = parse_srt_text(NEW_FORMAT)
    assert len(points) == 2
    assert (points[0].lat, points[0].lon) == (6.9497, 80.6588)
    assert points[0].rel_alt == 10.0 and points[0].abs_alt == 1210.0
    assert points[1].t == 1.0


def test_parse_old_dji_format_swaps_lon_lat():
    point = parse_srt_text(OLD_FORMAT)[0]
    assert (point.lat, point.lon) == (6.9497, 80.6588)
    assert point.rel_alt == 10.0


def test_zero_gps_is_skipped():
    assert parse_srt_text(NO_FIX) == []


def test_windows_line_endings():
    assert len(parse_srt_text(NEW_FORMAT.replace("\n", "\r\n"))) == 2


def test_interpolates_halfway():
    track = Track(parse_srt_text(NEW_FORMAT), TELEMETRY)
    pose = track.pose_at(0.5)
    assert pose.lat == pytest.approx(6.949709, abs=1e-6)
    assert pose.rel_alt == pytest.approx(11.0)


def test_heading_north_from_course():
    track = Track(parse_srt_text(NEW_FORMAT), TELEMETRY)
    assert track.pose_at(0.5).heading_deg == pytest.approx(0.0, abs=1.0)


def test_heading_east_from_course():
    east = NEW_FORMAT.replace("[latitude: 6.949718] [longitude: 80.658800]",
                              "[latitude: 6.949700] [longitude: 80.658820]")
    track = Track(parse_srt_text(east), TELEMETRY)
    assert track.pose_at(0.5).heading_deg == pytest.approx(90.0, abs=1.0)


def test_fixed_heading_mode():
    track = Track(parse_srt_text(NEW_FORMAT), {**TELEMETRY, "heading_mode": "fixed",
                                               "fixed_heading_deg": 45.0})
    assert track.pose_at(0.5).heading_deg == 45.0


def test_times_outside_track_are_clamped():
    track = Track(parse_srt_text(NEW_FORMAT), TELEMETRY)
    assert track.pose_at(-5).lat == 6.9497
    assert track.pose_at(99).lat == 6.949718


def test_track_needs_two_points():
    with pytest.raises(ValueError):
        Track(parse_srt_text(OLD_FORMAT), TELEMETRY)


def make_video(path, seconds=2, fps=10, size=(64, 48)):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, size)
    for i in range(seconds * fps):
        frame = np.full((size[1], size[0], 3), i * 5 % 255, dtype=np.uint8)
        writer.write(frame)
    writer.release()


def test_video_sampling_rate(tmp_path):
    video = tmp_path / "test.avi"
    make_video(video)
    info = video_info(video)
    assert info["frames"] == 20 and info["fps"] == pytest.approx(10)
    frames = list(sample_frames(video, sample_fps=2))
    assert [f.index for f in frames] == [0, 5, 10, 15]
    assert frames[1].t == pytest.approx(0.5)
    assert frames[0].pose is None


def test_video_frames_get_gps(tmp_path):
    video = tmp_path / "test.avi"
    make_video(video)
    track = Track(parse_srt_text(NEW_FORMAT), TELEMETRY)
    frames = list(sample_frames(video, sample_fps=2, track=track))
    assert frames[1].pose.lat == pytest.approx(6.949709, abs=1e-6)


def test_missing_video_raises(tmp_path):
    with pytest.raises(ValueError):
        list(sample_frames(tmp_path / "nope.mp4", sample_fps=3))