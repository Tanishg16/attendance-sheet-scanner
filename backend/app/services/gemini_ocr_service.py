import json
import logging
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import fitz  # PyMuPDF
import numpy as np
from pydantic import BaseModel, Field

logger = logging.getLogger("gemini_ocr")

DEFAULT_MODEL = "gemini-2.5-flash"
DEFAULT_TIMEOUT_SEC = 30.0
DEFAULT_MAX_CONCURRENT = 2
DEFAULT_MAX_IMAGE_DIM = 2000
DEFAULT_JPEG_QUALITY = 88
RETRY_STATUS_CODES = {429, 500, 503, 504}

_max_concurrent = max(1, int(os.getenv("GEMINI_OCR_MAX_CONCURRENT", str(DEFAULT_MAX_CONCURRENT))))
_gemini_semaphore = threading.Semaphore(_max_concurrent)


class GeminiAttendanceRow(BaseModel):
    serial_no: Optional[str] = Field(default=None, description="Row serial number if visible")
    name: Optional[str] = Field(default=None, description="Person or employee name")
    role: Optional[str] = Field(default=None, description="Role or designation if present")
    contact: Optional[str] = Field(default=None, description="Phone or contact number if present")
    in_time: Optional[str] = Field(default=None, description="Handwritten or printed In Time")
    out_time: Optional[str] = Field(default=None, description="Handwritten or printed Out Time")
    status: Optional[str] = Field(default=None, description="Attendance status e.g. P/A/Present/Absent")
    notes: Optional[str] = Field(default=None, description="Any ambiguity or extra remark")


class GeminiOcrPageResult(BaseModel):
    page: int = 1
    attendance_date: Optional[str] = Field(default=None, description="Sheet date if visible")
    center_name: Optional[str] = Field(default=None, description="Center or venue name if visible")
    state: Optional[str] = Field(default=None, description="State name if visible")
    city: Optional[str] = Field(default=None, description="City name if visible")
    raw_text: str = Field(default="", description="Full extracted text from the page")
    rows: List[GeminiAttendanceRow] = Field(default_factory=list, description="Structured attendance rows")


class GeminiOcrConfigError(RuntimeError):
    """Raised when Gemini OCR is not configured or SDK is unavailable."""


def is_gemini_ocr_enabled() -> bool:
    return bool(os.getenv("GEMINI_API_KEY", "").strip())


def _get_genai_client():
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiOcrConfigError("GEMINI_API_KEY is not configured in environment variables.")
    try:
        from google import genai
    except ImportError as exc:
        raise GeminiOcrConfigError(
            "google-genai package is not installed. Run `pip install google-genai`."
        ) from exc
    return genai.Client(api_key=api_key)


