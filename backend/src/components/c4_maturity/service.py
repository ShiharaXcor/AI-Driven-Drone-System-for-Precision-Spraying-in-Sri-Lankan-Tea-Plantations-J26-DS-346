"""C4 service layer: the only file other domains may call."""
from functools import lru_cache

import cv2
import numpy as np

from src.components.c4_maturity import constants as C
from src.components.c4_maturity.core.rules import decide


class ModelNotAvailableError(Exception):
    """The C4 model file is missing (e.g. in CI)."""


class InvalidImageError(Exception):
    """The uploaded bytes are not a readable image."""


@lru_cache(maxsize=1)
def get_classifier():
    """Load the maturity model once and reuse it for every request."""
    if not C.MODEL_PATH.exists():
        raise ModelNotAvailableError(f"C4 model not found: {C.MODEL_PATH.name}")
    from src.components.c4_maturity.core.classifier import MaturityClassifier
    return MaturityClassifier(C.MODEL_PATH)


def decode_image(data: bytes) -> np.ndarray:
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise InvalidImageError("Not a readable image")
    return image


def prescribe_cell(image, classifier, *, mission_id: str, cell_id: str,
                   frame_id: str, c1_decision: str) -> dict:
    """One C1 cell -> one C4 prescription."""
    base = {"mission_id": mission_id, "cell_id": cell_id, "frame_id": frame_id,
            "model_version": getattr(classifier, "version", None)}

    if c1_decision != "SPRAY":                     # C4 only works where C1 says SPRAY
        return {**base, "maturity": None, "confidence": None, "spray_level": "none",
                "rate_multiplier": 0.0, "needs_review": False,
                "reason": "c1_not_spray", "rule_version": C.RULE_VERSION}

    pred = classifier.predict(image)               # {"maturity": ..., "confidence": ...}
    maturity = pred["maturity"] if pred["maturity"] in C.CLASSES else "unknown"
    confidence = round(float(pred["confidence"]), 4)
    return {**base, "maturity": maturity, "confidence": confidence,
            **decide(maturity, confidence)}