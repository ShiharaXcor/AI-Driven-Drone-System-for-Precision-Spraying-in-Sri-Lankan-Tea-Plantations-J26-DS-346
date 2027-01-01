"""Request/response models for the C1 API."""
from typing import Literal

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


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



# ---------- S7: flights and analysis runs ----------
class RunSettingsIn(BaseModel):
    """Optional overrides for an analysis run. Anything left out uses the defaults."""
    sample_fps: float | None = Field(None, gt=0, le=30)
    use_enhancement: bool | None = None
    use_safety: bool | None = None
    landcover_backend: Literal["exg", "yolo_seg"] | None = None
    cell_size_m: float | None = Field(None, gt=0.2, le=20)
    hfov_deg: float | None = Field(None, gt=10, lt=170)
    ground_offset_m: float | None = None
    heading_mode: Literal["course", "fixed"] | None = None
    tea_spray_conf: float | None = Field(None, ge=0, le=1)
    tea_min_fraction: float | None = Field(None, ge=0, le=1)
    note: str | None = Field(None, max_length=255)


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    mission_id: int
    status: str
    progress: float
    is_official: bool
    note: str | None
    summary: dict | None
    error: str | None
    settings: dict
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class FlightUploadOut(BaseModel):
    estate_id: int
    mission_id: int
    run: RunOut





# ---------- S7-E: operator inputs ----------

class SprayerSettingsIn(BaseModel):
    """Drone operator inputs. Defaults are PLACEHOLDERS until the real sprayer is built."""
    tank_l: float = Field(5.0, gt=0, le=50, description="Tank size (L)")
    swath_m: float = Field(2.0, gt=0, le=10, description="Width sprayed in one pass (m)")
    pump_lpm: float = Field(1.0, gt=0, le=20, description="Pump flow at full power (L/min)")
    rate_l_per_ha: float = Field(100.0, gt=0, le=1000, description="Application rate (L/ha), from TRI")
    speed_ms: float = Field(1.0, gt=0, le=10, description="Flight speed while spraying (m/s)")
    height_m: float = Field(3.0, gt=0, le=30, description="Height above the canopy (m)")
    reserve_pct: float = Field(10.0, ge=0, le=100, description="Extra liquid for turns and priming (%)")