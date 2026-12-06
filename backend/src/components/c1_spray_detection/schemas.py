"""Request/response models for the C1 API."""
from typing import Literal

from pydantic import BaseModel


class DetectionOut(BaseModel):
    group: Literal["person", "animal"]
    label: str
    confidence: float
    bbox: list[int]          # x1, y1, x2, y2 in pixels


class SafetyResult(BaseModel):
    filename: str
    width: int
    height: int
    detections: list[DetectionOut]
    hazard: bool             # True -> spraying must stop
    reason: Literal["person_detected", "animal_detected", "clear"]
    inference_ms: float