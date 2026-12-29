"""Loads the trained maturity model and classifies one BGR image."""
from pathlib import Path

import cv2
import timm
import torch
from PIL import Image
from torchvision import transforms

from src.components.c4_maturity import constants as C


def centre_crop(image, frac: float):
    """Keep the centre `frac` x `frac` of the frame (1.0 = whole frame)."""
    if frac >= 1.0:
        return image
    h, w = image.shape[:2]
    ch, cw = max(1, int(h * frac)), max(1, int(w * frac))
    top, left = (h - ch) // 2, (w - cw) // 2
    return image[top:top + ch, left:left + cw]


class MaturityClassifier:
    def __init__(self, checkpoint: Path, device: str = "cpu"):
        self.device = torch.device(device)
        ckpt = torch.load(checkpoint, map_location=self.device)
        self.classes = list(ckpt["classes"])
        self.model = timm.create_model(ckpt["model"], pretrained=False,
                                       num_classes=len(self.classes))
        self.model.load_state_dict(ckpt["state_dict"])
        self.model.to(self.device).eval()
        self.version = ckpt.get("version", f"{ckpt['model']}:{Path(checkpoint).stem}")
        self.tf = transforms.Compose([
            transforms.Resize((C.IMG_SIZE, C.IMG_SIZE)),
            transforms.ToTensor(),
            transforms.Normalize(C.MEAN, C.STD),
        ])

    @torch.no_grad()
    def predict(self, image_bgr) -> dict:
        crop = centre_crop(image_bgr, C.ROI_FRAC)
        pil = Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
        probs = torch.softmax(self.model(self.tf(pil).unsqueeze(0).to(self.device)), dim=1)[0]
        best = int(probs.argmax())
        return {"maturity": self.classes[best],
                "confidence": round(float(probs[best]), 4),
                "probs": {c: round(float(p), 4) for c, p in zip(self.classes, probs)}}