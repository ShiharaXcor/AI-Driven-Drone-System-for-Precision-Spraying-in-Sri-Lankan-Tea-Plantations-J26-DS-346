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

# Image settings - must match ml/c4-maturity training (train.py)
IMG_SIZE = 224
MEAN = (0.485, 0.456, 0.406)   # ImageNet statistics
STD = (0.229, 0.224, 0.225)

# Part of the frame to classify. 1.0 = whole frame (what the current model was trained on).
# C1 decides tea using the centre 40% (roi_frac 0.40). Switch to 0.40 only after
# testing the model on centre crops - see Step 5.
ROI_FRAC = 1.0