def _prepare_jpeg_bytes(image_bgr: np.ndarray, max_dim: int = DEFAULT_MAX_IMAGE_DIM) -> bytes:
    """Resize oversized images and encode to JPEG to control token usage and latency."""
    h, w = image_bgr.shape[:2]
    scale = min(1.0, float(max_dim) / float(max(h, w, 1)))
    if scale < 1.0:
        image_bgr = cv2.resize(
            image_bgr,
            (max(1, int(w * scale)), max(1, int(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
    ok, buf = cv2.imencode(".jpg", image_bgr, [cv2.IMWRITE_JPEG_QUALITY, DEFAULT_JPEG_QUALITY])
    if not ok:
        raise ValueError("Failed to encode image to JPEG.")
    return buf.tobytes()


def _extract_pages_as_jpegs(file_bytes: bytes, filename: str, max_pages: int = 10) -> List[bytes]:
    """Convert an uploaded image or PDF into a list of JPEG byte payloads."""
    lower = (filename or "").lower()
    if lower.endswith(".pdf") or file_bytes[:4] == b"%PDF":
        pages: List[bytes] = []
        with fitz.open(stream=file_bytes, filetype="pdf") as doc:
            for idx, page in enumerate(doc):
                if idx >= max_pages:
                    break
                pix = page.get_pixmap(dpi=200, alpha=False)
                arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
                pages.append(_prepare_jpeg_bytes(bgr))
        if not pages:
            raise ValueError("PDF contains no readable pages.")
        return pages

    arr = np.frombuffer(file_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("Unsupported or corrupted image file.")
    return [_prepare_jpeg_bytes(img)]


def _is_retryable_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(code, int) and code in RETRY_STATUS_CODES:
        return True
    msg = str(exc).lower()
    return any(tok in msg for tok in ("429", "resource_exhausted", "503", "unavailable", "timeout"))


def _call_gemini_single_page(
    client: Any,
    jpeg_bytes: bytes,
    page_num: int,
    model_name: str,
    prompt: str,
    timeout_sec: float,
    max_retries: int = 2,
) -> Dict[str, Any]:
    from google.genai import types

    delay = 1.0
    last_exc: Optional[Exception] = None

    for attempt in range(max_retries + 1):
        started = time.perf_counter()
        try:
            with _gemini_semaphore:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[
                        types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
                        prompt,
                    ],
                    config=types.GenerateContentConfig(
                        temperature=0.0,
                        response_mime_type="application/json",
                        response_schema=GeminiOcrPageResult,
                        http_options=types.HttpOptions(timeout=int(timeout_sec * 1000)),
                    ),
                )

            elapsed_ms = round((time.perf_counter() - started) * 1000, 1)
            usage = getattr(response, "usage_metadata", None)
            in_tokens = getattr(usage, "prompt_token_count", None)
            out_tokens = getattr(usage, "candidates_token_count", None)
            logger.info(
                "gemini_ocr page=%s model=%s latency_ms=%s in_tokens=%s out_tokens=%s",
                page_num,
                model_name,
                elapsed_ms,
                in_tokens,
                out_tokens,
            )

            parsed = json.loads(response.text or "{}")
            parsed["page"] = page_num
            return {
                "result": parsed,
                "usage": {
                    "latency_ms": elapsed_ms,
                    "input_tokens": in_tokens,
                    "output_tokens": out_tokens,
                },
            }
        except Exception as exc:
            last_exc = exc
            if attempt < max_retries and _is_retryable_error(exc):
                logger.warning(
                    "gemini_ocr retryable error on page=%s attempt=%s: %s",
                    page_num,
                    attempt + 1,
                    exc,
                )
                time.sleep(delay)
                delay *= 2.0
                continue
            raise

    raise last_exc or RuntimeError("Gemini OCR failed.")


def run_gemini_ocr(
    file_bytes: bytes,
    filename: str,
    custom_prompt: Optional[str] = None,
    model_override: Optional[str] = None,
    max_pages: int = 10,
) -> Dict[str, Any]:
    """
    Run Gemini OCR on an image or PDF without touching the existing attendance pipeline.
    """
    client = _get_genai_client()
    model_name = (model_override or os.getenv("GEMINI_OCR_MODEL", DEFAULT_MODEL)).strip() or DEFAULT_MODEL
    timeout_sec = float(os.getenv("GEMINI_OCR_TIMEOUT_SEC", str(DEFAULT_TIMEOUT_SEC)))

    prompt = (custom_prompt or "").strip() or (
        "Extract all attendance sheet text and tabular rows accurately from this image. "
        "Preserve handwritten In/Out times exactly as written (do not guess missing digits; "
        "leave unreadable fields null). Return structured JSON matching the schema."
    )

    page_jpegs = _extract_pages_as_jpegs(file_bytes, filename, max_pages=max_pages)
    pages_out: List[Dict[str, Any]] = []
    total_in_tokens = 0
    total_out_tokens = 0
    total_latency_ms = 0.0

    for idx, jpeg_bytes in enumerate(page_jpegs, start=1):
        out = _call_gemini_single_page(
            client=client,
            jpeg_bytes=jpeg_bytes,
            page_num=idx,
            model_name=model_name,
            prompt=prompt,
            timeout_sec=timeout_sec,
        )
        pages_out.append(out["result"])
        usage = out["usage"]
        total_latency_ms += float(usage.get("latency_ms") or 0.0)
        total_in_tokens += int(usage.get("input_tokens") or 0)
        total_out_tokens += int(usage.get("output_tokens") or 0)

    return {
        "filename": filename,
        "model": model_name,
        "page_count": len(pages_out),
        "pages": pages_out,
        "usage": {
            "total_latency_ms": round(total_latency_ms, 1),
            "total_input_tokens": total_in_tokens,
            "total_output_tokens": total_out_tokens,
        },
    }


def extract_rows_from_page_with_gemini(
    img: np.ndarray,
    page_number: int,
    source_file: str,
    start_serial: int,
    crops_dir: Path,
    job_id: str,
) -> Tuple[Dict[str, Any], List[Any]]:
    """Full-page OCR extraction using Gemini OCR for the attendance pipeline."""
    from app.schemas.models import AttendanceRecord, ConfidenceLevel
    from app.services.excel_reader import parse_date_header
    from app.services.handwriting_service import normalize_role_string, normalize_time_string
    from app.utils.security import mask_contact, normalize_digits

    client = _get_genai_client()
    model_name = os.getenv("GEMINI_OCR_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    timeout_sec = float(os.getenv("GEMINI_OCR_TIMEOUT_SEC", str(DEFAULT_TIMEOUT_SEC)))
    prompt = (
        "Extract header metadata (attendance_date, center_name, state, city) and all "
        "employee attendance rows from this attendance sheet. Preserve handwritten In Time, "
        "Out Time, and Role (e.g. RDM/INV) accurately without inventing missing digits."
    )

    jpeg_bytes = _prepare_jpeg_bytes(img)
    out = _call_gemini_single_page(
        client=client,
        jpeg_bytes=jpeg_bytes,
        page_num=page_number,
        model_name=model_name,
        prompt=prompt,
        timeout_sec=timeout_sec,
    )
    parsed = out.get("result") or {}
    raw_date = (parsed.get("attendance_date") or "").strip()
    iso_date = parse_date_header(raw_date) if raw_date else ""
    header_info: Dict[str, Any] = {
        "state": (parsed.get("state") or "").strip(),
        "city": (parsed.get("city") or "").strip(),
        "venue_manager": "",
        "attendance_date": iso_date or raw_date,
        "raw_date": raw_date,
        "total_present_count": "",
        "center_name": (parsed.get("center_name") or "").strip(),
    }

    crops_dir.mkdir(parents=True, exist_ok=True)
    page_crop_id = f"gemini_p{page_number}_{uuid.uuid4().hex[:6]}"
    cv2.imwrite(str(crops_dir / f"{page_crop_id}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 80])

    records: List[AttendanceRecord] = []
    serial = start_serial
    for idx, row in enumerate(parsed.get("rows") or [], start=1):
        emp_name = (row.get("name") or "").strip()
        mob_digits = normalize_digits(row.get("contact") or "")
        if not re.search(r"[A-Za-z]{2,}", emp_name) and len(mob_digits) < 6:
            continue

        in_raw = (row.get("in_time") or "").strip()
        out_raw = (row.get("out_time") or "").strip()
        role_raw = (row.get("role") or "").strip()

        in_time, in_ambig, in_note = (
            normalize_time_string(in_raw, default_period="AM")
            if in_raw
            else ("", True, "No In Time detected")
        )
        out_time, out_ambig, out_note = (
            normalize_time_string(out_raw, default_period="PM")
            if out_raw
            else ("", True, "No Out Time detected")
        )
        role, role_ambig = (
            normalize_role_string(role_raw) if role_raw else ("", True)
        )

        notes: List[str] = [f"Extracted via Gemini ({model_name})"]
        if in_note:
            notes.append(f"In Time: {in_note}")
        if out_note:
            notes.append(f"Out Time: {out_note}")
        if role_ambig:
            notes.append("Role OCR uncertain; please verify")

        valid_in = bool(re.match(r"^\d{1,2}:\d{2}\b", in_time))
        valid_out = bool(re.match(r"^\d{1,2}:\d{2}\b", out_time))
        overall_conf = 0.90 if (valid_in and valid_out and not role_ambig) else 0.74
        if not valid_in or not valid_out:
            conf_level = ConfidenceLevel.LOW
        elif in_ambig or out_ambig or role_ambig:
            conf_level = ConfidenceLevel.MEDIUM
        else:
            conf_level = ConfidenceLevel.HIGH

        records.append(
            AttendanceRecord(
                record_id=f"rec_{uuid.uuid4().hex[:10]}",
                serial_number=serial,
                source_file=source_file,
                page_number=page_number,
                row_index=idx,
                employee_name=emp_name,
                contact_number=mob_digits,
                contact_masked=mask_contact(mob_digits),
                aadhaar_number="",
                aadhaar_masked="",
                center_name=header_info["center_name"],
                state=header_info["state"],
                city=header_info["city"],
                attendance_date=header_info["attendance_date"],
                in_time=in_time,
                out_time=out_time,
                role=role,
                signature_present=True,
                signature_ink_ratio=0.0,
                ocr_confidence=overall_conf,
                in_time_confidence=0.90 if valid_in else 0.5,
                out_time_confidence=0.90 if valid_out else 0.5,
                role_confidence=0.90 if not role_ambig else 0.5,
                confidence_level=conf_level,
                notes=notes,
                row_crop_url=f"/api/attendance/crop/{job_id}/{page_crop_id}",
            )
        )
        serial += 1

    return header_info, records
