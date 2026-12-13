"""Run the full C1 frame analysis (safety + shadow + land cover + decision)
on a folder of images.

Saves one picture per image: original | result. The result shows land cover as
SEGMENTATION (every pixel coloured: tea / not tea / unsure), boxes only for
people and animals, the spray zone as a dashed outline, and the decision in a
coloured strip (green = SPRAY, red = NO_SPRAY, yellow = UNCERTAIN).

Run inside the backend container:
    python -m src.components.c1_spray_detection.scripts.run_decision_on_images \
        --source data/samples --out data/outputs/decision
"""
import argparse
import csv
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

from src.components.c1_spray_detection.constants import (
    DECISION,
    LANDCOVER,
    SAFETY,
    SHADOW,
)
from src.components.c1_spray_detection.core.analyzer import FrameAnalyzer
from src.components.c1_spray_detection.core.landcover import get_landcover_model
from src.components.c1_spray_detection.core.safety import SafetyDetector, draw

IMAGE_TYPES = {".jpg", ".jpeg", ".png"}
PANEL_WIDTH = 800
DECISION_COLOURS = {"SPRAY": (0, 200, 0), "NO_SPRAY": (0, 0, 255),
                    "UNCERTAIN": (0, 220, 255)}                       # BGR
CLASS_COLOURS = {"tea": (0, 255, 0), "non_tea": (0, 0, 255)}          # BGR
UNSURE_COLOUR = (0, 255, 255)                                         # yellow


def segmentation_overlay(image, landcover):
    """Colour every pixel by its land-cover class (segmentation, not boxes)."""
    out = image.copy()
    for name, colour in CLASS_COLOURS.items():
        m = landcover.masks.get(name)
        if m is not None and m.any():
            out[m] = (0.55 * out[m] + 0.45 * np.array(colour)).astype(np.uint8)
    unsure = ~np.logical_or.reduce(list(landcover.masks.values()))
    if unsure.any():
        out[unsure] = (0.55 * out[unsure] + 0.45 * np.array(UNSURE_COLOUR)).astype(np.uint8)
    return out


def annotate(image, analysis):
    """Segmentation for land cover, boxes only for people/animals,
    a thin dashed outline for the spray zone under the nozzle."""
    d = analysis.decision
    out = segmentation_overlay(image, analysis.landcover)
    out = draw(out, analysis.detections)                 # person/animal boxes

    x1, y1, x2, y2 = d.roi                               # spray zone: thin dashed line
    thick = max(2, image.shape[1] // 600)
    dash = max(10, image.shape[1] // 80)
    for x in range(x1, x2, dash * 2):
        cv2.line(out, (x, y1), (min(x + dash, x2), y1), (255, 255, 255), thick)
        cv2.line(out, (x, y2), (min(x + dash, x2), y2), (255, 255, 255), thick)
    for y in range(y1, y2, dash * 2):
        cv2.line(out, (x1, y), (x1, min(y + dash, y2)), (255, 255, 255), thick)
        cv2.line(out, (x2, y), (x2, min(y + dash, y2)), (255, 255, 255), thick)
    return out


def banner(tile, analysis):
    """Decision strip on top of the result picture."""
    d = analysis.decision
    strip = np.zeros((48, tile.shape[1], 3), dtype=np.uint8)
    strip[:] = DECISION_COLOURS[d.decision]
    text = (f"{d.decision} - {d.reason} | tea {d.tea_fraction:.0%} "
            f"conf {d.confidences['tea']:.2f} | shadow {d.shadow_fraction:.0%}")
    cv2.putText(strip, text, (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0), 2)
    return np.vstack([strip, tile])


def side_by_side(image, analysis):
    """original | segmentation result, with a legend under both."""
    h, w = image.shape[:2]
    size = (PANEL_WIDTH, int(h * PANEL_WIDTH / w))
    left = cv2.resize(image, size)
    right = cv2.resize(annotate(image, analysis), size)
    blank = np.zeros((48, PANEL_WIDTH, 3), dtype=np.uint8)
    cv2.putText(blank, "original", (10, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    top = np.hstack([np.vstack([blank, left]), banner(right, analysis)])

    legend = np.full((40, top.shape[1], 3), 30, dtype=np.uint8)
    items = [("tea", CLASS_COLOURS["tea"]), ("not tea", CLASS_COLOURS["non_tea"]),
             ("unsure", UNSURE_COLOUR), ("person/animal = box", (0, 0, 255)),
             ("spray zone = dashed", (255, 255, 255))]
    x = 10
    for label, colour in items:
        cv2.rectangle(legend, (x, 12), (x + 18, 30), colour, -1)
        cv2.putText(legend, label, (x + 24, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)
        x += 40 + 11 * len(label)
    return np.vstack([top, legend])


def main(source: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    analyzer = FrameAnalyzer(SafetyDetector(SAFETY), get_landcover_model(LANDCOVER),
                             SHADOW, DECISION)
    images = sorted(p for p in source.iterdir() if p.suffix.lower() in IMAGE_TYPES)
    rows = []

    for path in images:
        image = cv2.imread(str(path))
        if image is None:
            print(f"Skipped (unreadable): {path.name}")
            continue
        a = analyzer.analyse(image)
        d = a.decision
        cv2.imwrite(str(out_dir / f"{path.stem}_decision.jpg"), side_by_side(image, a))
        rows.append({"image": path.name, "decision": d.decision, "reason": d.reason,
                     "tea_fraction": d.tea_fraction, "tea_conf": d.confidences["tea"],
                     "person_conf": d.confidences["person"],
                     "animal_conf": d.confidences["animal"],
                     "unsure_fraction": d.unsure_fraction,
                     "shadow_fraction": d.shadow_fraction,
                     "sharpness": a.quality.sharpness,
                     "total_ms": a.timings_ms["total"]})

    with open(out_dir / "decision_summary.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ["image"])
        writer.writeheader()
        writer.writerows(rows)

    print(f"Images    : {len(rows)}")
    print(f"Decisions : {dict(Counter(r['decision'] for r in rows))}")
    print(f"Reasons   : {dict(Counter(r['reason'] for r in rows))}")
    if rows:
        print(f"Avg time  : {sum(r['total_ms'] for r in rows) / len(rows):.0f} ms per frame")
    print(f"Saved to  : {out_dir}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    main(Path(args.source), Path(args.out))