import os
import sys
from pathlib import Path
from threading import Lock
from typing import List, Tuple
import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

_ocr_instance = None
_ocr_lock = Lock()
_BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
_DEFAULT_EN_REC_MODEL = _BUNDLE_ROOT / "models" / "en_PP-OCRv3_rec_infer.onnx"


def is_english_rec_model_active() -> bool:
    """Return True if the lightweight English-only ONNX recognition model is available."""
    custom_rec = os.getenv("RAPIDOCR_REC_MODEL_PATH", "").strip()
    rec_path = Path(custom_rec) if custom_rec else _DEFAULT_EN_REC_MODEL
    return rec_path.is_file()


def get_ocr_engine() -> RapidOCR:
    """Return a singleton RapidOCR instance (preferring lightweight English-only rec model if present)."""
    global _ocr_instance
    if _ocr_instance is None:
        with _ocr_lock:
            if _ocr_instance is None:
                custom_rec = os.getenv("RAPIDOCR_REC_MODEL_PATH", "").strip()
                rec_path = Path(custom_rec) if custom_rec else _DEFAULT_EN_REC_MODEL
                if rec_path.is_file():
                    _ocr_instance = RapidOCR(rec_model_path=str(rec_path))
                else:
                    _ocr_instance = RapidOCR()
    return _ocr_instance


def has_cell_ink(cell_img: np.ndarray, min_pixels: int = 8) -> bool:
    """Fast check for whether a cell contains any foreground text/ink pixels (handles tinted backgrounds)."""
    if cell_img is None or cell_img.size == 0:
        return False
    gray = cv2.cvtColor(cell_img, cv2.COLOR_BGR2GRAY) if len(cell_img.shape) == 3 else cell_img
    h, w = gray.shape[:2]
    # Ignore 3px edges so table border lines aren't mistaken for text
    inner = gray[3:max(4, h - 3), 3:max(4, w - 3)] if h > 8 and w > 8 else gray
    bg = float(np.percentile(inner, 75))
    return int(np.count_nonzero(inner < (bg - 22.0))) >= min_pixels


def _trim_whitespace(img: np.ndarray, margin: int = 4) -> np.ndarray:
    """Trim excess white margins around cell text so wide cells don't squish small text during recognition."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if len(img.shape) == 3 else img
    mask = gray < 235
    coords = np.argwhere(mask)
    if coords.size == 0:
        return img
    y0, x0 = coords.min(axis=0)
    y1, x1 = coords.max(axis=0) + 1
    h, w = gray.shape[:2]
    y0 = max(0, int(y0) - margin)
    x0 = max(0, int(x0) - margin)
    y1 = min(h, int(y1) + margin)
    x1 = min(w, int(x1) + margin)
    if y1 <= y0 or x1 <= x0:
        return img
    return img[y0:y1, x0:x1]


def _prepare_cell_for_ocr(
    cell_img: np.ndarray, min_height: int = 48, pad: int = 10, enhance: bool = False, trim: bool = False
) -> np.ndarray:
    """Upscale small cell crops, optionally trim margins, boost contrast, and add white padding."""
    img = _trim_whitespace(cell_img) if trim else cell_img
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

    det_res, _ = engine(img, use_det=True, use_cls=False, use_rec=True)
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
    result, _ = engine(img, use_det=True, use_cls=False, use_rec=True)
    if not result:
        return []
    return [(item[1], float(item[2]), item[0]) for item in result]


def ocr_single_cell(cell_img: np.ndarray) -> Tuple[str, float]:
    """Run CPU-optimized recognition on a cropped single-line table cell."""
    if cell_img is None or cell_img.size == 0 or not has_cell_ink(cell_img):
        return "", 0.0
    engine = get_ocr_engine()

    prep = _prepare_cell_for_ocr(cell_img, min_height=48, pad=10, enhance=False)
    text, conf = _run_rec_or_det(engine, prep)

    # Second pass with CLAHE contrast enhancement if empty or low confidence
    if not text or conf < 0.85:
        prep_enh = _prepare_cell_for_ocr(cell_img, min_height=56, pad=12, enhance=True)
        enh_text, enh_conf = _run_rec_or_det(engine, prep_enh)
        if enh_text and (not text or enh_conf > conf):
            text, conf = enh_text, enh_conf

    # Third pass: trim excess whitespace on wide/faint cells if still empty or weak confidence
    if not text or conf < 0.78:
        prep_trim = _prepare_cell_for_ocr(cell_img, min_height=56, pad=12, enhance=True, trim=True)
        trim_text, trim_conf = _run_rec_or_det(engine, prep_trim)
        if trim_text and (not text or trim_conf > conf):
            return trim_text, trim_conf

    return text, conf
