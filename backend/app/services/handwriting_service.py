import re
from typing import Tuple
import cv2
import numpy as np

from app.services.oxr_service import is_oxr_enabled, parse_cell_with_oxr
from app.services.paddle_ocr_service import _run_rec_or_det, get_ocr_engine, has_cell_ink


_CHAR_DIGIT_MAP = str.maketrans({
    "G": "6", "g": "6", "b": "6",
    "O": "0", "o": "0", "Q": "0", "D": "0",
    "I": "1", "l": "1", "|": "1", "i": "1",
    "Z": "2", "z": "2",
    "S": "5", "s": "5",
    "B": "8",
    "q": "9",
})


def _upscale_and_pad(gray: np.ndarray, min_height: int = 64, pad: int = 12) -> np.ndarray:
    """Upscale small grayscale crops and add a white border so edge strokes aren't clipped."""
    h, w = gray.shape[:2]
    if h > 0 and h < min_height:
        scale = min_height / float(h)
        gray = cv2.resize(
            gray, (max(1, int(round(w * scale))), min_height), interpolation=cv2.INTER_CUBIC
        )
    if pad > 0:
        gray = cv2.copyMakeBorder(
            gray, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=255
        )
    return gray


def _preprocess_handwriting_crop(crop: np.ndarray) -> np.ndarray:
    """Clean cell crop for handwriting recognition using upscaling, CLAHE, and padding."""
    if crop is None or crop.size == 0:
        return crop
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if len(crop.shape) == 3 else crop
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4))
    enhanced = clahe.apply(gray)
    prepared = _upscale_and_pad(enhanced, min_height=64, pad=12)
    return cv2.cvtColor(prepared, cv2.COLOR_GRAY2BGR)


def _preprocess_handwriting_binarized(crop: np.ndarray) -> np.ndarray:
    """Second-pass binarized crop to rescue faint or broken pen strokes."""
    if crop is None or crop.size == 0:
        return crop
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if len(crop.shape) == 3 else crop
    prepared = _upscale_and_pad(gray, min_height=64, pad=0)
    blurred = cv2.GaussianBlur(prepared, (3, 3), 0)
    binary = cv2.adaptiveThreshold(
        blurred, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 21, 10
    )
    # Invert, lightly close broken strokes, and invert back to black-on-white
    inv = cv2.bitwise_not(binary)
    kernel = np.ones((2, 2), np.uint8)
    inv = cv2.morphologyEx(inv, cv2.MORPH_CLOSE, kernel)
    clean = cv2.bitwise_not(inv)
    clean = cv2.copyMakeBorder(clean, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
    return cv2.cvtColor(clean, cv2.COLOR_GRAY2BGR)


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
    """Recognize handwritten In/Out time from a cropped cell using multi-pass CPU OCR."""
    if crop is None or crop.size == 0 or not has_cell_ink(crop):
        return "", 0.0, True, "Empty time cell"

    engine = get_ocr_engine()
    prep = _preprocess_handwriting_crop(crop)
    raw, conf = _run_rec_or_det(engine, prep)
    norm_time, is_ambig, note = (
        normalize_time_string(raw, default_period=default_period)
        if raw
        else ("", True, "No text detected in time cell")
    )

    # Pass 2: adaptive binarized crop only if Pass 1 failed to yield a valid H:MM time or had low confidence
    has_valid_hhmm = bool(re.match(r"^\d{1,2}:\d{2}\b", norm_time))
    if not has_valid_hhmm or conf < 0.80:
        bin_prep = _preprocess_handwriting_binarized(crop)
        bin_raw, bin_conf = _run_rec_or_det(engine, bin_prep)
        if bin_raw:
            bin_norm, bin_ambig, bin_note = normalize_time_string(
                bin_raw, default_period=default_period
            )
            if not bin_ambig or (not raw and bin_conf > conf):
                norm_time, conf, is_ambig, note = bin_norm, bin_conf, bin_ambig, bin_note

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
    """Recognize handwritten Role (RDM/INV) from a cropped cell using multi-pass CPU OCR."""
    if crop is None or crop.size == 0 or not has_cell_ink(crop):
        return "", 0.0, True

    engine = get_ocr_engine()
    prep = _preprocess_handwriting_crop(crop)
    raw, conf = _run_rec_or_det(engine, prep)
    role, is_ambig = normalize_role_string(raw) if raw else ("", True)

    if is_ambig:
        bin_prep = _preprocess_handwriting_binarized(crop)
        bin_raw, bin_conf = _run_rec_or_det(engine, bin_prep)
        if bin_raw:
            bin_role, bin_ambig = normalize_role_string(bin_raw)
            if not bin_ambig or (not role and bin_conf > conf):
                role, conf, is_ambig = bin_role, bin_conf, bin_ambig

    if is_ambig and is_oxr_enabled():
        oxr_raw = parse_cell_with_oxr(prep)
        if oxr_raw:
            oxr_role, oxr_ambig = normalize_role_string(oxr_raw)
            if not oxr_ambig:
                return oxr_role, 0.88, False
            if oxr_role and not role:
                role, is_ambig = oxr_role, oxr_ambig

    if is_ambig:
        conf = min(conf, 0.70)
    return role, round(conf, 3), is_ambig
