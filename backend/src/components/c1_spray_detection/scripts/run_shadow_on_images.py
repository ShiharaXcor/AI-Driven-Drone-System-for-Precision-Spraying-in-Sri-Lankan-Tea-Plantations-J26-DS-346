"""Run both shadow detectors + enhancement on a folder of images.

Saves, for every image, one side-by-side picture:
    original | baseline mask | adaptive mask | enhanced (mask-guided)
and a CSV with shadow ratios and levels (useful to pick light/dark
shadow images for labelling and for the shadow ground-truth test set).

Run inside the backend container:
    python -m src.components.c1_spray_detection.scripts.run_shadow_on_images \
        --source data/samples --out data/outputs/shadow
"""
import argparse
import csv
import time
from pathlib import Path

import cv2
import numpy as np

from src.components.c1_spray_detection.constants import SHADOW
from src.components.c1_spray_detection.core.shadow import (
    detect_shadow_adaptive,
    detect_shadow_baseline,
    enhance,
)

IMAGE_TYPES = {".jpg", ".jpeg", ".png"}
PANEL_WIDTH = 640  # width of each of the 4 pictures in the side-by-side


def overlay(image: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Paint shadow pixels magenta so the mask is easy to see."""
    out = image.copy()
    out[mask > 0] = (0.5 * out[mask > 0] + 0.5 * np.array([255, 0, 255])).astype(np.uint8)
    return out


def panel(images: list[np.ndarray], titles: list[str]) -> np.ndarray:
    tiles = []
    for img, title in zip(images, titles):
        h, w = img.shape[:2]
        tile = cv2.resize(img, (PANEL_WIDTH, int(h * PANEL_WIDTH / w)))
        cv2.putText(tile, title, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        tiles.append(tile)
    return np.hstack(tiles)


def lightness_gain(before: np.ndarray, after: np.ndarray, mask: np.ndarray) -> float:
    """How much brighter the shadow got (LAB lightness, 0-255 scale)."""
    if not mask.any():
        return 0.0
    l_before = cv2.cvtColor(before, cv2.COLOR_BGR2LAB)[..., 0].astype(np.float32)
    l_after = cv2.cvtColor(after, cv2.COLOR_BGR2LAB)[..., 0].astype(np.float32)
    return float((l_after - l_before)[mask > 0].mean())


def main(source: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    images = sorted(p for p in source.iterdir() if p.suffix.lower() in IMAGE_TYPES)
    rows = []

    for path in images:
        image = cv2.imread(str(path))
        if image is None:
            print(f"Skipped (unreadable): {path.name}")
            continue

        start = time.perf_counter()
        adaptive = detect_shadow_adaptive(image, SHADOW)
        detect_ms = (time.perf_counter() - start) * 1000
        baseline = detect_shadow_baseline(image, SHADOW)
        enhanced = enhance(image, adaptive.mask, SHADOW)

        cv2.imwrite(str(out_dir / f"{path.stem}_shadow.jpg"), panel(
            [image, overlay(image, baseline.mask), overlay(image, adaptive.mask), enhanced],
            ["original",
             f"baseline {baseline.ratio:.0%}",
             f"adaptive {adaptive.ratio:.0%} ({adaptive.level})",
             "enhanced"],
        ))
        rows.append({"image": path.name,
                     "baseline_ratio": baseline.ratio,
                     "adaptive_ratio": adaptive.ratio,
                     "level": adaptive.level,
                     "l_gain": round(lightness_gain(image, enhanced, adaptive.mask), 1),
                     "detect_ms": round(detect_ms, 1)})

    with open(out_dir / "shadow_summary.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["image", "baseline_ratio",
                                               "adaptive_ratio", "level", "l_gain",
                                               "detect_ms"])
        writer.writeheader()
        writer.writerows(rows)

    counts = {}
    for r in rows:
        counts[r["level"]] = counts.get(r["level"], 0) + 1
    print(f"Images   : {len(rows)}")
    print(f"Levels   : {counts}")
    if rows:
        print(f"Avg time : {sum(r['detect_ms'] for r in rows) / len(rows):.0f} ms (adaptive detection)")
        shaded = [r["l_gain"] for r in rows if r["adaptive_ratio"] > 0]
        if shaded:
            print(f"Avg gain : +{sum(shaded) / len(shaded):.1f} lightness inside shadows")
    print(f"Saved to : {out_dir}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    main(Path(args.source), Path(args.out))