from typing import Tuple
import cv2
import numpy as np


def deskew_image(img: np.ndarray) -> Tuple[np.ndarray, float]:
    """Detect and correct page skew using horizontal table lines."""
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    bw = cv2.adaptiveThreshold(255 - gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 15, -3)
    h_skel = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (w // 18, 1)))
    lines = cv2.HoughLinesP(h_skel, 1, np.pi / 180, threshold=80, minLineLength=w // 5, maxLineGap=25)
    angles = []
    if lines is not None:
        for l in lines:
            x1, y1, x2, y2 = l.flatten()[:4]
            ang = np.degrees(np.arctan2(y2 - y1, x2 - x1))
            if abs(ang) < 5.0:
                angles.append(ang)
    skew = float(np.median(angles)) if angles else 0.0
    if abs(skew) > 0.08:
        M = cv2.getRotationMatrix2D((w / 2, h / 2), skew, 1.0)
        img = cv2.warpAffine(img, M, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return img, skew


def enhance_contrast(img: np.ndarray) -> np.ndarray:
    """Apply subtle CLAHE contrast enhancement on luminance channel."""
    lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
    l_ch, a_ch, b_ch = cv2.split(lab)
    clahe = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(8, 8))
    cl = clahe.apply(l_ch)
    merged = cv2.merge((cl, a_ch, b_ch))
    return cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)
