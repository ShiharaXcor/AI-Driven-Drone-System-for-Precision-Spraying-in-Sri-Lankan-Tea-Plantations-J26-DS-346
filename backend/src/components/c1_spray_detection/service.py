"""C1 service layer: connects the API to the core detection logic."""
import time
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from src.components.c1_spray_detection.constants import SAFETY
from src.components.c1_spray_detection.core.safety import (
    Detection,
    SafetyDetector,
    is_hazard,
)
from src.components.c1_spray_detection.schemas import DetectionOut, SafetyResult


class ModelNotAvailableError(Exception):
    """The model weights file is missing (e.g. in CI)."""


class InvalidImageError(Exception):
    """The uploaded bytes are not a readable image."""


@lru_cache(maxsize=1)
def get_safety_detector() -> SafetyDetector:
    """Load the model once and reuse it for every request."""
    model_path = Path(SAFETY["model"])
    if not model_path.exists():
        raise ModelNotAvailableError(f"Safety model not found: {model_path.name}")
    return SafetyDetector(SAFETY)


def decode_image(image_bytes: bytes) -> np.ndarray:
    """Turn uploaded bytes into an OpenCV image."""
    array = np.frombuffer(image_bytes, dtype=np.uint8)
    image = cv2.imdecode(array, cv2.IMREAD_COLOR)
    if image is None:
        raise InvalidImageError("File is not a valid JPG or PNG image")
    return image


def safety_reason(detections: list[Detection], thresholds: dict) -> str:
    """People have priority over animals in the reported reason."""
    persons = [d for d in detections if d.group == "person"]
    animals = [d for d in detections if d.group == "animal"]
    if is_hazard(persons, thresholds):
        return "person_detected"
    if is_hazard(animals, thresholds):
        return "animal_detected"
    return "clear"


def analyse_safety(image_bytes: bytes, filename: str, detector) -> SafetyResult:
    image = decode_image(image_bytes)
    height, width = image.shape[:2]

    start = time.perf_counter()
    detections = detector.detect(image)
    inference_ms = (time.perf_counter() - start) * 1000

    reason = safety_reason(detections, detector.thresholds)
    return SafetyResult(
        filename=filename,
        width=width,
        height=height,
        detections=[DetectionOut(**asdict(d)) for d in detections],
        hazard=reason != "clear",
        reason=reason,
        inference_ms=round(inference_ms, 1),
    )