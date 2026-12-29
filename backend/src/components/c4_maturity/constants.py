"""Component 4 settings. Change values here, not inside the logic."""
import os
from pathlib import Path

RULE_VERSION = "v1"
LEVELS = ["low", "normal", "high"]          # ordered lowest -> highest
CLASSES = ["young", "medium", "mature"]

MAPPING = {"young": "low", "medium": "normal", "mature": "high"}
# PLACEHOLDERS until validated with TRI
RATE_MULTIPLIER = {"low": 0.7, "normal": 1.0, "high": 1.3}
CONFIDENCE_THRESHOLD = 0.60
FALLBACK_LEVEL = "normal"                   # used when C4 can't be trusted

MODEL_PATH = Path(os.getenv("C4_MODEL_PATH", "/app/models/c4/best.pt"))