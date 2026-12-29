"""C4 data shapes (contract docs/api-contracts/c4-maturity.md, section 1)."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CellPrescription(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    mission_id: str
    cell_id: str
    frame_id: str
    maturity: Literal["young", "medium", "mature", "unknown"] | None = None
    confidence: float | None = Field(None, ge=0, le=1)
    spray_level: Literal["low", "normal", "high", "none"]
    rate_multiplier: float
    needs_review: bool
    reason: str
    rule_version: str
    model_version: str | None = None