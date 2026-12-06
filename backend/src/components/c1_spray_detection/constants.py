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
# Spray decision (S6). Values from the proposal; tuned later on the scenario test set.
DECISION = {
    "roi_frac": 0.40,            # spray footprint = centre 40% x 40% of the frame
    "tea_min_fraction": 0.50,    # at least half of the footprint must be tea
    "tea_spray_conf": 0.70,      # tea confidence needed to SPRAY
    "tea_uncertain_conf": 0.60,  # below this: tea too unsure
    "max_unsure_fraction": 0.30, # too many "can't tell" pixels -> UNCERTAIN
    "anomaly_conf": 0.60,        # for anomaly classes from the trained model (S9)
    "min_sharpness": 40.0,       # Laplacian variance below this = blurry image
    "max_overexposed": 0.40,     # more than 40% blown-out pixels = poor image
    "on_frames": 3,              # "slow ON": SPRAY must repeat this many frames
    "use_enhancement": True,     # shadow enhancement before land cover (E3 switch)
}

# Video input (offline mapping flights, DJI Mini 3)
VIDEO = {"sample_fps": 3}        # frames analysed per second of video


# Camera (S3). DJI Mini 3: 82.1 deg diagonal FOV, 4:3 sensor
# -> about 69.7 deg across the width. Check later with ground markers.
CAMERA = {
    "hfov_deg": 69.7,
    "ground_offset_m": 0.0,   # take-off point height above the tea surface (see notes)
}

# Spray map grid (S3)
GRID = {
    "cell_size_m": 2.0,
    "samples_x": 64,          # sample points per frame across the width
    "min_votes": 3,           # cells seen by fewer sample points are left out
}

# Decision labels used everywhere in C1
SPRAY = "SPRAY"
NO_SPRAY = "NO_SPRAY"
UNCERTAIN = "UNCERTAIN"



# Shadow detection + enhancement (tuned later on the shadow test set, Dataset C)

SHADOW = {
    "work_max_side": 1024,      # detect on a downscaled copy for speed
    "smooth_frac": 0.03,        # blur away leaf texture (3% of image size)
    "baseline_threshold": 60,   # baseline: grayscale below this = shadow
    "min_contrast": 25,         # adaptive: dark vs bright must differ this much
    "max_dark_l": 130,          # adaptive: never call mid-tones "shadow"
    "warm_a_max": 138,          # LAB a above this = reddish (soil), not shadow
    "warm_b_max": 160,          # LAB b above this = yellowish, not shadow
    "morph_frac": 0.01,         # clean-up kernel = 1% of image size
    "min_region_frac": 0.005,   # drop dark regions smaller than 0.5% of the image
    "levels": {"none": 0.05, "light": 0.20, "moderate": 0.50},  # ratio limits
    "gamma": 0.6,               # < 1 brightens dark areas
    "clahe_clip": 2.0,
    "clahe_tile": 8,
    "feather_frac": 0.01,       # soft edge width for the blend
}


# Land cover (tea / non-tea). "exg" = colour-index placeholder until the
# trained YOLO-seg model is ready (S9), then switch backend to "yolo_seg".
LANDCOVER = {
    "backend": "exg",
    "work_max_side": 1024,     # classify on a downscaled copy for speed
    "blur": 5,                 # small blur to reduce leaf-level noise
    "exgr_threshold": 0.0,     # ExG - ExR above this = vegetation (Meyer & Neto)
    "margin": 0.10,            # how far from the threshold = fully confident
    "min_brightness": 25,      # darker pixels: colour unreliable -> probability 0.5
}

# Telemetry (S2): how the drone's heading is found for each frame.
#   "course": direction of travel between GPS points (drone faces where it flies)
#   "fixed":  constant heading, for flights that keep one direction (e.g. always north)
TELEMETRY = {
    "heading_mode": "course",
    "fixed_heading_deg": 0.0,
    "min_move_m": 0.5,         # below this movement the course is unreliable -> keep last
}

