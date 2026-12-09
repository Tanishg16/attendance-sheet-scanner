import datetime
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import openpyxl

from app.utils.security import normalize_center, normalize_digits, normalize_name


MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}


def parse_date_header(val: Any) -> Optional[str]:
    """Parse an Excel date header like \"28th Sep'26\" or datetime into YYYY-MM-DD."""
    if val is None:
        return None
    if isinstance(val, (datetime.datetime, datetime.date)):
        return val.strftime("%Y-%m-%d")
    s = str(val).strip()
    if not s:
        return None

    # Pattern: 28th Sep'26 or 01st Oct'26 or 29 Sep 2026
    m = re.match(r"^(\d{1,2})(?:st|nd|rd|th)?[\s\-/]+([A-Za-z]+)[\s'\-/]+(\d{2,4})$", s, re.IGNORECASE)
    if m:
        day = int(m.group(1))
        mon_str = m.group(2).lower()[:4]
        mon = MONTH_MAP.get(mon_str) or MONTH_MAP.get(mon_str[:3])
        year = int(m.group(3))
        if year < 100:
            year += 2000
        if mon and 1 <= day <= 31:
            try:
                return datetime.date(year, mon, day).strftime("%Y-%m-%d")
            except ValueError:
                return None

    # Pattern: DD-MM-YYYY or DD/MM/YYYY
    m2 = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})$", s)
    if m2:
        day, mon, year = int(m2.group(1)), int(m2.group(2)), int(m2.group(3))
        if year < 100:
            year += 2000
        try:
            return datetime.date(year, mon, day).strftime("%Y-%m-%d")
        except ValueError:
            return None

    # Pattern: YYYY-MM-DD
    m3 = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$", s)
    if m3:
        year, mon, day = int(m3.group(1)), int(m3.group(2)), int(m3.group(3))
        try:
            return datetime.date(year, mon, day).strftime("%Y-%m-%d")
        except ValueError:
            return None

    return None


def _match_header_role(header_text: str) -> Optional[str]:
    h = header_text.strip().lower()
    if not h:
        return None
    if "state" == h or h.startswith("state"):
        return "state"
    if "city" == h or h.startswith("city"):
        return "city"
    if "center" in h or "centre" in h:
        return "center_name"
    if "representative" in h or "manager" in h:
        return "representative"
    if "emp" in h and "id" in h:
        return "employee_id"
    if "name" in h and ("inv" in h or "rdm" in h or "emp" in h or "staff" in h or h == "name"):
        return "employee_name"
    if "contact" in h or "mobile" in h or "phone" in h:
        return "contact_number"
    if "aadhar" in h or "aadhaar" in h:
        return "aadhaar_number"
    if "remark" in h:
        return "remarks"
    return None


class ExcelWorkbookData:
    def __init__(
        self,
        filepath: Path,
        sheet_names: List[str],
        primary_sheet: str,
        summary_sheet: Optional[str],
        header_row: int,
        column_mapping: Dict[str, Any],
        date_columns: List[Dict[str, Any]],
        employees: List[Dict[str, Any]],
        centers: List[str],
        total_row_index: Optional[int] = None,
        raw_headers: Optional[List[str]] = None,
    ):
        self.filepath = filepath
        self.sheet_names = sheet_names
        self.primary_sheet = primary_sheet
        self.summary_sheet = summary_sheet
        self.header_row = header_row
        self.column_mapping = column_mapping
        self.date_columns = date_columns  # [{"col_idx": int, "header": str, "iso_date": str}]
        self.employees = employees
        self.centers = centers
        self.total_row_index = total_row_index
        self.raw_headers = raw_headers or []


