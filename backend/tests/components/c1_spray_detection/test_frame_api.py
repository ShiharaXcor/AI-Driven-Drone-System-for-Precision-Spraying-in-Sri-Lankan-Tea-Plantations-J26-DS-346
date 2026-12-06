import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.components.c1_spray_detection.core.safety import Detection
from src.components.c1_spray_detection.router import safety_detector_dependency
from src.main import app

URL = "/api/c1/analyze/frame"


class FakeDetector:
    def __init__(self, detections):
        self.detections = detections
        self.thresholds = {"person": 0.50, "animal": 0.50}

    def detect(self, image):
        return self.detections


def jpg(colour, size=(240, 320), seed=0) -> bytes:
    rng = np.random.default_rng(seed)
    image = np.full((*size, 3), colour, dtype=np.float32) + rng.normal(0, 20, (*size, 3))
    ok, buf = cv2.imencode(".jpg", np.clip(image, 0, 255).astype(np.uint8))
    assert ok
    return buf.tobytes()


@pytest.fixture
def client_with():
    def _make(detections):
        app.dependency_overrides[safety_detector_dependency] = lambda: FakeDetector(detections)
        return TestClient(app)
    yield _make
    app.dependency_overrides.clear()


def post(client, data, **params):
    return client.post(URL, params=params, files={"file": ("f.jpg", data, "image/jpeg")})


def test_green_frame_sprays(client_with):
    body = post(client_with([]), jpg((50, 160, 60))).json()
    assert body["decision"] == "SPRAY"
    assert body["reason"] == "tea_confident"
    assert body["landcover_model"] == "exg"
    assert len(body["roi"]) == 4


def test_soil_frame_does_not_spray(client_with):
    body = post(client_with([]), jpg((80, 120, 160))).json()
    assert (body["decision"], body["reason"]) == ("NO_SPRAY", "non_tea_surface")


def test_person_stops_spray(client_with):
    person = Detection("person", "person", 0.8, (1, 1, 20, 40))
    body = post(client_with([person]), jpg((50, 160, 60))).json()
    assert (body["decision"], body["reason"]) == ("NO_SPRAY", "person_detected")


def test_geofence_parameter(client_with):
    body = post(client_with([]), jpg((50, 160, 60)), geofence_ok=False).json()
    assert body["reason"] == "outside_geofence"


def test_bad_upload(client_with):
    r = post(client_with([]), b"not an image")
    assert r.status_code == 400