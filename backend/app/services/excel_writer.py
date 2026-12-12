import datetime
import shutil
import xml.etree.ElementTree as ET
import zipfile
from copy import copy
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import column_index_from_string

from app.schemas.models import AttendanceRecord, VerificationStatus
from app.services.excel_reader import ExcelWorkbookData
from app.utils.security import normalize_center, normalize_digits, normalize_name


PRESENT_FILL = PatternFill(start_color="FFE2EFDA", end_color="FFE2EFDA", fill_type="solid")
PRESENT_FONT_COLOR = "FF276A3C"
NEW_ROW_FILL = PatternFill(start_color="FFFFD6D6", end_color="FFFFD6D6", fill_type="solid")
NEW_ROW_FONT_COLOR = "FF991B1B"


def _find_center_insert_row(
    ws,
    header_row: int,
    center_col_idx: Optional[int],
    target_center: str,
    total_row_idx: Optional[int],
) -> int:
    """Find the row index right after the last row of the matching center."""
    norm_target = normalize_center(target_center)
    last_center_row = None
    last_data_row = header_row

    max_scan = (total_row_idx - 1) if total_row_idx and total_row_idx > header_row else ws.max_row
    for r in range(header_row + 1, max_scan + 1):
        row_has_data = any(ws.cell(r, c).value not in (None, "") for c in range(1, min(8, ws.max_column + 1)))
        if row_has_data:
            last_data_row = r
        if center_col_idx and norm_target:
            c_val = normalize_center(str(ws.cell(r, center_col_idx).value or ""))
            if c_val and (c_val == norm_target or norm_target in c_val or c_val in norm_target):
                last_center_row = r

    if last_center_row is not None:
        return last_center_row + 1
    if total_row_idx and total_row_idx > header_row:
        return total_row_idx
    return last_data_row + 1


def _copy_row_style(ws, src_row: int, dst_row: int) -> None:
    """Copy cell styles and row height from src_row to dst_row so new rows match existing formatting."""
    if src_row < 1:
        return
    if ws.row_dimensions[src_row].height:
        ws.row_dimensions[dst_row].height = ws.row_dimensions[src_row].height
    for c in range(1, ws.max_column + 1):
        src_cell = ws.cell(src_row, c)
        dst_cell = ws.cell(dst_row, c)
        if src_cell.has_style:
            dst_cell.font = copy(src_cell.font)
            dst_cell.fill = copy(src_cell.fill)
            dst_cell.border = copy(src_cell.border)
            dst_cell.alignment = copy(src_cell.alignment)
            dst_cell.number_format = src_cell.number_format


_XL_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
ET.register_namespace("", _XL_NS)


def snapshot_formula_cached_values(xlsx_path: Path) -> Dict[str, Dict[str, Tuple[str, Optional[str]]]]:
    """Capture cached <v> values (and cell 't' type) for all formula cells in an .xlsx archive."""
    cache: Dict[str, Dict[str, Tuple[str, Optional[str]]]] = {}
    try:
        with zipfile.ZipFile(xlsx_path, "r") as zf:
            for name in zf.namelist():
                if not (name.startswith("xl/worksheets/sheet") and name.endswith(".xml")):
                    continue
                root = ET.fromstring(zf.read(name))
                sheet_map: Dict[str, Tuple[str, Optional[str]]] = {}
                for c in root.iter(f"{{{_XL_NS}}}c"):
                    f_el = c.find(f"{{{_XL_NS}}}f")
                    v_el = c.find(f"{{{_XL_NS}}}v")
                    coord = c.attrib.get("r")
                    if f_el is not None and v_el is not None and v_el.text is not None and coord:
                        sheet_map[coord] = (v_el.text, c.attrib.get("t"))
                if sheet_map:
                    cache[name] = sheet_map
    except Exception:
        pass
    return cache


def restore_formula_cached_values(
    xlsx_path: Path,
    cache: Dict[str, Dict[str, Tuple[str, Optional[str]]]],
) -> None:
    """Re-inject cached <v> values into formula cells after openpyxl.save() strips them."""
    if not cache:
        return
    try:
        tmp_path = xlsx_path.with_suffix(".tmp.xlsx")
        with zipfile.ZipFile(xlsx_path, "r") as zin, zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                sheet_map = cache.get(item.filename)
                if sheet_map:
                    root = ET.fromstring(data)
                    modified = False
                    for c in root.iter(f"{{{_XL_NS}}}c"):
                        coord = c.attrib.get("r")
                        if not coord or coord not in sheet_map:
                            continue
                        f_el = c.find(f"{{{_XL_NS}}}f")
                        v_el = c.find(f"{{{_XL_NS}}}v")
                        if f_el is not None and (v_el is None or not (v_el.text or "").strip()):
                            val_text, orig_t = sheet_map[coord]
                            if orig_t:
                                c.set("t", orig_t)
                            elif "t" in c.attrib:
                                del c.attrib["t"]
                            if v_el is None:
                                v_el = ET.SubElement(c, f"{{{_XL_NS}}}v")
                            v_el.text = val_text
                            modified = True
                    if modified:
                        data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                zout.writestr(item, data)
        shutil.move(str(tmp_path), str(xlsx_path))
    except Exception:
        pass