def read_master_excel(filepath: Path, custom_mapping: Optional[Dict[str, int]] = None) -> ExcelWorkbookData:
    """Read and normalize the Master Excel workbook without modifying it."""
    wb = openpyxl.load_workbook(filepath, data_only=True, read_only=True)
    sheet_names = list(wb.sheetnames)

    primary_sheet = None
    summary_sheet = None
    header_row = 1
    best_score = -1

    for name in sheet_names:
        ws = wb[name]
        lname = name.lower()
        if "summary" in lname or "headcount" in lname:
            summary_sheet = name
        # Scan first 5 rows for employee tracker headers
        for r_idx, row in enumerate(ws.iter_rows(min_row=1, max_row=5, values_only=True), start=1):
            score = 0
            for val in row:
                if val is None:
                    continue
                role = _match_header_role(str(val))
                if role in ("employee_name", "contact_number", "aadhaar_number", "center_name"):
                    score += 2
                elif parse_date_header(val):
                    score += 1
            if score > best_score:
                best_score = score
                primary_sheet = name
                header_row = r_idx

    if primary_sheet is None:
        primary_sheet = sheet_names[0]

    ws = wb[primary_sheet]
    header_vals = []
    for row in ws.iter_rows(min_row=header_row, max_row=header_row, values_only=True):
        header_vals = list(row)
        break

    col_map: Dict[str, int] = {}
    date_columns: List[Dict[str, Any]] = []

    for c_idx, val in enumerate(header_vals, start=1):
        if val is None:
            continue
        s_val = str(val).strip()
        iso = parse_date_header(val)
        if iso:
            date_columns.append({
                "col_idx": c_idx,
                "col_letter": openpyxl.utils.get_column_letter(c_idx),
                "header": s_val,
                "iso_date": iso,
            })
            continue
        role = _match_header_role(s_val)
        if role and role not in col_map:
            col_map[role] = c_idx

    if custom_mapping:
        col_map.update(custom_mapping)

    employees: List[Dict[str, Any]] = []
    centers_set = set()
    total_row_index: Optional[int] = None

    name_col = col_map.get("employee_name")
    contact_col = col_map.get("contact_number")
    aadhaar_col = col_map.get("aadhaar_number")
    center_col = col_map.get("center_name")
    state_col = col_map.get("state")
    city_col = col_map.get("city")
    rep_col = col_map.get("representative")
    emp_id_col = col_map.get("employee_id")

    for r_idx, row in enumerate(ws.iter_rows(min_row=header_row + 1, values_only=True), start=header_row + 1):
        # Check if this is a grand total row
        first_cell = str(row[0] or "").upper() if row else ""
        if "GRAND TOTAL" in first_cell or "TOTAL VERIFIED" in first_cell:
            total_row_index = r_idx
            continue

        def _get(col_1based: Optional[int]) -> str:
            if col_1based is None or col_1based - 1 >= len(row):
                return ""
            v = row[col_1based - 1]
            if v is None:
                return ""
            if isinstance(v, float) and v.is_integer():
                return str(int(v))
            return str(v).strip()

        emp_name = _get(name_col)
        if not emp_name:
            continue

        center_name = _get(center_col)
        if center_name:
            centers_set.add(center_name)

        contact = _get(contact_col)
        aadhaar = _get(aadhaar_col)

        existing_att: Dict[str, str] = {}
        for dc in date_columns:
            c_idx = dc["col_idx"]
            if c_idx - 1 < len(row) and row[c_idx - 1] is not None:
                existing_att[dc["header"]] = str(row[c_idx - 1]).strip()

        raw_cells = []
        for idx_c in range(len(header_vals)):
            v = row[idx_c] if idx_c < len(row) else None
            if v is None:
                raw_cells.append("")
            elif isinstance(v, float) and v.is_integer():
                raw_cells.append(str(int(v)))
            else:
                raw_cells.append(str(v).strip())

        employees.append({
            "row_number": r_idx,
            "employee_id": _get(emp_id_col),
            "state": _get(state_col),
            "city": _get(city_col),
            "center_name": center_name,
            "center_norm": normalize_center(center_name),
            "representative": _get(rep_col),
            "employee_name": emp_name,
            "name_norm": normalize_name(emp_name),
            "contact_number": contact,
            "contact_digits": normalize_digits(contact),
            "aadhaar_number": aadhaar,
            "aadhaar_digits": normalize_digits(aadhaar),
            "existing_attendance": existing_att,
            "raw_cells": raw_cells,
        })

    wb.close()

    raw_headers = [str(h).strip() if h is not None else "" for h in header_vals]

    return ExcelWorkbookData(
        filepath=filepath,
        sheet_names=sheet_names,
        primary_sheet=primary_sheet,
        summary_sheet=summary_sheet,
        header_row=header_row,
        column_mapping={k: openpyxl.utils.get_column_letter(v) for k, v in col_map.items()},
        date_columns=date_columns,
        employees=employees,
        centers=sorted(centers_set),
        total_row_index=total_row_index,
        raw_headers=raw_headers,
    )
