import os
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

from app.schemas.models import AttendanceRecord, ConfidenceLevel
from app.services.excel_reader import parse_date_header
from app.services.handwriting_service import normalize_role_string, normalize_time_string
from app.utils.security import mask_aadhaar, mask_contact, normalize_digits


class VeryfiOcrConfigError(RuntimeError):
    """Raised when Veryfi OCR credentials or SDK are unavailable."""


def is_veryfi_enabled() -> bool:
    return all(
        os.getenv(k, "").strip()
        for k in (
            "VERYFI_CLIENT_ID",
            "VERYFI_CLIENT_SECRET",
            "VERYFI_USERNAME",
            "VERYFI_API_KEY",
        )
    )


def _get_veryfi_client():
    if not is_veryfi_enabled():
        raise VeryfiOcrConfigError(
            "Veryfi OCR credentials are not configured. Set VERYFI_CLIENT_ID, "
            "VERYFI_CLIENT_SECRET, VERYFI_USERNAME, and VERYFI_API_KEY."
        )
    try:
        from veryfi import Client
    except ImportError as exc:
        raise VeryfiOcrConfigError(
            "veryfi package is not installed. Run `pip install -U veryfi`."
        ) from exc

    return Client(
        client_id=os.getenv("VERYFI_CLIENT_ID", "").strip(),
        client_secret=os.getenv("VERYFI_CLIENT_SECRET", "").strip(),
        username=os.getenv("VERYFI_USERNAME", "").strip(),
        api_key=os.getenv("VERYFI_API_KEY", "").strip(),
    )


def run_veryfi_page_ocr(image_bgr: np.ndarray) -> str:
    """Send a full page image to Veryfi OCR and return raw `ocr_text`."""
    client = _get_veryfi_client()
    ok, buf = cv2.imencode(".jpg", image_bgr, [cv2.IMWRITE_JPEG_QUALITY, 92])
    if not ok:
        raise ValueError("Failed to encode page image to JPEG for Veryfi OCR.")

    tmp_path: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
            tmp.write(buf.tobytes())
            tmp_path = tmp.name
        response = client.process_document(file_path=tmp_path)
        return (response.get("ocr_text") or "").strip()
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _parse_veryfi_header(lines: List[str]) -> Dict[str, Any]:
    info: Dict[str, Any] = {
        "state": "",
        "city": "",
        "venue_manager": "",
        "attendance_date": "",
        "raw_date": "",
        "total_present_count": "",
        "center_name": "",
    }
    for line in lines[:25]:
        t = line.strip()
        if not t:
            continue
        upper = t.upper()
        if "STATE:" in upper and not info["state"]:
            info["state"] = re.sub(r"^.*STATE:\s*", "", t, flags=re.IGNORECASE).strip()
        if "CITY:" in upper and not info["city"]:
            info["city"] = re.sub(r"^.*CITY:\s*", "", t, flags=re.IGNORECASE).strip()
        if "VENUE" in upper and "MANAGER" in upper and ":" in t and not info["venue_manager"]:
            info["venue_manager"] = t.split(":", 1)[1].strip()
        if "TOTAL" in upper and "COUNT" in upper and ":" in t and not info["total_present_count"]:
            info["total_present_count"] = re.sub(r"\D", "", t.split(":", 1)[1])
        if "DATE:" in upper and not info["raw_date"]:
            raw_d = re.sub(r"^.*DATE:\s*", "", t, flags=re.IGNORECASE).strip()
            info["raw_date"] = raw_d
            iso = parse_date_header(raw_d)
            if iso:
                info["attendance_date"] = iso
        if ("CENTRE" in upper or "CENTER" in upper) and ":" in t and not info["center_name"]:
            info["center_name"] = t.split(":", 1)[1].strip()
    return info


_TIME_PATTERN = re.compile(r"\b(\d{1,2}[:.;]\d{2}(?:\s*(?:AM|PM))?)\b", re.IGNORECASE)
_ROLE_PATTERN = re.compile(r"\b(RDM|ROM|BDM|RDN|INV|IMV|LNV)\b", re.IGNORECASE)
_HEADER_SKIP_TOKENS = (
    "MOBILE NUMBER",
    "AADHAAR",
    "IN TIME",
    "OUT TIME",
    "SIGNATURE",
    "VENUE MANAGER",
    "CENTER SEAL",
    "CENTRE SEAL",
    "ATTENDANCE SHEET",
)


