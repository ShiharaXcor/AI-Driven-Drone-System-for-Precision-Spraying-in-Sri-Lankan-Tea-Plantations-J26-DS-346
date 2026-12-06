import numpy as np

from src.components.c1_spray_detection.core.safety import Detection, draw, is_hazard

THRESHOLDS = {"person": 0.50, "animal": 0.50}


def make(group: str, conf: float) -> Detection:
    return Detection(group=group, label=group, confidence=conf, bbox=(0, 0, 10, 10))


def test_no_detections_is_safe():
    assert is_hazard([], THRESHOLDS) is False


def test_confident_person_is_hazard():
    assert is_hazard([make("person", 0.80)], THRESHOLDS) is True


def test_low_confidence_person_is_not_hazard():
    assert is_hazard([make("person", 0.30)], THRESHOLDS) is False


def test_confident_animal_is_hazard():
    assert is_hazard([make("animal", 0.60)], THRESHOLDS) is True


def test_threshold_is_inclusive():
    assert is_hazard([make("person", 0.50)], THRESHOLDS) is True


def test_detection_center():
    assert make("person", 0.9).center == (5, 5)


def test_draw_returns_copy_with_same_shape():
    image = np.zeros((100, 100, 3), dtype=np.uint8)
    out = draw(image, [make("person", 0.9)])
    assert out.shape == image.shape
    assert out.sum() > 0          # something was drawn
    assert image.sum() == 0       # original image unchanged