def generate_updated_excel(
    source_excel_path: Path,
    excel_data: ExcelWorkbookData,
    records: List[AttendanceRecord],
    output_path: Path,
    backup_dir: Path,
    default_date_column: Optional[str] = None,
    attendance_mark_value: str = "P",
    overwrite_existing: bool = False,
    add_unmatched_records: bool = False,
) -> Dict[str, int]:
    """
    Write approved attendance records to a copy of the Master Excel workbook.
    Preserves all sheets, formulas, formatting, merges, and comments.
    """
    backup_dir.mkdir(parents=True, exist_ok=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"backup_{ts}_{source_excel_path.name}"
    shutil.copy2(source_excel_path, backup_path)

    # Copy original to output path first so everything is preserved
    shutil.copy2(source_excel_path, output_path)
    formula_cache = snapshot_formula_cached_values(source_excel_path)

    wb = openpyxl.load_workbook(output_path)
    ws = wb[excel_data.primary_sheet]

    # Map date header -> col_idx
    date_col_map: Dict[str, int] = {
        dc["header"]: dc["col_idx"] for dc in excel_data.date_columns
    }

    written_count = 0
    skipped_existing = 0
    skipped_unapproved = 0
    added_rows_count = 0
    updated_centers_dates = set()

    col_idx_by_role: Dict[str, int] = {}
    for role_key, col_letter in (excel_data.column_mapping or {}).items():
        try:
            col_idx_by_role[role_key] = column_index_from_string(str(col_letter))
        except Exception:
            pass

    def _ensure_date_col(col_header: str) -> int:
        c_idx = date_col_map.get(col_header)
        if c_idx:
            return c_idx
        remarks_col = None
        for c in range(1, ws.max_column + 1):
            h = str(ws.cell(excel_data.header_row, c).value or "").strip().lower()
            if "remark" in h:
                remarks_col = c
                break
        new_col = remarks_col if remarks_col else ws.max_column + 1
        if remarks_col:
            ws.insert_cols(new_col)
            for k, v in list(date_col_map.items()):
                if v >= new_col:
                    date_col_map[k] = v + 1
            for k, v in list(col_idx_by_role.items()):
                if v >= new_col:
                    col_idx_by_role[k] = v + 1
        hdr_cell = ws.cell(excel_data.header_row, new_col, value=col_header)
        if new_col > 1:
            prev_hdr = ws.cell(excel_data.header_row, new_col - 1)
            if prev_hdr.has_style:
                hdr_cell.font = copy(prev_hdr.font)
                hdr_cell.fill = copy(prev_hdr.fill)
                hdr_cell.border = copy(prev_hdr.border)
                hdr_cell.alignment = copy(prev_hdr.alignment)
        date_col_map[col_header] = new_col
        return new_col

    def _write_mark(row_idx: int, col_idx: int) -> bool:
        nonlocal written_count, skipped_existing
        cell = ws.cell(row_idx, col_idx)
        existing = str(cell.value or "").strip()
        if existing and not overwrite_existing:
            skipped_existing += 1
            return False
        cell.value = attendance_mark_value
        cell.fill = copy(PRESENT_FILL)
        if cell.font:
            cell.font = Font(
                name=cell.font.name,
                size=cell.font.size,
                bold=cell.font.bold,
                italic=cell.font.italic,
                color=PRESENT_FONT_COLOR,
            )
        else:
            cell.font = Font(color=PRESENT_FONT_COLOR)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        written_count += 1
        return True

    unmatched_to_add: List[AttendanceRecord] = []

    for rec in records:
        if rec.verification_status != VerificationStatus.APPROVED:
            skipped_unapproved += 1
            continue
        if not rec.matched_excel_row:
            if add_unmatched_records:
                unmatched_to_add.append(rec)
            else:
                skipped_unapproved += 1
            continue

        col_header = rec.target_date_column or default_date_column
        if not col_header:
            skipped_unapproved += 1
            continue

        col_idx = _ensure_date_col(col_header)
        if _write_mark(rec.matched_excel_row, col_idx) and rec.matched_center:
            updated_centers_dates.add((normalize_center(rec.matched_center), col_header))

    # Insert unmatched approved records into their center's block (deduplicated across dates)
    if add_unmatched_records and unmatched_to_add:
        inserted_person_rows: Dict[Tuple[str, str], int] = {}
        total_row_ptr = excel_data.total_row_index

        for rec in unmatched_to_add:
            col_header = rec.target_date_column or default_date_column
            if not col_header:
                skipped_unapproved += 1
                continue

            person_id = (
                normalize_digits(rec.contact_number)
                or normalize_digits(rec.aadhaar_number)
                or normalize_name(rec.employee_name)
            )
            norm_ctr = normalize_center(rec.center_name)
            if not person_id:
                skipped_unapproved += 1
                continue

            person_key = (person_id, norm_ctr)
            target_row = inserted_person_rows.get(person_key)
            if target_row is None:
                insert_at = _find_center_insert_row(
                    ws=ws,
                    header_row=excel_data.header_row,
                    center_col_idx=col_idx_by_role.get("center_name"),
                    target_center=rec.center_name,
                    total_row_idx=total_row_ptr,
                )
                ws.insert_rows(insert_at)
                if total_row_ptr is not None and insert_at <= total_row_ptr:
                    total_row_ptr += 1
                for k, v in list(inserted_person_rows.items()):
                    if v >= insert_at:
                        inserted_person_rows[k] = v + 1

                template_row = insert_at - 1 if insert_at - 1 > excel_data.header_row else excel_data.header_row + 1
                _copy_row_style(ws, template_row, insert_at)
                for c in range(1, ws.max_column + 1):
                    r_cell = ws.cell(insert_at, c)
                    r_cell.fill = copy(NEW_ROW_FILL)
                    if r_cell.font:
                        r_cell.font = Font(
                            name=r_cell.font.name,
                            size=r_cell.font.size,
                            bold=r_cell.font.bold,
                            italic=r_cell.font.italic,
                            color=NEW_ROW_FONT_COLOR,
                        )
                    else:
                        r_cell.font = Font(color=NEW_ROW_FONT_COLOR)

                field_values = {
                    "state": rec.state,
                    "city": rec.city,
                    "center_name": rec.center_name,
                    "employee_name": rec.employee_name,
                    "contact_number": rec.contact_number,
                    "aadhaar_number": rec.aadhaar_number,
                    "role": rec.role,
                }
                for role_key, val in field_values.items():
                    c_idx = col_idx_by_role.get(role_key)
                    if c_idx and val:
                        ws.cell(insert_at, c_idx, value=val)

                inserted_person_rows[person_key] = insert_at
                target_row = insert_at
                added_rows_count += 1

            rec.matched_excel_row = target_row
            rec.matched_center = rec.center_name or rec.matched_center
            col_idx = _ensure_date_col(col_header)
            if _write_mark(target_row, col_idx) and rec.center_name:
                updated_centers_dates.add((normalize_center(rec.center_name), col_header))

    # Update Summary Sheet counts if non-formula cells match center + date
    if excel_data.summary_sheet and excel_data.summary_sheet in wb.sheetnames and updated_centers_dates:
        ws_sum = wb[excel_data.summary_sheet]
        # Find header row in summary sheet
        sum_header_row = None
        sum_date_cols: Dict[str, int] = {}
        for r in range(1, min(6, ws_sum.max_row + 1)):
            for c in range(1, ws_sum.max_column + 1):
                v = str(ws_sum.cell(r, c).value or "").strip()
                if v.lower() == "center name":
                    sum_header_row = r
                if v in date_col_map:
                    sum_date_cols[v] = c
            if sum_header_row:
                break

        if sum_header_row and sum_date_cols:
            # Count P values per center & date in primary sheet
            center_col_idx = None
            for c in range(1, ws.max_column + 1):
                if "center" in str(ws.cell(excel_data.header_row, c).value or "").lower():
                    center_col_idx = c
                    break

            if center_col_idx:
                for sr in range(sum_header_row + 1, ws_sum.max_row + 1):
                    sum_center = str(ws_sum.cell(sr, 1).value or "").strip()
                    if not sum_center or "TOTAL" in sum_center.upper():
                        continue
                    # Match summary center name (e.g. "AMS – KOLKATA") to primary center (e.g. "AMS INSTITUTE")
                    sum_tokens = set(normalize_center(sum_center).replace("–", " ").replace("-", " ").split())
                    for norm_c, date_hdr in updated_centers_dates:
                        c_tokens = set(norm_c.split())
                        if sum_tokens & c_tokens - {"CENTER", "CENTRE", "EXAM", "INSTITUTE", "OF", "ONLINE"}:
                            if date_hdr in sum_date_cols and date_hdr in date_col_map:
                                sum_cell = ws_sum.cell(sr, sum_date_cols[date_hdr])
                                if not (isinstance(sum_cell.value, str) and sum_cell.value.startswith("=")):
                                    # Recount P in primary sheet for this center & date
                                    p_col = date_col_map[date_hdr]
                                    cnt = 0
                                    for pr in range(excel_data.header_row + 1, ws.max_row + 1):
                                        c_val = normalize_center(str(ws.cell(pr, center_col_idx).value or ""))
                                        if c_val == norm_c:
                                            if str(ws.cell(pr, p_col).value or "").strip().upper() == attendance_mark_value.upper():
                                                cnt += 1
                                    sum_cell.value = cnt

    wb.save(output_path)
    wb.close()

    restore_formula_cached_values(output_path, formula_cache)

    # Validate output workbook
    check_wb = openpyxl.load_workbook(output_path, read_only=True)
    _ = check_wb.sheetnames
    check_wb.close()

    return {
        "written_count": written_count,
        "skipped_existing": skipped_existing,
        "skipped_unapproved": skipped_unapproved,
        "added_rows_count": added_rows_count,
    }
