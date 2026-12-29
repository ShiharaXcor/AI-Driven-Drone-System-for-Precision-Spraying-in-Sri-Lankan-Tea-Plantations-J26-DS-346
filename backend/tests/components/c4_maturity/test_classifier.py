import numpy as np
import pytest

torch = pytest.importorskip("torch")
timm = pytest.importorskip("timm")

from src.components.c4_maturity.core.classifier import MaturityClassifier, centre_crop  # noqa: E402

CLASSES = ["young", "medium", "mature"]


@pytest.fixture
def checkpoint(tmp_path):
    """A small untrained model saved in the same format train.py uses."""
    name = "mobilenetv3_small_050"
    model = timm.create_model(name, pretrained=False, num_classes=3)
    path = tmp_path / "best.pt"
    torch.save({"model": name, "classes": CLASSES, "state_dict": model.state_dict()}, path)
    return path


def test_predict_returns_contract_fields(checkpoint):
    clf = MaturityClassifier(checkpoint)
    out = clf.predict(np.zeros((300, 400, 3), dtype=np.uint8))
    assert out["maturity"] in CLASSES
    assert 0 <= out["confidence"] <= 1
    assert abs(sum(out["probs"].values()) - 1) < 1e-3
    assert clf.version.startswith("mobilenetv3_small_050")


def test_centre_crop_size():
    img = np.zeros((100, 200, 3), dtype=np.uint8)
    assert centre_crop(img, 0.4).shape[:2] == (40, 80)
    assert centre_crop(img, 1.0).shape == img.shape