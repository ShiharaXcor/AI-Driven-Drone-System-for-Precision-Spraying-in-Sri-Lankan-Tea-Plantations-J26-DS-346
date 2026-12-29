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




class QualityOut(BaseModel):
    sharpness: float
    overexposed: float
    ok: bool
    problem: str


class FrameAnalysisResult(BaseModel):
    filename: str
    width: int
    height: int
    decision: Literal["SPRAY", "NO_SPRAY", "UNCERTAIN"]
    reason: str
    confidences: dict[str, float]     # tea, person, animal
    tea_fraction: float               # inside the spray footprint
    unsure_fraction: float            # inside the spray footprint
    shadow_fraction: float            # inside the spray footprint
    shadow_ratio: float               # whole image
    shadow_level: str
    quality: QualityOut
    roi: list[int]                    # spray footprint x1, y1, x2, y2
    detections: list[DetectionOut]
    landcover_model: str
    timings_ms: dict[str, float]