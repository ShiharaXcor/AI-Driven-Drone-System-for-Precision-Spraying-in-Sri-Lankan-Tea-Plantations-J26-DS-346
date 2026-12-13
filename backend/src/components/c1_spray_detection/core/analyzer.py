"""
One frame in -> full C1 analysis out.

    image -> quality check
          -> shadow detection -> (optional) shadow enhancement
          -> land cover on the (enhanced) image
          -> safety detection on the ORIGINAL image
          -> decision
"""
import time
from dataclasses import dataclass

import numpy as np

from src.components.c1_spray_detection.core.decision import FrameDecision, decide
from src.components.c1_spray_detection.core.landcover import LandCoverModel, LandCoverResult
from src.components.c1_spray_detection.core.quality import ImageQuality, check_quality
from src.components.c1_spray_detection.core.safety import Detection
from src.components.c1_spray_detection.core.shadow import (
    ShadowResult,
    detect_shadow_adaptive,
    enhance,
)


@dataclass
class FrameAnalysis:
    decision: FrameDecision
    detections: list[Detection]
    landcover: LandCoverResult
    shadow: ShadowResult
    quality: ImageQuality
    timings_ms: dict[str, float]


class FrameAnalyzer:
    def __init__(self, safety_detector, landcover_model: LandCoverModel,
                 shadow_settings: dict, decision_settings: dict):
        self.safety = safety_detector
        self.landcover = landcover_model
        self.shadow_settings = shadow_settings
        self.decision_settings = decision_settings

    def analyse(self, image_bgr: np.ndarray, geofence_ok: bool = True) -> FrameAnalysis:
        t = {}
        start = time.perf_counter()

        quality = check_quality(image_bgr, self.decision_settings)
        t["quality"] = time.perf_counter()

        shadow = detect_shadow_adaptive(image_bgr, self.shadow_settings)
        work = image_bgr
        if self.decision_settings["use_enhancement"] and shadow.ratio > 0:
            work = enhance(image_bgr, shadow.mask, self.shadow_settings)
        t["shadow"] = time.perf_counter()

        landcover = self.landcover.predict(work)
        t["landcover"] = time.perf_counter()

        detections = self.safety.detect(image_bgr)
        t["safety"] = time.perf_counter()

        decision = decide(landcover, detections, self.safety.thresholds, quality,
                          shadow.mask, self.decision_settings, geofence_ok)
        t["decision"] = time.perf_counter()

        timings, previous = {}, start
        for step, moment in t.items():
            timings[step] = round((moment - previous) * 1000, 1)
            previous = moment
        timings["total"] = round((previous - start) * 1000, 1)

        return FrameAnalysis(decision, detections, landcover, shadow, quality, timings)