from bisect import bisect_right
import re
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
import cv2
import numpy as np

from app.schemas.models import AttendanceRecord, ConfidenceLevel
from app.services.excel_reader import parse_date_header
from app.services.handwriting_service import (
    normalize_role_string,
    normalize_time_string,
    recognize_handwritten_role,
    recognize_handwritten_time,
)
from app.services.paddle_ocr_service import ocr_full_region, ocr_single_cell
from app.services.signature_service import detect_signature_presence
from app.utils.security import mask_aadhaar, mask_contact, normalize_digits


def _is_header_or_banner_row(emp_name: str, mob_raw: str, aad_raw: str) -> bool:
    """Return True if a detected row is a table header or section banner rather than a staff row."""
    name_u = emp_name.strip().upper()
    mob_u = mob_raw.strip().upper()
    aad_u = aad_raw.strip().upper()
    combined = f"{name_u} {mob_u} {aad_u}"

    if name_u in {"NAME", "MAME", "STAFF NAME", "EMPLOYEE NAME", "S.NO", "SL NO", "SL. NO."}:
        return True
    if "MOBILE" in mob_u or "AADHAR" in aad_u or "AADHAAR" in aad_u:
        return True

    banner_keywords = (
        "DETAILS OF THE STAFF",
        "DAY-WISE",
        "DAY WISE",
        "ATTENDANCE SHEET",
        "RE-EXAM",
        "NAME OF THE",
        "VENUE MANAGER",
        "TOTAL PRESENT",
    )
    return any(kw in combined for kw in banner_keywords)


