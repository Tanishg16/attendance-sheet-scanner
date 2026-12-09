from typing import Tuple
import cv2
import numpy as np


def detect_signature_presence(sign_crop: np.ndarray, min_ink_ratio: float = 0.012) -> Tuple[bool, float]:
    """
    Detect visible ink inside a cropped signature cell using OpenCV.
    Note: Presence of ink indicates a mark was made, not signature authenticity.
    """
    if sign_crop is None or sign_crop.size == 0:
        return False, 0.0

    h, w = sign_crop.shape[:2]
    # Trim inner border margin so table grid lines don't count as ink
    margin_y = max(4, int(h * 0.12))
    margin_x = max(6, int(w * 0.05))
    inner = sign_crop[margin_y:max(margin_y + 1, h - margin_y), margin_x:max(margin_x + 1, w - margin_x)]
    if inner.size == 0:
        return False, 0.0

    gray = cv2.cvtColor(inner, cv2.COLOR_BGR2GRAY) if len(inner.shape) == 3 else inner
    # Adaptive threshold to isolate ink strokes regardless of lighting
    bw = cv2.adaptiveThreshold(
        255 - gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, -12
    )
    # Remove single-pixel speckle noise
    bw = cv2.morphologyEx(bw, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))

    ink_pixels = int(np.sum(bw > 0))
    total_pixels = bw.shape[0] * bw.shape[1]
    ratio = ink_pixels / max(1, total_pixels)
    return ratio >= min_ink_ratio, round(ratio, 4)
