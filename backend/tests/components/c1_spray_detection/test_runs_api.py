"""Flights and analysis runs through the API, with a real database
(rolled back after each test) and a tiny generated flight video."""
import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from src.common.missions.models import FlightAsset
from src.components.c1_spray_detection.models import C1Frame, C1SprayCell
from src.components.c1_spray_detection.router import (
    safety_factory_dependency,
    session_factory_dependency,
)
from src.database import get_db
from src.main import app
from src.storage import LocalStorage, get_storage


class FakeSafety:
    thresholds = {"person": 0.5, "animal": 0.5}

    def detect(self, image):
        return []


class SharedSession:
    """Lets the background job use the test's session without closing it."""

    def __init__(self, session):
        self._s = session

    def __getattr__(self, name):
        return getattr(self._s, name)

    def close(self):
        pass


def srt_time(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


@pytest.fixture
def flight_files(tmp_path):
    """3 s, 10 fps video: left half tea-green, right half soil-brown; drone flies north."""
    video = tmp_path / "flight.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 10, (320, 240))
    rng = np.random.default_rng(0)
    for _ in range(30):
        frame = np.zeros((240, 320, 3), dtype=np.float32)
        frame[:, :160] = (50, 160, 60)
        frame[:, 160:] = (80, 120, 160)
        frame += rng.normal(0, 15, frame.shape)
        writer.write(np.clip(frame, 0, 255).astype(np.uint8))
    writer.release()
    blocks = []
    for i in range(31):
        t = i * 0.1
        blocks.append(f"{i + 1}\n{srt_time(t)} --> {srt_time(t + 0.1)}\n"
                      f"[latitude: {6.9497 + i * 0.000002:.6f}] [longitude: 80.658800] "
                      f"[rel_alt: 10.000 abs_alt: 1210.000]\n")
    srt = tmp_path / "flight.SRT"
    srt.write_text("\n".join(blocks), encoding="utf-8")
    return video, srt


@pytest.fixture
def client(db_session, tmp_path):
    storage = LocalStorage(tmp_path / "storage")
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_storage] = lambda: storage
    app.dependency_overrides[session_factory_dependency] = lambda: (lambda: SharedSession(db_session))
    app.dependency_overrides[safety_factory_dependency] = lambda: (lambda: FakeSafety())
    yield TestClient(app)
    app.dependency_overrides.clear()


def upload(client, flight_files, estate="Test Estate"):
    video, srt = flight_files
    with open(video, "rb") as v, open(srt, "rb") as s:
        return client.post("/api/c1/flights",
                           data={"estate": estate, "mission_name": "Flight 1"},
                           files={"video": ("DJI_0001.avi", v, "video/x-msvideo"),
                                  "srt": ("DJI_0001.SRT", s, "text/plain")})


def test_upload_runs_first_analysis(client, db_session, flight_files):
    r = upload(client, flight_files)
    assert r.status_code == 201, r.text
    body = r.json()
    run = client.get(f"/api/c1/runs/{body['run']['id']}").json()
    assert run["status"] == "done", run["error"]
    assert run["progress"] == 1.0
    assert run["summary"]["frames"] > 0 and run["summary"]["cells"] > 0
    # raw files saved once, with fingerprints
    assets = db_session.scalars(select(FlightAsset).where(
        FlightAsset.mission_id == body["mission_id"])).all()
    assert sorted(a.kind for a in assets) == ["srt", "video"]
    assert all(len(a.sha256) == 64 for a in assets)


def test_map_has_both_spray_and_no_spray(client, flight_files):
    run_id = upload(client, flight_files).json()["run"]["id"]
    features = client.get(f"/api/c1/runs/{run_id}/map").json()["features"]
    decisions = {f["properties"]["decision"] for f in features}
    assert {"SPRAY", "NO_SPRAY"} <= decisions
    assert features[0]["geometry"]["type"] == "Polygon"


def test_analyse_again_without_new_upload(client, db_session, flight_files):
    mission_id = upload(client, flight_files).json()["mission_id"]
    r = client.post(f"/api/c1/missions/{mission_id}/runs",
                    json={"use_enhancement": False, "cell_size_m": 4, "note": "E3 no enhancement"})
    assert r.status_code == 201, r.text
    run2 = client.get(f"/api/c1/runs/{r.json()['id']}").json()
    assert run2["status"] == "done", run2["error"]
    assert run2["settings"]["decision"]["use_enhancement"] is False
    assert run2["settings"]["grid"]["cell_size_m"] == 4
    runs = client.get(f"/api/c1/missions/{mission_id}/runs").json()
    assert len(runs) == 2
    # each run keeps its own results
    for run in runs:
        n = db_session.scalar(select(func.count()).select_from(C1Frame)
                              .where(C1Frame.run_id == run["id"]))
        assert n > 0
    # bigger cells -> fewer cells
    assert runs[1]["summary"]["cells"] < runs[0]["summary"]["cells"]


def test_official_run_is_unique(client, flight_files):
    mission_id = upload(client, flight_files).json()["mission_id"]
    second = client.post(f"/api/c1/missions/{mission_id}/runs", json={}).json()["id"]
    client.post(f"/api/c1/runs/{second}/official")
    runs = client.get(f"/api/c1/missions/{mission_id}/runs").json()
    assert [r["is_official"] for r in runs] == [False, True]


def test_failed_run_is_recorded(client, db_session, flight_files, tmp_path):
    body = upload(client, flight_files).json()
    # delete the stored video, then try to analyse again -> run must fail cleanly
    for asset in db_session.scalars(select(FlightAsset).where(
            FlightAsset.mission_id == body["mission_id"], FlightAsset.kind == "video")):
        (tmp_path / "storage" / asset.storage_key).unlink()
    run_id = client.post(f"/api/c1/missions/{body['mission_id']}/runs", json={}).json()["id"]
    run = client.get(f"/api/c1/runs/{run_id}").json()
    assert run["status"] == "failed" and run["error"]


def test_bad_inputs(client, flight_files):
    video, srt = flight_files
    with open(srt, "rb") as s:
        r = client.post("/api/c1/flights", data={"estate": "E", "mission_name": "M"},
                        files={"video": ("notes.txt", b"x", "text/plain"),
                               "srt": ("a.SRT", s, "text/plain")})
    assert r.status_code == 415
    assert client.post("/api/c1/missions/999999/runs", json={}).status_code == 404
    assert client.get("/api/c1/runs/999999").status_code == 404
    assert client.post("/api/c1/missions/1/runs", json={"sample_fps": -1}).status_code == 422