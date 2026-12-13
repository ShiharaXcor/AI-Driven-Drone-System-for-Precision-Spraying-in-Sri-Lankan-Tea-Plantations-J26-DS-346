"""Component 1 settings. Change values here, not inside the logic."""
from pathlib import Path

COMPONENT_DIR = Path(__file__).resolve().parent
WEIGHTS_DIR = COMPONENT_DIR / "weights"

# Model 1: person/animal safety detector (COCO-pretrained, CPU in Docker)
SAFETY = {
    "model": str(WEIGHTS_DIR / "yolo11s.pt"),
    "imgsz": 1280,          # people look small from the air
    "device": "cpu",
    "conf_min": 0.25,       # lowest confidence we keep for analysis
    "thresholds": {"person": 0.50, "animal": 0.50},  # triggers NO_SPRAY
}

# Spray decision thresholds (from the proposal; tuned later on validation data)
DECISION = {
    "tea_spray_conf": 0.70,
    "tea_uncertain_conf": 0.60,
    "anomaly_conf": 0.60,
}

# Video input (offline mapping flights, DJI Mini 3)
VIDEO = {"sample_fps": 3}        # frames analysed per second of video

# Camera: filled in after the first DJI Mini 3 test flight
CAMERA = {"hfov_deg": None}

# Spray map
GRID = {"cell_size_m": 2.0}

# Decision labels used everywhere in C1
SPRAY = "SPRAY"
NO_SPRAY = "NO_SPRAY"
UNCERTAIN = "UNCERTAIN"