import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.components.c1_spray_detection.core.safety import Detection
from src.components.c1_spray_detection.router import safety_detector_dependency
from src.main import app

URL = "/api/c1/detect/safety"


class FakeDetector:
    """Stands in for YOLO: returns whatever detections we give it."""

    def __init__(self, detections):
        self.detections = detections
        self.thresholds = {"person": 0.50, "animal": 0.50}

    def detect(self, image):
        return self.detections


def jpg_bytes(width=64, height=48) -> bytes:
    ok, buffer = cv2.imencode(".jpg", np.zeros((height, width, 3), dtype=np.uint8))
    assert ok
    return buffer.tobytes()


@pytest.fixture
def client_with(request):
    """Client whose safety detector returns the given detections."""
    def _make(detections):
        app.dependency_overrides[safety_detector_dependency] = lambda: FakeDetector(detections)
        return TestClient(app)
    yield _make
    app.dependency_overrides.clear()


def test_clear_image(client_with):
    client = client_with([])
    response = client.post(URL, files={"file": ("a.jpg", jpg_bytes(), "image/jpeg")})
    assert response.status_code == 200
    body = response.json()
    assert body["hazard"] is False
    assert body["reason"] == "clear"
    assert (body["width"], body["height"]) == (64, 48)


def test_person_is_hazard(client_with):
    person = Detection("person", "person", 0.85, (1, 2, 30, 40))
    client = client_with([person])
    body = client.post(URL, files={"file": ("a.jpg", jpg_bytes(), "image/jpeg")}).json()
    assert body["hazard"] is True
    assert body["reason"] == "person_detected"
    assert body["detections"][0]["bbox"] == [1, 2, 30, 40]


def test_person_has_priority_over_animal(client_with):
    dog = Detection("animal", "dog", 0.90, (0, 0, 5, 5))
    person = Detection("person", "person", 0.60, (5, 5, 9, 9))
    client = client_with([dog, person])
    body = client.post(URL, files={"file": ("a.jpg", jpg_bytes(), "image/jpeg")}).json()
    assert body["reason"] == "person_detected"


def test_low_confidence_animal_is_clear(client_with):
    dog = Detection("animal", "dog", 0.30, (0, 0, 5, 5))
    client = client_with([dog])
    body = client.post(URL, files={"file": ("a.jpg", jpg_bytes(), "image/jpeg")}).json()
    assert body["hazard"] is False


def test_wrong_file_type_rejected(client_with):
    client = client_with([])
    response = client.post(URL, files={"file": ("a.txt", b"hello", "text/plain")})
    assert response.status_code == 415


def test_corrupt_image_rejected(client_with):
    client = client_with([])
    response = client.post(URL, files={"file": ("a.jpg", b"not an image", "image/jpeg")})
    assert response.status_code == 400