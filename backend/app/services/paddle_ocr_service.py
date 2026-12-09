from threading import Lock
from typing import List, Tuple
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


def ocr_full_region(img: np.ndarray) -> List[Tuple[str, float, List[List[float]]]]:
    """Run full detection + recognition on an image region (e.g., page header)."""
    engine = get_ocr_engine()
    result, _ = engine(img)
    if not result:
        return []
    return [(item[1], float(item[2]), item[0]) for item in result]


def ocr_single_cell(cell_img: np.ndarray) -> Tuple[str, float]:
    """Run fast recognition-only OCR on a cropped single-line table cell."""
    if cell_img is None or cell_img.size == 0:
        return "", 0.0
    engine = get_ocr_engine()
    res, _ = engine(cell_img, use_det=False, use_cls=False, use_rec=True)
    if not res:
        return "", 0.0
    texts = [r[0].strip() for r in res if r[0].strip()]
    scores = [float(r[1]) for r in res if r[0].strip()]
    if not texts:
        return "", 0.0
    return " ".join(texts), min(scores)
