"""
Model 1: person and animal detection for spray safety.
Version A uses COCO-pretrained YOLO weights (no training needed).
Later, fine-tuned weights are loaded by changing SAFETY["model"] in constants.py.
"""
from dataclasses import dataclass

import cv2
import numpy as np

PERSON_ID = 0
ANIMAL_IDS = (14, 15, 16, 17, 18, 19, 20, 21, 22, 23)  # bird ... giraffe in COCO
SAFETY_CLASS_IDS = (PERSON_ID, *ANIMAL_IDS)
COLORS = {"person": (0, 0, 255), "animal": (0, 165, 255)}  # BGR: red, orange


@dataclass
class Detection:
    group: str                       # "person" or "animal"
    label: str                       # COCO name, e.g. "dog"
    confidence: float
    bbox: tuple[int, int, int, int]  # x1, y1, x2, y2 in pixels

    @property
    def center(self) -> tuple[int, int]:
        x1, y1, x2, y2 = self.bbox
        return (x1 + x2) // 2, (y1 + y2) // 2


def is_hazard(detections: list[Detection], thresholds: dict) -> bool:
    """True if any person/animal is confident enough to stop spraying."""
    return any(d.confidence >= thresholds[d.group] for d in detections)


def draw(image_bgr: np.ndarray, detections: list[Detection]) -> np.ndarray:
    """Return a copy of the image with boxes and labels drawn."""
    out = image_bgr.copy()
    for d in detections:
        x1, y1, x2, y2 = d.bbox
        color = COLORS[d.group]
        cv2.rectangle(out, (x1, y1), (x2, y2), color, 2)
        cv2.putText(out, f"{d.group} {d.confidence:.2f}", (x1, max(y1 - 6, 12)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
    return out


class SafetyDetector:
    def __init__(self, settings: dict):
        from ultralytics import YOLO  # imported here so tests don't need the model
        self.model = YOLO(settings["model"])
        self.imgsz = settings["imgsz"]
        self.device = settings["device"]
        self.conf_min = settings["conf_min"]
        self.thresholds = settings["thresholds"]

    def detect(self, image_bgr: np.ndarray) -> list[Detection]:
        """Run the model on one image (OpenCV BGR array)."""
        result = self.model.predict(
            image_bgr,
            classes=list(SAFETY_CLASS_IDS),
            conf=self.conf_min,
            imgsz=self.imgsz,
            device=self.device,
            verbose=False,
        )[0]

        detections = []
        for box in result.boxes:
            class_id = int(box.cls)
            x1, y1, x2, y2 = (int(v) for v in box.xyxy[0].tolist())
            detections.append(Detection(
                group="person" if class_id == PERSON_ID else "animal",
                label=result.names[class_id],
                confidence=float(box.conf),
                bbox=(x1, y1, x2, y2),
            ))
        return detections

    def is_hazard(self, detections: list[Detection]) -> bool:
        return is_hazard(detections, self.thresholds)