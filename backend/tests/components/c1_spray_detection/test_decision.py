import cv2
import numpy as np

from src.components.c1_spray_detection.constants import (
    DECISION,
    LANDCOVER,
    NO_SPRAY,
    SHADOW,
    SPRAY,
    UNCERTAIN,
)
from src.components.c1_spray_detection.core.analyzer import FrameAnalyzer
from src.components.c1_spray_detection.core.decision import (
    SprayStateMachine,
    decide,
    spray_roi,
)
from src.components.c1_spray_detection.core.landcover import ExgLandCover, LandCoverResult
from src.components.c1_spray_detection.core.quality import ImageQuality, check_quality
from src.components.c1_spray_detection.core.safety import Detection

THRESHOLDS = {"person": 0.50, "animal": 0.50}
GOOD = ImageQuality(sharpness=200.0, overexposed=0.0, ok=True, problem="")
BLURRY = ImageQuality(sharpness=5.0, overexposed=0.0, ok=False, problem="blurry")
H, W = 100, 100


def landcover(tea_prob_value: float) -> LandCoverResult:
    """Uniform land cover: every pixel has the same tea probability."""
    prob = np.full((H, W), tea_prob_value, dtype=np.float32)
    return LandCoverResult(masks={"tea": prob > 0.5, "non_tea": prob < 0.5},
                           tea_prob=prob, model="test")


def person(conf: float) -> Detection:
    return Detection("person", "person", conf, (0, 0, 5, 5))  # far corner of the frame


def run(lc, detections=(), quality=GOOD, shadow=None, geofence_ok=True):
    return decide(lc, list(detections), THRESHOLDS, quality, shadow, DECISION, geofence_ok)


# ---------- single-frame rules ----------

def test_clear_tea_sprays():
    d = run(landcover(0.95))
    assert (d.decision, d.reason) == (SPRAY, "tea_confident")


def test_person_anywhere_stops_spray():
    d = run(landcover(0.95), [person(0.80)])
    assert (d.decision, d.reason) == (NO_SPRAY, "person_detected")


def test_weak_person_does_not_stop_spray():
    assert run(landcover(0.95), [person(0.30)]).decision == SPRAY


def test_person_beats_every_other_rule():
    d = run(landcover(0.0), [person(0.9)], quality=BLURRY, geofence_ok=False)
    assert d.reason == "person_detected"


def test_outside_geofence():
    assert run(landcover(0.95), geofence_ok=False).reason == "outside_geofence"


def test_blurry_image_is_uncertain():
    d = run(landcover(0.95), quality=BLURRY)
    assert (d.decision, d.reason) == (UNCERTAIN, "poor_image")


def test_soil_under_nozzle_no_spray():
    d = run(landcover(0.05))
    assert (d.decision, d.reason) == (NO_SPRAY, "non_tea_surface")


def test_unsure_pixels_in_shadow():
    shadow = np.full((H, W), 255, dtype=np.uint8)
    d = run(landcover(0.5), shadow=shadow)
    assert (d.decision, d.reason) == (UNCERTAIN, "shadow_uncertain")


def test_unsure_pixels_without_shadow():
    assert run(landcover(0.5)).reason == "low_confidence"


def test_weak_tea_is_uncertain():
    d = run(landcover(0.65))
    assert (d.decision, d.reason) == (UNCERTAIN, "low_confidence")


def test_only_footprint_decides_tea():
    """Soil around the edges, tea under the nozzle -> SPRAY."""
    prob = np.full((H, W), 0.05, dtype=np.float32)
    x1, y1, x2, y2 = spray_roi(W, H, DECISION["roi_frac"])
    prob[y1:y2, x1:x2] = 0.95
    lc = LandCoverResult({"tea": prob > 0.5, "non_tea": prob < 0.5}, prob, "test")
    assert run(lc).decision == SPRAY


def test_roi_is_centred():
    assert spray_roi(1000, 500, 0.4) == (300, 150, 700, 350)


# ---------- fast OFF, slow ON ----------

def test_pump_needs_several_spray_frames_to_start():
    sm = SprayStateMachine(on_frames=3)
    assert [sm.update(SPRAY) for _ in range(3)] == [False, False, True]


def test_pump_stops_on_first_non_spray_frame():
    sm = SprayStateMachine(on_frames=3)
    for _ in range(5):
        sm.update(SPRAY)
    assert sm.update(UNCERTAIN) is False
    assert sm.update(SPRAY) is False  # streak restarted


# ---------- image quality ----------

def test_blur_is_detected():
    rng = np.random.default_rng(0)
    sharp = rng.integers(0, 255, (400, 400, 3), dtype=np.uint8)
    blurry = cv2.GaussianBlur(sharp, (31, 31), 0)
    assert check_quality(sharp, DECISION).ok
    assert check_quality(blurry, DECISION).problem == "blurry"


def test_overexposure_is_detected():
    rng = np.random.default_rng(0)
    image = rng.integers(0, 255, (400, 400, 3), dtype=np.uint8)
    image[:, :250] = 255
    assert check_quality(image, DECISION).problem == "overexposed"


# ---------- whole frame analyzer ----------

class FakeSafety:
    thresholds = THRESHOLDS

    def __init__(self, detections=()):
        self.detections = list(detections)

    def detect(self, image):
        return self.detections


def textured(colour, size=(300, 400), seed=0):
    rng = np.random.default_rng(seed)
    image = np.full((*size, 3), colour, dtype=np.float32) + rng.normal(0, 20, (*size, 3))
    return np.clip(image, 0, 255).astype(np.uint8)


def test_analyzer_end_to_end_tea():
    analyzer = FrameAnalyzer(FakeSafety(), ExgLandCover(LANDCOVER), SHADOW, DECISION)
    result = analyzer.analyse(textured((50, 160, 60)))
    assert result.decision.decision == SPRAY
    assert set(result.timings_ms) >= {"quality", "shadow", "landcover", "safety", "total"}


def test_analyzer_end_to_end_soil_with_person():
    analyzer = FrameAnalyzer(FakeSafety([person(0.9)]), ExgLandCover(LANDCOVER), SHADOW, DECISION)
    result = analyzer.analyse(textured((80, 120, 160)))
    assert result.decision.reason == "person_detected"