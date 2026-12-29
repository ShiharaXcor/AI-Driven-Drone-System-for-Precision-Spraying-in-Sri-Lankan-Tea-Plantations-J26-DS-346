import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.components.c4_maturity.router import classifier_dependency
from src.main import app

URL = "/api/c4/prescribe/cell"
FORM = {"mission_id": "M1", "cell_id": "r12_c40", "frame_id": "F7", "c1_decision": "SPRAY"}


class FakeClassifier:
    """Stands in for the real model: returns whatever we give it."""
    version = "fake-v0"

    def __init__(self, maturity, confidence):
        self.result = {"maturity": maturity, "confidence": confidence}

    def predict(self, image):
        return self.result


def jpg_bytes():
    ok, buf = cv2.imencode(".jpg", np.zeros((48, 64, 3), dtype=np.uint8))
    assert ok
    return buf.tobytes()


@pytest.fixture
def client_with():
    def _make(maturity="young", confidence=0.9):
        app.dependency_overrides[classifier_dependency] = lambda: FakeClassifier(maturity, confidence)
        return TestClient(app)
    yield _make
    app.dependency_overrides.clear()


def post(client, form=FORM, file=None):
    file = file or ("a.jpg", jpg_bytes(), "image/jpeg")
    return client.post(URL, data=form, files={"file": file})


def test_confident_young_cell_gets_low(client_with):
    body = post(client_with("young", 0.92)).json()
    assert body["spray_level"] == "low" and body["needs_review"] is False
    assert body["cell_id"] == "r12_c40" and body["model_version"] == "fake-v0"


def test_low_confidence_falls_back_to_normal(client_with):
    body = post(client_with("mature", 0.40)).json()
    assert body["spray_level"] == "normal" and body["reason"] == "low_confidence"


def test_unknown_class_is_flagged(client_with):
    body = post(client_with("weed", 0.99)).json()
    assert body["maturity"] == "unknown" and body["needs_review"] is True


def test_c1_no_spray_gets_no_prescription(client_with):
    body = post(client_with(), form={**FORM, "c1_decision": "NO_SPRAY"}).json()
    assert body["spray_level"] == "none" and body["reason"] == "c1_not_spray"


def test_bad_c1_decision_is_rejected(client_with):
    assert post(client_with(), form={**FORM, "c1_decision": "MAYBE"}).status_code == 422


def test_wrong_file_type_is_rejected(client_with):
    r = post(client_with(), file=("a.txt", b"hello", "text/plain"))
    assert r.status_code == 415


def test_unreadable_image_is_rejected(client_with):
    r = post(client_with(), file=("a.jpg", b"not an image", "image/jpeg"))
    assert r.status_code == 400


def test_missing_model_gives_503(monkeypatch, tmp_path):
    from src.components.c4_maturity import constants as C
    from src.components.c4_maturity import service

    monkeypatch.setattr(C, "MODEL_PATH", tmp_path / "missing.pt")  # point at a file that doesn't exist
    service.get_classifier.cache_clear()                            # forget any model loaded earlier
    app.dependency_overrides.clear()
    assert post(TestClient(app)).status_code == 503
    service.get_classifier.cache_clear()