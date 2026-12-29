import math

import numpy as np
import pytest

from src.components.c1_spray_detection.constants import CAMERA, DECISION, GRID
from src.components.c1_spray_detection.core.analyzer import FrameAnalysis
from src.components.c1_spray_detection.core.decision import FrameDecision
from src.components.c1_spray_detection.core.geo import GeoProjector, utm_epsg
from src.components.c1_spray_detection.core.grid import SprayGrid
from src.components.c1_spray_detection.core.landcover import LandCoverResult
from src.components.c1_spray_detection.core.quality import ImageQuality
from src.components.c1_spray_detection.core.safety import Detection
from src.components.c1_spray_detection.core.shadow import ShadowResult
from src.components.c1_spray_detection.core.telemetry import Pose

LAT, LON = 6.9497, 80.6588
CAM = {"hfov_deg": 90.0, "ground_offset_m": 0.0}   # 90 deg: ground width = 2 x height
W, H = 400, 300


def pose(heading=0.0, alt=10.0, lat=LAT, lon=LON):
    return Pose(t=0.0, lat=lat, lon=lon, rel_alt=alt, heading_deg=heading)


def projector(camera=CAM):
    return GeoProjector.for_point(LON, LAT, camera)


def offset_m(p, e, n, pose_):
    """(east, north) metres of a projected point from the drone."""
    e0, n0 = p.to_utm(pose_.lon, pose_.lat)
    return float(e - e0), float(n - n0)


def test_sri_lanka_is_utm_zone_44n():
    assert utm_epsg(LON, LAT) == 32644


def test_metres_per_pixel():
    # 90 deg FOV at 10 m -> 20 m across 400 px = 5 cm per pixel
    assert projector().metres_per_pixel(W, pose()) == pytest.approx(0.05)


def test_centre_pixel_is_under_the_drone():
    p = projector()
    e, n = p.pixels_to_utm([W / 2], [H / 2], W, H, pose())
    assert offset_m(p, e[0], n[0], pose()) == pytest.approx((0.0, 0.0), abs=1e-6)


def test_heading_north_top_of_image_is_north():
    p = projector()
    e, n = p.pixels_to_utm([W / 2], [0], W, H, pose(heading=0))
    assert offset_m(p, e[0], n[0], pose()) == pytest.approx((0.0, 7.5), abs=1e-6)  # 150 px * 5 cm


def test_heading_north_right_of_image_is_east():
    p = projector()
    e, n = p.pixels_to_utm([W], [H / 2], W, H, pose(heading=0))
    assert offset_m(p, e[0], n[0], pose()) == pytest.approx((10.0, 0.0), abs=1e-6)


def test_heading_east_top_of_image_is_east():
    p = projector()
    e, n = p.pixels_to_utm([W / 2], [0], W, H, pose(heading=90))
    assert offset_m(p, e[0], n[0], pose()) == pytest.approx((7.5, 0.0), abs=1e-6)


def test_heading_east_right_of_image_is_south():
    p = projector()
    e, n = p.pixels_to_utm([W], [H / 2], W, H, pose(heading=90))
    assert offset_m(p, e[0], n[0], pose()) == pytest.approx((0.0, -10.0), abs=1e-6)


def test_ground_offset_lowers_height():
    p = projector({**CAM, "ground_offset_m": 5.0})
    assert p.metres_per_pixel(W, pose()) == pytest.approx(0.025)


def test_no_altitude_raises():
    with pytest.raises(ValueError):
        projector().metres_per_pixel(W, Pose(0, LAT, LON, None, 0))


def test_latlon_round_trip():
    p = projector()
    lon, lat = p.pixels_to_lonlat([W / 2], [H / 2], W, H, pose())
    assert (lon[0], lat[0]) == pytest.approx((LON, LAT), abs=1e-7)


# ---------- grid ----------

def fake_analysis(tea_value: float, quality_ok=True, detections=()):
    prob = np.full((H, W), tea_value, dtype=np.float32)
    lc = LandCoverResult({"tea": prob > 0.5, "non_tea": prob < 0.5}, prob, "test")
    q = ImageQuality(100.0, 0.0, quality_ok, "" if quality_ok else "blurry")
    d = FrameDecision("SPRAY", "tea_confident", {"tea": tea_value}, 1.0, 0.0, 0.0, (0, 0, 1, 1))
    shadow = ShadowResult(np.zeros((H, W), np.uint8), 0.0, "none")
    return FrameAnalysis(d, list(detections), lc, shadow, q, {"total": 1.0})


def grid():
    return SprayGrid(projector(), {**GRID, "cell_size_m": 2.0, "min_votes": 1}, DECISION)


def test_tea_frame_makes_spray_cells():
    g = grid()
    g.add_frame(0, 0.0, pose(), fake_analysis(0.95))
    s = g.summary()
    assert s["spray_cells"] > 0 and s["no_spray_cells"] == 0
    # 20 m x 15 m footprint with 2 m cells -> roughly 10 x 8 cells (+ edge cells)
    assert 70 <= s["cells"] <= 110


def test_soil_frame_makes_no_spray_cells():
    g = grid()
    g.add_frame(0, 0.0, pose(), fake_analysis(0.05))
    assert g.summary()["spray_cells"] == 0


def test_blurry_frame_makes_uncertain_cells():
    g = grid()
    g.add_frame(0, 0.0, pose(), fake_analysis(0.95, quality_ok=False))
    s = g.summary()
    assert s["uncertain_cells"] == s["cells"]


def test_later_frames_vote_on_the_same_cells():
    g = grid()
    g.add_frame(0, 0.0, pose(), fake_analysis(0.95))
    g.add_frame(1, 0.3, pose(), fake_analysis(0.95))
    cell = next(iter(g.cells.values()))
    assert len(cell.frames) == 2


def test_person_becomes_event_not_cell():
    person = Detection("person", "person", 0.9, (190, 140, 210, 160))   # image centre
    g = grid()
    g.add_frame(0, 0.0, pose(), fake_analysis(0.95, detections=[person]))
    events = g.events_geojson()["features"]
    assert len(events) == 1
    lon, lat = events[0]["geometry"]["coordinates"]
    assert (lon, lat) == pytest.approx((LON, LAT), abs=1e-6)
    assert g.summary()["no_spray_cells"] == 0      # the map itself is unchanged


def test_geojson_cells_are_closed_2m_squares():
    g = grid()
    g.add_frame(0, 0.0, pose(), fake_analysis(0.95))
    feature = g.to_geojson()["features"][0]
    ring = feature["geometry"]["coordinates"][0]
    assert ring[0] == ring[-1] and len(ring) == 5
    p = projector()
    (e0, e1), (n0, n2) = p.to_utm([ring[0][0], ring[1][0]], [ring[0][1], ring[2][1]])
    assert abs(e1 - e0) == pytest.approx(2.0, abs=0.01)
    assert abs(n2 - n0) == pytest.approx(2.0, abs=0.01)
    assert set(feature["properties"]) >= {"cell_id", "decision", "dominant_class",
                                          "tea_fraction", "observations"}