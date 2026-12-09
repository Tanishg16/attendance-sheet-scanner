import datetime
import shutil
from copy import copy
from pathlib import Path
from typing import Dict, List, Optional
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill

from app.schemas.models import AttendanceRecord, VerificationStatus
from app.services.excel_reader import ExcelWorkbookData
from app.utils.security import normalize_center


PRESENT_FILL = PatternFill(start_color="FFE2EFDA", end_color="FFE2EFDA", fill_type="solid")
PRESENT_FONT_COLOR = "FF276A3C"


def generate_updated_excel(
    source_excel_path: Path,
    excel_data: ExcelWorkbookData,
    records: List[AttendanceRecord],
    output_path: Path,
    backup_dir: Path,
    default_date_column: Optional[str] = None,
    attendance_mark_value: str = "P",
    overwrite_existing: bool = False,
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

    wb = openpyxl.load_workbook(output_path)
    ws = wb[excel_data.primary_sheet]

    # Map date header -> col_idx
    date_col_map: Dict[str, int] = {
        dc["header"]: dc["col_idx"] for dc in excel_data.date_columns
    }

    written_count = 0
    skipped_existing = 0
    skipped_unapproved = 0
    updated_centers_dates = set()

    for rec in records:
        if rec.verification_status != VerificationStatus.APPROVED:
            skipped_unapproved += 1
            continue
        if not rec.matched_excel_row:
            skipped_unapproved += 1
            continue

        col_header = rec.target_date_column or default_date_column
        if not col_header:
            skipped_unapproved += 1
            continue

        col_idx = date_col_map.get(col_header)
        if not col_idx:
            # Create a new date column before Remarks (or at the end) if needed
            remarks_col = None
            for c in range(1, ws.max_column + 1):
                h = str(ws.cell(excel_data.header_row, c).value or "").strip().lower()
                if "remark" in h:
                    remarks_col = c
                    break
            new_col = (remarks_col if remarks_col else ws.max_column + 1)
            if remarks_col:
                ws.insert_cols(new_col)
                # Shift date_col_map for any columns >= new_col
                for k, v in list(date_col_map.items()):
                    if v >= new_col:
                        date_col_map[k] = v + 1
            hdr_cell = ws.cell(excel_data.header_row, new_col, value=col_header)
            # Copy style from previous date column header
            if new_col > 1:
                prev_hdr = ws.cell(excel_data.header_row, new_col - 1)
                if prev_hdr.has_style:
                    hdr_cell.font = copy(prev_hdr.font)
                    hdr_cell.fill = copy(prev_hdr.fill)
                    hdr_cell.border = copy(prev_hdr.border)
                    hdr_cell.alignment = copy(prev_hdr.alignment)
            date_col_map[col_header] = new_col
            col_idx = new_col

        cell = ws.cell(rec.matched_excel_row, col_idx)
        existing = str(cell.value or "").strip()
        if existing and not overwrite_existing:
            skipped_existing += 1
            continue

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
        if rec.matched_center:
            updated_centers_dates.add((normalize_center(rec.matched_center), col_header))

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

    # Validate output workbook
    check_wb = openpyxl.load_workbook(output_path, read_only=True)
    _ = check_wb.sheetnames
    check_wb.close()

    return {
        "written_count": written_count,
        "skipped_existing": skipped_existing,
        "skipped_unapproved": skipped_unapproved,
    }