def _parse_veryfi_row_line(line: str) -> Optional[Dict[str, str]]:
    """Parse a single text line from Veryfi `ocr_text` into attendance row fields."""
    stripped = line.strip()
    if not stripped or len(stripped) < 4:
        return None
    upper = stripped.upper()
    if any(tok in upper for tok in _HEADER_SKIP_TOKENS):
        return None
    if any(upper.startswith(p) for p in ("STATE:", "CITY:", "DATE:", "CENTRE:", "CENTER:", "TOTAL")):
        return None

    # Split by tabs or 2+ spaces first
    parts = [p.strip() for p in re.split(r"\t+|\s{2,}", stripped) if p.strip()]

    # Extract times
    times = _TIME_PATTERN.findall(stripped)
    in_raw = times[0] if len(times) >= 1 else ""
    out_raw = times[1] if len(times) >= 2 else ""

    # Extract role
    role_match = _ROLE_PATTERN.search(stripped)
    role_raw = role_match.group(1) if role_match else ""

    # Extract mobile (10 digits) and aadhaar (12 digits or masked XXXX)
    digit_groups = re.findall(r"\b\d{8,14}\b", re.sub(r"[- ]", "", stripped))
    mob_digits = ""
    aad_digits = ""
    for dg in digit_groups:
        norm = normalize_digits(dg)
        if len(norm) == 10 and not mob_digits:
            mob_digits = norm
        elif len(norm) == 12 and not aad_digits:
            aad_digits = norm
        elif not mob_digits and 8 <= len(norm) <= 11:
            mob_digits = norm

    # Extract name: take the leading alphabetic segment before digits/times
    name_candidate = parts[0] if parts else stripped
    # Strip leading serial numbers like "1." or "1 "
    name_candidate = re.sub(r"^\d+[\.\)]\s*", "", name_candidate).strip()
    if re.search(r"\d{5,}", name_candidate):
        name_candidate = re.split(r"\d{5,}", name_candidate)[0].strip()
    # Remove trailing time/role tokens if single-spaced line
    name_candidate = _TIME_PATTERN.sub("", name_candidate)
    name_candidate = _ROLE_PATTERN.sub("", name_candidate).strip(" -|,\t")

    if not re.search(r"[A-Za-z]{2,}", name_candidate) and len(mob_digits) < 6 and len(aad_digits) < 6:
        return None

    return {
        "employee_name": name_candidate,
        "mob_digits": mob_digits,
        "aad_digits": aad_digits,
        "in_raw": in_raw,
        "out_raw": out_raw,
        "role_raw": role_raw,
    }


def extract_rows_from_page_with_veryfi(
    img: np.ndarray,
    page_number: int,
    source_file: str,
    start_serial: int,
    crops_dir: Path,
    job_id: str,
) -> Tuple[Dict[str, Any], List[AttendanceRecord]]:
    """Full-page OCR extraction using Veryfi OCR API (`ocr_text`)."""
    ocr_text = run_veryfi_page_ocr(img)
    lines = ocr_text.splitlines() if ocr_text else []
    header_info = _parse_veryfi_header(lines)

    crops_dir.mkdir(parents=True, exist_ok=True)
    page_crop_id = f"veryfi_p{page_number}_{uuid.uuid4().hex[:6]}"
    page_crop_path = crops_dir / f"{page_crop_id}.jpg"
    cv2.imwrite(str(page_crop_path), img, [cv2.IMWRITE_JPEG_QUALITY, 80])

    records: List[AttendanceRecord] = []
    serial = start_serial

    for idx, line in enumerate(lines, start=1):
        parsed = _parse_veryfi_row_line(line)
        if not parsed:
            continue

        in_time, in_ambig, in_note = (
            normalize_time_string(parsed["in_raw"], default_period="AM")
            if parsed["in_raw"]
            else ("", True, "No In Time detected")
        )
        out_time, out_ambig, out_note = (
            normalize_time_string(parsed["out_raw"], default_period="PM")
            if parsed["out_raw"]
            else ("", True, "No Out Time detected")
        )
        role, role_ambig = (
            normalize_role_string(parsed["role_raw"])
            if parsed["role_raw"]
            else ("", True)
        )

        notes: List[str] = ["Extracted via Veryfi OCR"]
        if in_note:
            notes.append(f"In Time: {in_note}")
        if out_note:
            notes.append(f"Out Time: {out_note}")
        if role_ambig:
            notes.append("Role OCR uncertain; please verify")

        valid_in = bool(re.match(r"^\d{1,2}:\d{2}\b", in_time))
        valid_out = bool(re.match(r"^\d{1,2}:\d{2}\b", out_time))
        overall_conf = 0.88 if (valid_in and valid_out and not role_ambig) else 0.72
        if not valid_in or not valid_out:
            conf_level = ConfidenceLevel.LOW
        elif in_ambig or out_ambig or role_ambig:
            conf_level = ConfidenceLevel.MEDIUM
        else:
            conf_level = ConfidenceLevel.HIGH

        record_id = f"rec_{uuid.uuid4().hex[:10]}"
        records.append(
            AttendanceRecord(
                record_id=record_id,
                serial_number=serial,
                source_file=source_file,
                page_number=page_number,
                row_index=idx,
                employee_name=parsed["employee_name"],
                contact_number=parsed["mob_digits"],
                contact_masked=mask_contact(parsed["mob_digits"]),
                aadhaar_number=parsed["aad_digits"],
                aadhaar_masked=mask_aadhaar(parsed["aad_digits"]),
                center_name=header_info["center_name"],
                state=header_info["state"],
                city=header_info["city"],
                attendance_date=header_info["attendance_date"] or header_info["raw_date"],
                in_time=in_time,
                out_time=out_time,
                role=role,
                signature_present=True,
                signature_ink_ratio=0.0,
                ocr_confidence=overall_conf,
                in_time_confidence=0.88 if valid_in else 0.5,
                out_time_confidence=0.88 if valid_out else 0.5,
                role_confidence=0.88 if not role_ambig else 0.5,
                confidence_level=conf_level,
                notes=notes,
                row_crop_url=f"/api/attendance/crop/{job_id}/{page_crop_id}",
            )
        )
        serial += 1

    return header_info, records