def detect_table_grid(img: np.ndarray) -> Tuple[List[int], List[int]]:
    """Dynamically detect horizontal and vertical table grid lines."""
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    bw = cv2.adaptiveThreshold(255 - gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 15, -3)

    bw_h = cv2.dilate(bw, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 3)))
    h_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (w // 12, 1))
    h_lines_img = cv2.morphologyEx(bw_h, cv2.MORPH_OPEN, h_kernel)
    h_proj = np.sum(h_lines_img > 0, axis=1)

    h_ys: List[int] = []
    in_line = False
    start = 0
    for y, val in enumerate(h_proj):
        if val > w * 0.30 and not in_line:
            in_line = True
            start = y
        elif val <= w * 0.30 and in_line:
            in_line = False
            cy = (start + y) // 2
            if not h_ys or cy - h_ys[-1] > 20:
                h_ys.append(cy)
    h_ys = [y for y in h_ys if 80 < y < h - 30]

    v_xs: List[int] = []
    if len(h_ys) >= 6:
        y_top, y_bot = h_ys[min(4, len(h_ys) - 2)], h_ys[-1]
        table_bw = cv2.dilate(bw[y_top:y_bot, :], cv2.getStructuringElement(cv2.MORPH_RECT, (3, 7)))
        v_kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(20, (y_bot - y_top) // 12)))
        v_lines_img = cv2.morphologyEx(table_bw, cv2.MORPH_OPEN, v_kernel)
        v_proj = np.sum(v_lines_img > 0, axis=0)
        in_col = False
        cstart = 0
        for x, val in enumerate(v_proj):
            if val > (y_bot - y_top) * 0.25 and not in_col:
                in_col = True
                cstart = x
            elif val <= (y_bot - y_top) * 0.25 and in_col:
                in_col = False
                cx = (cstart + x) // 2
                if not v_xs or cx - v_xs[-1] > 25:
                    v_xs.append(cx)
        v_xs = [x for x in v_xs if 40 < x < w - 40]

    # Proportional fallback for standard Eduquity template if a vertical divider is faint
    if len(v_xs) != 8 and w > 0:
        default_ratios = [0.086, 0.282, 0.405, 0.550, 0.630, 0.710, 0.780, 0.958]
        v_xs = [int(r * w) for r in default_ratios]

    return h_ys, v_xs


def _map_page_ocr_to_grid(
    items: List[Tuple[str, float, List[List[float]]]],
    h_ys: List[int],
    v_xs: List[int],
) -> Dict[Tuple[int, int], Tuple[str, float]]:
    """Map full-page OCR detections into (row_idx, col_idx) cells in one pass."""
    buckets: Dict[Tuple[int, int], List[Tuple[float, str, float]]] = {}
    max_r = len(h_ys) - 2
    max_c = len(v_xs) - 2
    for text, score, box in items:
        t = (text or "").strip()
        if not t or not box:
            continue
        cx = sum(pt[0] for pt in box) / len(box)
        cy = sum(pt[1] for pt in box) / len(box)
        r_i = bisect_right(h_ys, cy) - 1
        c_i = bisect_right(v_xs, cx) - 1
        if 0 <= r_i <= max_r and 0 <= c_i <= max_c:
            buckets.setdefault((r_i, c_i), []).append((cx, t, float(score)))

    grid: Dict[Tuple[int, int], Tuple[str, float]] = {}
    for key, entries in buckets.items():
        entries.sort(key=lambda e: e[0])
        joined = " ".join(e[1] for e in entries)
        min_conf = min(e[2] for e in entries)
        grid[key] = (joined, min_conf)
    return grid


def extract_page_header(
    img: np.ndarray,
    header_bottom_y: int,
    precomputed_items: Optional[List[Tuple[str, float, List[List[float]]]]] = None,
) -> Dict[str, Any]:
    """Extract State, City, Venue Manager, Date, Total Present Count, and Center Name."""
    limit_y = max(100, header_bottom_y)
    if precomputed_items is not None:
        items = [
            it for it in precomputed_items
            if it[2] and (sum(pt[1] for pt in it[2]) / len(it[2])) <= limit_y
        ]
    else:
        crop = img[0:limit_y, :]
        items = ocr_full_region(crop)
    info: Dict[str, Any] = {
        "state": "",
        "city": "",
        "venue_manager": "",
        "attendance_date": "",
        "raw_date": "",
        "total_present_count": "",
        "center_name": "",
    }

    for text, score, _box in items:
        t = text.strip()
        upper = t.upper()
        if "STATE:" in upper:
            info["state"] = re.sub(r"^.*STATE:\s*", "", t, flags=re.IGNORECASE).strip()
        elif "CITY:" in upper:
            info["city"] = re.sub(r"^.*CITY:\s*", "", t, flags=re.IGNORECASE).strip()
        elif "VENUE" in upper and "MANAGER" in upper and ":" in t:
            info["venue_manager"] = t.split(":", 1)[1].strip()
        elif "TOTAL" in upper and "COUNT" in upper and ":" in t:
            info["total_present_count"] = re.sub(r"\D", "", t.split(":", 1)[1])
        elif "DATE:" in upper and not info["raw_date"]:
            raw_d = re.sub(r"^.*DATE:\s*", "", t, flags=re.IGNORECASE).strip()
            info["raw_date"] = raw_d
            iso = parse_date_header(raw_d)
            if iso:
                info["attendance_date"] = iso
        elif ("CENTRE" in upper or "CENTER" in upper) and ":" in t:
            c_raw = t.split(":", 1)[1].strip()
            info["center_name"] = c_raw

    return info


def extract_rows_from_page(
    img: np.ndarray,
    page_number: int,
    source_file: str,
    start_serial: int,
    crops_dir: Path,
    job_id: str,
    progress_cb: Optional[Callable[[int, int], None]] = None,
) -> Tuple[Dict[str, Any], List[AttendanceRecord]]:
    """Extract header metadata and all valid employee attendance rows from one page."""
    h_ys, v_xs = detect_table_grid(img)
    page_items = ocr_full_region(img)
    if len(h_ys) < 7 or len(v_xs) < 8:
        header = extract_page_header(img, img.shape[0] // 4, precomputed_items=page_items)
        return header, []

    grid_cells = _map_page_ocr_to_grid(page_items, h_ys, v_xs)

    def _cell_text(r_i: int, c_i: int, crop: np.ndarray, min_conf: float = 0.82, min_digits: int = 0) -> Tuple[str, float]:
        g_txt, g_conf = grid_cells.get((r_i, c_i), ("", 0.0))
        if g_txt and g_conf >= min_conf and (min_digits == 0 or len(normalize_digits(g_txt)) >= min_digits):
            return g_txt, g_conf
        c_txt, c_conf = ocr_single_cell(crop)
        if not g_txt:
            return c_txt, c_conf
        if c_txt and (c_conf > g_conf or (min_digits > 0 and len(normalize_digits(c_txt)) > len(normalize_digits(g_txt)))):
            return c_txt, c_conf
        return g_txt, g_conf

    # Locate the column header row ("NAME", "MOBILE NUMBER", "AADHAR NUMBER", ...)
    header_idx: Optional[int] = None
    for i in range(len(h_ys) - 1):
        row_h = h_ys[i + 1] - h_ys[i]
        if row_h < 35:
            continue
        cell0 = img[h_ys[i] + 3:h_ys[i + 1] - 3, v_xs[0] + 3:v_xs[1] - 3]
        txt, _ = _cell_text(i, 0, cell0, min_conf=0.50)
        if not txt:
            det_res = ocr_full_region(cell0)
            txt = " ".join([r[0] for r in det_res])
        u = txt.upper().strip()
        if (
            ("NAME" in u or "MAME" in u)
            and "CENTRE" not in u
            and "CENTER" not in u
            and "OF THE" not in u
            and "VENUE" not in u
            and "MANAGER" not in u
        ):
            # Confirm against adjacent header columns so title/metadata rows are never mistaken for headers
            cell1 = img[h_ys[i] + 3:h_ys[i + 1] - 3, v_xs[1] + 3:v_xs[2] - 3]
            cell2 = img[h_ys[i] + 3:h_ys[i + 1] - 3, v_xs[2] + 3:v_xs[3] - 3]
            txt1, _ = _cell_text(i, 1, cell1, min_conf=0.50)
            txt2, _ = _cell_text(i, 2, cell2, min_conf=0.50)
            u1, u2 = txt1.upper(), txt2.upper()
            if (
                u == "NAME"
                or u == "MAME"
                or "MOBILE" in u1
                or "PHONE" in u1
                or "CONTACT" in u1
                or "AADHAR" in u2
                or "AADHAAR" in u2
            ):
                header_idx = i
                break

    if header_idx is None:
        # Secondary scan: locate row by MOBILE NUMBER / AADHAR NUMBER columns
        for i in range(len(h_ys) - 1):
            row_h = h_ys[i + 1] - h_ys[i]
            if row_h < 35:
                continue
            cell1 = img[h_ys[i] + 3:h_ys[i + 1] - 3, v_xs[1] + 3:v_xs[2] - 3]
            cell2 = img[h_ys[i] + 3:h_ys[i + 1] - 3, v_xs[2] + 3:v_xs[3] - 3]
            txt1, _ = _cell_text(i, 1, cell1, min_conf=0.50)
            txt2, _ = _cell_text(i, 2, cell2, min_conf=0.50)
            if "MOBILE" in txt1.upper() or "AADHAR" in txt2.upper() or "AADHAAR" in txt2.upper():
                header_idx = i
                break

    if header_idx is None:
        # Tertiary scan: original relaxed NAME match (still excluding centre/venue metadata rows)
        for i in range(len(h_ys) - 1):
            row_h = h_ys[i + 1] - h_ys[i]
            if row_h < 35:
                continue
            cell0 = img[h_ys[i] + 3:h_ys[i + 1] - 3, v_xs[0] + 3:v_xs[1] - 3]
            txt, _ = _cell_text(i, 0, cell0, min_conf=0.50)
            u = txt.upper()
            if (
                ("NAME" in u or "MAME" in u)
                and "CENTRE" not in u
                and "CENTER" not in u
                and "OF THE" not in u
                and "VENUE" not in u
                and "MANAGER" not in u
            ):
                header_idx = i
                break

    if header_idx is None and len(h_ys) > 6:
        # Fallback: standard template has 5 header lines before the NAME row
        header_idx = 5

    if header_idx is None:
        header = extract_page_header(img, h_ys[4], precomputed_items=page_items)
        return header, []

    header_info = extract_page_header(img, h_ys[header_idx], precomputed_items=page_items)

    # Check IN TIME / OUT TIME header for AM / PM hints
    in_hdr = img[h_ys[header_idx] + 2:h_ys[header_idx + 1] - 2, v_xs[3] + 2:v_xs[4] - 2]
    out_hdr = img[h_ys[header_idx] + 2:h_ys[header_idx + 1] - 2, v_xs[4] + 2:v_xs[5] - 2]
    in_hdr_txt, _ = _cell_text(header_idx, 3, in_hdr, min_conf=0.50)
    out_hdr_txt, _ = _cell_text(header_idx, 4, out_hdr, min_conf=0.50)
    in_period = "AM" if "AM" in in_hdr_txt.upper() or "AN" in in_hdr_txt.upper() else "AM"
    out_period = "PM" if "PM" in out_hdr_txt.upper() else "PM"

    crops_dir.mkdir(parents=True, exist_ok=True)
    records: List[AttendanceRecord] = []
    serial = start_serial

    total_rows = max(1, (len(h_ys) - 1) - (header_idx + 1))
    consecutive_blank = 0
    for row_step, r_i in enumerate(range(header_idx + 1, len(h_ys) - 1), start=1):
        if progress_cb is not None:
            progress_cb(row_step, total_rows)
        y1, y2 = h_ys[r_i], h_ys[r_i + 1]
        row_h = y2 - y1
        # Footer row (Venue Manager Signature / Center Seal) is typically much taller (> 130px)
        if row_h > 130 or row_h < 35:
            continue

        pad = min(6, max(4, row_h // 10))
        name_crop = img[y1 + pad:y2 - pad, v_xs[0] + pad:v_xs[1] - pad]
        mob_crop = img[y1 + pad:y2 - pad, v_xs[1] + pad:v_xs[2] - pad]
        aad_crop = img[y1 + pad:y2 - pad, v_xs[2] + pad:v_xs[3] - pad]
        in_crop = img[y1 + pad:y2 - pad, v_xs[3] + pad:v_xs[4] - pad]
        out_crop = img[y1 + pad:y2 - pad, v_xs[4] + pad:v_xs[5] - pad]
        role_crop = img[y1 + pad:y2 - pad, v_xs[5] + pad:v_xs[6] - pad]
        sign_crop = img[y1 + pad:y2 - pad, v_xs[6] + pad:v_xs[7] - pad]

        emp_name, name_conf = _cell_text(r_i, 0, name_crop, min_conf=0.82)
        mob_raw, mob_conf = _cell_text(r_i, 1, mob_crop, min_conf=0.82, min_digits=10)
        aad_raw, aad_conf = _cell_text(r_i, 2, aad_crop, min_conf=0.82, min_digits=12)

        mob_digits = normalize_digits(mob_raw)
        aad_digits = normalize_digits(aad_raw)

        # Skip blank / diagonal-strikethrough / border-noise rows
        alpha_only = re.sub(r"[^A-Za-z]", "", emp_name.upper())
        has_real_name = len(alpha_only) >= 3 and len(set(alpha_only)) >= 2
        if not has_real_name and len(mob_digits) < 6 and len(aad_digits) < 6:
            if records:
                consecutive_blank += 1
                if consecutive_blank >= 5:
                    if progress_cb is not None:
                        progress_cb(total_rows, total_rows)
                    break
            continue

        # Skip table header or section banner rows (e.g. "DETAILS OF THE STAFF", "NAME | MOBILE NUMBER | ...")
        if _is_header_or_banner_row(emp_name, mob_raw, aad_raw):
            continue

        consecutive_blank = 0

        def _fast_time(col_i: int, crop: np.ndarray, period: str) -> Tuple[str, float, bool, str]:
            g_txt, g_conf = grid_cells.get((r_i, col_i), ("", 0.0))
            if g_txt and g_conf >= 0.85:
                norm_t, is_amb, note = normalize_time_string(g_txt, default_period=period)
                if not is_amb:
                    return norm_t, round(g_conf, 3), False, note
            return recognize_handwritten_time(crop, default_period=period)

        def _fast_role(col_i: int, crop: np.ndarray) -> Tuple[str, float, bool]:
            g_txt, g_conf = grid_cells.get((r_i, col_i), ("", 0.0))
            if g_txt and g_conf >= 0.85:
                norm_r, is_amb = normalize_role_string(g_txt)
                if not is_amb:
                    return norm_r, round(g_conf, 3), False
            return recognize_handwritten_role(crop)

        in_time, in_conf, in_ambig, in_note = _fast_time(3, in_crop, in_period)
        out_time, out_conf, out_ambig, out_note = _fast_time(4, out_crop, out_period)
        role, role_conf, role_ambig = _fast_role(5, role_crop)
        sig_present, sig_ratio = detect_signature_presence(sign_crop)

        notes: List[str] = []
        if in_note:
            notes.append(f"In Time: {in_note}")
        if out_note:
            notes.append(f"Out Time: {out_note}")
        if role_ambig:
            notes.append("Role OCR uncertain; please verify")
        if not sig_present:
            notes.append("No visible signature ink detected")

        confs = [c for c in [name_conf, mob_conf, in_conf, out_conf, role_conf] if c > 0]
        overall_conf = round(sum(confs) / len(confs), 3) if confs else 0.0

        valid_in = bool(re.match(r"^\d{1,2}:\d{2}\b", in_time))
        valid_out = bool(re.match(r"^\d{1,2}:\d{2}\b", out_time))
        if not valid_in or not valid_out or overall_conf < 0.72:
            conf_level = ConfidenceLevel.LOW
        elif in_ambig or out_ambig or role_ambig or overall_conf < 0.86 or not sig_present:
            conf_level = ConfidenceLevel.MEDIUM
        else:
            conf_level = ConfidenceLevel.HIGH

        record_id = f"rec_{uuid.uuid4().hex[:10]}"
        # Save row crop for visual inspection
        row_img = img[max(0, y1 - 2):min(img.shape[0], y2 + 2), v_xs[0]:v_xs[7]].copy()
        crop_path = crops_dir / f"{record_id}.jpg"
        cv2.imwrite(str(crop_path), row_img, [cv2.IMWRITE_JPEG_QUALITY, 85])

        h_img, w_img = img.shape[:2]
        records.append(
            AttendanceRecord(
                record_id=record_id,
                serial_number=serial,
                source_file=source_file,
                page_number=page_number,
                row_index=r_i - header_idx,
                employee_name=emp_name.strip(),
                contact_number=mob_digits,
                contact_masked=mask_contact(mob_digits),
                aadhaar_number=aad_digits,
                aadhaar_masked=mask_aadhaar(aad_digits),
                center_name=header_info["center_name"],
                state=header_info["state"],
                city=header_info["city"],
                attendance_date=header_info["attendance_date"] or header_info["raw_date"],
                in_time=in_time,
                out_time=out_time,
                role=role,
                signature_present=sig_present,
                signature_ink_ratio=sig_ratio,
                ocr_confidence=overall_conf,
                in_time_confidence=in_conf,
                out_time_confidence=out_conf,
                role_confidence=role_conf,
                confidence_level=conf_level,
                notes=notes,
                row_crop_url=f"/api/attendance/crop/{job_id}/{record_id}",
                row_bbox=[
                    round(v_xs[0] / w_img, 4),
                    round(y1 / h_img, 4),
                    round(v_xs[7] / w_img, 4),
                    round(y2 / h_img, 4),
                ],
            )
        )
        serial += 1

    return header_info, records
