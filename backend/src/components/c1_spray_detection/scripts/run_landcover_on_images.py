"""Run the land-cover model on a folder of images.

Saves, for every image, one side-by-side picture:
    original | tea (green) / non-tea (red) | tea probability heat map
and a CSV with tea fraction and confidence, plus how the tea fraction
inside shadows changes when the shadow enhancement is applied first.

Run inside the backend container:
    python -m src.components.c1_spray_detection.scripts.run_landcover_on_images \
        --source data/samples --out data/outputs/landcover
"""
import argparse
import csv
import time
from pathlib import Path

import cv2
import numpy as np

from src.components.c1_spray_detection.constants import LANDCOVER, SHADOW
from src.components.c1_spray_detection.core.landcover import get_landcover_model
from src.components.c1_spray_detection.core.shadow import detect_shadow_adaptive, enhance

IMAGE_TYPES = {".jpg", ".jpeg", ".png"}
PANEL_WIDTH = 640


def overlay(image: np.ndarray, masks: dict) -> np.ndarray:
    out = image.copy()
    for name, colour in (("tea", (0, 255, 0)), ("non_tea", (0, 0, 255))):
        m = masks[name]
        out[m] = (0.6 * out[m] + 0.4 * np.array(colour)).astype(np.uint8)
    return out


def heatmap(prob: np.ndarray) -> np.ndarray:
    return cv2.applyColorMap((prob * 255).astype(np.uint8), cv2.COLORMAP_JET)


def panel(images: list[np.ndarray], titles: list[str]) -> np.ndarray:
    tiles = []
    for img, title in zip(images, titles):
        h, w = img.shape[:2]
        tile = cv2.resize(img, (PANEL_WIDTH, int(h * PANEL_WIDTH / w)))
        cv2.putText(tile, title, (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
        tiles.append(tile)
    return np.hstack(tiles)


def main(source: Path, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    model = get_landcover_model(LANDCOVER)
    images = sorted(p for p in source.iterdir() if p.suffix.lower() in IMAGE_TYPES)
    rows = []

    for path in images:
        image = cv2.imread(str(path))
        if image is None:
            print(f"Skipped (unreadable): {path.name}")
            continue

        start = time.perf_counter()
        result = model.predict(image)
        ms = (time.perf_counter() - start) * 1000

        # Same model on the shadow-enhanced image: does tea inside shadows change?
        shadow = detect_shadow_adaptive(image, SHADOW)
        in_shadow = shadow.mask > 0
        tea_before = tea_after = None
        if in_shadow.any():
            enhanced_result = model.predict(enhance(image, shadow.mask, SHADOW))
            tea_before = round(float(result.masks["tea"][in_shadow].mean()), 3)
            tea_after = round(float(enhanced_result.masks["tea"][in_shadow].mean()), 3)

        cv2.imwrite(str(out_dir / f"{path.stem}_landcover.jpg"), panel(
            [image, overlay(image, result.masks), heatmap(result.tea_prob)],
            ["original",
             f"tea {result.fraction('tea'):.0%} (green) / non-tea (red)",
             f"tea probability ({result.model})"],
        ))
        rows.append({"image": path.name,
                     "tea_fraction": round(result.fraction("tea"), 3),
                     "tea_confidence": round(result.tea_confidence(), 3),
                     "shadow_ratio": shadow.ratio,
                     "tea_in_shadow_before": tea_before,
                     "tea_in_shadow_after": tea_after,
                     "notes": "; ".join(result.notes),
                     "ms": round(ms, 1)})

    fields = ["image", "tea_fraction", "tea_confidence", "shadow_ratio",
              "tea_in_shadow_before", "tea_in_shadow_after", "notes", "ms"]
    with open(out_dir / "landcover_summary.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Images        : {len(rows)}")
    if rows:
        print(f"Avg tea       : {sum(r['tea_fraction'] for r in rows) / len(rows):.0%}")
        print(f"Avg time      : {sum(r['ms'] for r in rows) / len(rows):.0f} ms ({model.name})")
    print(f"Saved to      : {out_dir}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    main(Path(args.source), Path(args.out))