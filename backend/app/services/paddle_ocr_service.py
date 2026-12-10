from threading import Lock
from typing import List, Tuple
import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

_ocr_instance = None
_ocr_lock = Lock()


def get_ocr_engine() -> RapidOCR:
    """Return a singleton RapidOCR (ONNX-based PaddleOCR) instance."""
    global _ocr_instance
    if _ocr_instance is None:
        with _ocr_lock:
            if _ocr_instance is None:
                _ocr_instance = RapidOCR()
    return _ocr_instance


def _prepare_cell_for_ocr(
    cell_img: np.ndarray, min_height: int = 48, pad: int = 10, enhance: bool = False
) -> np.ndarray:
    """Upscale small cell crops, optionally boost contrast, and add white padding."""
    img = cell_img
    if len(img.shape) == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)

    h, w = img.shape[:2]
    if h > 0 and h < min_height:
        scale = min_height / float(h)
        img = cv2.resize(
            img, (max(1, int(round(w * scale))), min_height), interpolation=cv2.INTER_CUBIC
        )

    if enhance:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4))
        gray = clahe.apply(gray)
        img = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)

    if pad > 0:
        img = cv2.copyMakeBorder(
            img, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(255, 255, 255)
        )
    return img


def _run_rec_or_det(engine: RapidOCR, img: np.ndarray) -> Tuple[str, float]:
    """Run recognition-only first, falling back to full det+rec if needed."""
    res, _ = engine(img, use_det=False, use_cls=False, use_rec=True)
    if res:
        texts = [r[0].strip() for r in res if r[0].strip()]
        scores = [float(r[1]) for r in res if r[0].strip()]
        if texts:
            return " ".join(texts), min(scores)

    det_res, _ = engine(img)
    if not det_res:
        return "", 0.0
    texts = [item[1].strip() for item in det_res if item[1].strip()]
    scores = [float(item[2]) for item in det_res if item[1].strip()]
    if not texts:
        return "", 0.0
    return " ".join(texts), min(scores)


def ocr_full_region(img: np.ndarray) -> List[Tuple[str, float, List[List[float]]]]:
    """Run full detection + recognition on an image region (e.g., page header)."""
    engine = get_ocr_engine()
    result, _ = engine(img)
    if not result:
        return []
    return [(item[1], float(item[2]), item[0]) for item in result]


def ocr_single_cell(cell_img: np.ndarray) -> Tuple[str, float]:
    """Run CPU-optimized recognition on a cropped single-line table cell."""
    if cell_img is None or cell_img.size == 0:
        return "", 0.0
    engine = get_ocr_engine()

    prep = _prepare_cell_for_ocr(cell_img, min_height=48, pad=10, enhance=False)
    text, conf = _run_rec_or_det(engine, prep)

    # Second pass with CLAHE contrast enhancement if empty or low confidence
    if not text or conf < 0.85:
        prep_enh = _prepare_cell_for_ocr(cell_img, min_height=56, pad=12, enhance=True)
        enh_text, enh_conf = _run_rec_or_det(engine, prep_enh)
        if enh_text and (not text or enh_conf > conf):
            return enh_text, enh_conf

    return text, conf
