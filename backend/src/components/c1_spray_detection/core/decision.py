"""
Spray decision for ONE frame: SPRAY / NO_SPRAY / UNCERTAIN, with a reason.

Rule order (first match wins, safety first):
  1. person confident anywhere in the frame       -> NO_SPRAY  person_detected
  2. animal confident anywhere in the frame       -> NO_SPRAY  animal_detected
  3. outside the geofence                         -> NO_SPRAY  outside_geofence
  4. image blurry or overexposed                  -> UNCERTAIN poor_image
  5. footprint mostly "can't tell" pixels         -> UNCERTAIN shadow_uncertain (if shaded)
                                                             low_confidence   (otherwise)
  6. not enough tea in the footprint              -> NO_SPRAY  non_tea_surface
  7. tea confidence below tea_spray_conf          -> UNCERTAIN low_confidence
  8. otherwise                                    -> SPRAY     tea_confident

The whole frame is the safety buffer: a person anywhere in view stops the spray.
Only the centre footprint (under the nozzle) decides whether there is tea.

SprayStateMachine adds "fast OFF, slow ON" over consecutive frames.
"""
from dataclasses import dataclass

import numpy as np

from src.components.c1_spray_detection.constants import NO_SPRAY, SPRAY, UNCERTAIN
from src.components.c1_spray_detection.core.landcover import LandCoverResult, Roi
from src.components.c1_spray_detection.core.quality import ImageQuality
from src.components.c1_spray_detection.core.safety import Detection


@dataclass
class FrameDecision:
    decision: str                 # SPRAY | NO_SPRAY | UNCERTAIN
    reason: str
    confidences: dict[str, float] # tea, person, animal
    tea_fraction: float           # share of the footprint that is tea
    unsure_fraction: float        # share of the footprint the model can't tell
    shadow_fraction: float        # share of the footprint in shadow
    roi: Roi


def spray_roi(width: int, height: int, roi_frac: float) -> Roi:
    """Centre box under the nozzle (until S3 computes it from altitude)."""
    rw, rh = int(width * roi_frac), int(height * roi_frac)
    x1, y1 = (width - rw) // 2, (height - rh) // 2
    return x1, y1, x1 + rw, y1 + rh


def _max_conf(detections: list[Detection], group: str) -> float:
    return max((d.confidence for d in detections if d.group == group), default=0.0)


def decide(
    landcover: LandCoverResult,
    detections: list[Detection],
    safety_thresholds: dict,
    quality: ImageQuality,
    shadow_mask: np.ndarray | None,
    settings: dict,
    geofence_ok: bool = True,
) -> FrameDecision:
    height, width = landcover.tea_prob.shape
    roi = spray_roi(width, height, settings["roi_frac"])
    x1, y1, x2, y2 = roi

    person = _max_conf(detections, "person")
    animal = _max_conf(detections, "animal")
    tea_fraction = landcover.fraction("tea", roi)
    tea_conf = landcover.tea_confidence(roi)
    unsure = ~(landcover.masks["tea"] | landcover.masks["non_tea"])
    unsure_fraction = float(unsure[y1:y2, x1:x2].mean())
    shadow_fraction = (float((shadow_mask[y1:y2, x1:x2] > 0).mean())
                       if shadow_mask is not None else 0.0)

    def result(decision: str, reason: str) -> FrameDecision:
        return FrameDecision(
            decision=decision, reason=reason,
            confidences={"tea": round(tea_conf, 3), "person": round(person, 3),
                         "animal": round(animal, 3)},
            tea_fraction=round(tea_fraction, 3),
            unsure_fraction=round(unsure_fraction, 3),
            shadow_fraction=round(shadow_fraction, 3),
            roi=roi,
        )

    if person >= safety_thresholds["person"]:
        return result(NO_SPRAY, "person_detected")
    if animal >= safety_thresholds["animal"]:
        return result(NO_SPRAY, "animal_detected")
    if not geofence_ok:
        return result(NO_SPRAY, "outside_geofence")
    if not quality.ok:
        return result(UNCERTAIN, "poor_image")
    if unsure_fraction > settings["max_unsure_fraction"]:
        reason = "shadow_uncertain" if shadow_fraction > 0.5 else "low_confidence"
        return result(UNCERTAIN, reason)
    if tea_fraction < settings["tea_min_fraction"]:
        return result(NO_SPRAY, "non_tea_surface")
    if tea_conf < settings["tea_spray_conf"]:
        return result(UNCERTAIN, "low_confidence")
    return result(SPRAY, "tea_confident")


class SprayStateMachine:
    """Fast OFF, slow ON: any non-SPRAY frame turns the pump off at once;
    the pump turns on only after `on_frames` SPRAY frames in a row."""

    def __init__(self, on_frames: int):
        self.on_frames = on_frames
        self.streak = 0
        self.pump_on = False

    def update(self, decision: str) -> bool:
        if decision == SPRAY:
            self.streak += 1
            if self.streak >= self.on_frames:
                self.pump_on = True
        else:
            self.streak = 0
            self.pump_on = False
        return self.pump_on