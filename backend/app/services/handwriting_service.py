import re
from typing import Tuple
import cv2
import numpy as np

from app.services.oxr_service import is_oxr_enabled, parse_cell_with_oxr
from app.services.paddle_ocr_service import get_ocr_engine


_CHAR_DIGIT_MAP = str.maketrans({
    "G": "6", "g": "6", "b": "6",
    "O": "0", "o": "0", "Q": "0", "D": "0",
    "I": "1", "l": "1", "|": "1", "i": "1",
    "Z": "2", "z": "2",
    "S": "5", "s": "5",
    "B": "8",
    "q": "9",
})


def _preprocess_handwriting_crop(crop: np.ndarray) -> np.ndarray:
    """Clean cell crop for handwriting recognition."""
    if crop is None or crop.size == 0:
        return crop
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if len(crop.shape) == 3 else crop
    # Slight contrast boost
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4))
    enhanced = clahe.apply(gray)
    return cv2.cvtColor(enhanced, cv2.COLOR_GRAY2BGR)


def normalize_time_string(raw_text: str, default_period: str = "") -> Tuple[str, bool, str]:
    """
    Normalize handwritten time text.
    Returns (normalized_time, is_ambiguous, note).
    Never invents missing hour/minute digits.
    """
    s = raw_text.strip()
    if not s:
        return "", True, "Empty time cell"

    # Remove surrounding brackets/noise
    cleaned = re.sub(r"[\[\]\(\)_~]", "", s).strip()
    # Check if AM/PM is explicitly present
    period = default_period
    m_ampm = re.search(r"\b(AM|PM)\b", cleaned, re.IGNORECASE)
    if m_ampm:
        period = m_ampm.group(1).upper()
        cleaned = re.sub(r"\b(AM|PM)\b", "", cleaned, flags=re.IGNORECASE).strip()

    had_char_sub = False
    # Replace '!' or 'i' between digit-like chars with ':'
    cleaned_colon = re.sub(r"(?<=[0-9GOolI])[!i](?=[0-9GOolI])", ":", cleaned)
    if cleaned_colon != cleaned:
        had_char_sub = True
    mapped = cleaned_colon.translate(_CHAR_DIGIT_MAP)
    if mapped != cleaned_colon:
        had_char_sub = True

    # Extract digits and colon/dot separators
    mapped = mapped.replace(".", ":").replace(";", ":").replace(" ", "")

    # Case 1: H:MM or HH:MM
    m = re.match(r"^(\d{1,2}):(\d{2})$", mapped)
    if m:
        hr, mn = int(m.group(1)), int(m.group(2))
        if 1 <= hr <= 12 and 0 <= mn <= 59:
            out = f"{hr}:{mn:02d}"
            if period:
                out = f"{out} {period}"
            note = "Substituted ambiguous handwritten char" if had_char_sub else ""
            return out, had_char_sub, note

    # Case 2: 3 or 4 digits without colon, e.g. 630 -> 6:30, 710 -> 7:10
    m2 = re.match(r"^(\d{3,4})$", mapped)
    if m2:
        digits = m2.group(1)
        hr = int(digits[:-2])
        mn = int(digits[-2:])
        if 1 <= hr <= 12 and 0 <= mn <= 59:
            out = f"{hr}:{mn:02d}"
            if period:
                out = f"{out} {period}"
            return out, True, "Inserted missing colon in time"

    # Case 3: Missing hour like ':12' -> DO NOT invent hour!
    return raw_text.strip(), True, f"Unreadable or incomplete time '{raw_text.strip()}'"


def normalize_role_string(raw_text: str) -> Tuple[str, bool]:
    s = re.sub(r"[^A-Za-z]", "", raw_text or "").upper()
    if not s:
        return "", True
    if s in ("RDM", "ROM", "BDM", "RDN"):
        return "RDM", s != "RDM"
    if s in ("INV", "NV", "IN", "IMV", "MV", "LNV"):
        return "INV", s != "INV"
    if "RDM" in s:
        return "RDM", True
    if "INV" in s or "NV" in s:
        return "INV", True
    return raw_text.strip().upper(), True


def recognize_handwritten_time(crop: np.ndarray, default_period: str = "") -> Tuple[str, float, bool, str]:
    """Recognize handwritten In/Out time from a cropped cell."""
    prep = _preprocess_handwriting_crop(crop)
    engine = get_ocr_engine()
    res, _ = engine(prep, use_det=False, use_cls=False, use_rec=True)
    if not res:
        # Fallback with detection enabled
        res_det, _ = engine(prep)
        if not res_det:
            return "", 0.0, True, "No text detected in time cell"
        raw = " ".join([r[1] for r in res_det])
        conf = min([float(r[2]) for r in res_det])
    else:
        raw = " ".join([r[0] for r in res])
        conf = min([float(r[1]) for r in res])

    norm_time, is_ambig, note = normalize_time_string(raw, default_period=default_period)
    if is_ambig and is_oxr_enabled():
        oxr_raw = parse_cell_with_oxr(prep)
        if oxr_raw:
            oxr_norm, oxr_ambig, oxr_note = normalize_time_string(oxr_raw, default_period=default_period)
            if not oxr_ambig:
                return oxr_norm, 0.88, False, "Verified via self-hosted OXR"
            norm_time, is_ambig, note = oxr_norm, oxr_ambig, oxr_note
    if is_ambig:
        conf = min(conf, 0.72)
    return norm_time, round(conf, 3), is_ambig, note


def recognize_handwritten_role(crop: np.ndarray) -> Tuple[str, float, bool]:
    """Recognize handwritten Role (RDM/INV) from a cropped cell."""
    prep = _preprocess_handwriting_crop(crop)
    engine = get_ocr_engine()
    res, _ = engine(prep, use_det=False, use_cls=False, use_rec=True)
    if not res:
        return "", 0.0, True
    raw = " ".join([r[0] for r in res])
    conf = min([float(r[1]) for r in res])
    role, is_ambig = normalize_role_string(raw)
    if is_ambig:
        conf = min(conf, 0.70)
    return role, round(conf, 3), is_ambig
