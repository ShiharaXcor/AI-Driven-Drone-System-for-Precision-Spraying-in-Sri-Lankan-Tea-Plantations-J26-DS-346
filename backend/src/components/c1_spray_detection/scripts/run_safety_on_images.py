"""Run the safety detector on a folder of images and save the results.

Run inside the backend container:
    python -m src.components.c1_spray_detection.scripts.run_safety_on_images \
        --source data/samples --out data/outputs/safety
"""
import argparse
import csv
import time
from pathlib import Path

import cv2

from src.components.c1_spray_detection.constants import SAFETY
from src.components.c1_spray_detection.core.safety import SafetyDetector, draw

IMAGE_TYPES = {".jpg", ".jpeg", ".png"}


def main(source: Path, out_dir: Path) -> None:
    detector = SafetyDetector(SAFETY)
    out_dir.mkdir(parents=True, exist_ok=True)

    images = sorted(p for p in source.iterdir() if p.suffix.lower() in IMAGE_TYPES)
    rows, hazard_images, total_ms = [], 0, 0.0

    for path in images:
        image = cv2.imread(str(path))
        if image is None:
            print(f"Skipped (unreadable): {path.name}")
            continue

        start = time.perf_counter()
        detections = detector.detect(image)
        total_ms += (time.perf_counter() - start) * 1000

        hazard = detector.is_hazard(detections)
        hazard_images += hazard
        for d in detections:
            rows.append({"image": path.name, "group": d.group, "label": d.label,
                         "confidence": round(d.confidence, 3), "bbox": d.bbox,
                         "hazard_image": hazard})
        if detections:
            cv2.imwrite(str(out_dir / path.name), draw(image, detections))

    with open(out_dir / "detections.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["image", "group", "label",
                                               "confidence", "bbox", "hazard_image"])
        writer.writeheader()
        writer.writerows(rows)

    n = len(images)
    print(f"Images        : {n}")
    print(f"Detections    : {len(rows)}")
    print(f"Hazard images : {hazard_images} (would be NO_SPRAY)")
    if n:
        print(f"Avg time/image: {total_ms / n:.0f} ms on {SAFETY['device']}")
    print(f"Saved to      : {out_dir}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    main(Path(args.source), Path(args.out))