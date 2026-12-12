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
    if "representative" in h or "retresentative" in h or "manager" in h:
        return "representative"
    if "emp" in h and "id" in h:
        return "employee_id"
    if "name" in h and not any(
        excl in h
        for excl in (
            "center", "centre", "state", "city", "venue", "manager",
            "representative", "retresentative", "father", "mother",
            "bank", "company", "vendor", "exam", "shift", "file", "sheet",
        )
    ):
        return "employee_name"
    if "contact" in h or "mobile" in h or "phone" in h or h.startswith("mob") or "ph no" in h or "cell" in h:
        return "contact_number"
    if "aadhar" in h or "aadhaar" in h or "adhar" in h or "adhaar" in h:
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
    wb = openpyxl.load_workbook(filepath, data_only=True)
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

    # Data-driven fallback if name/contact/aadhaar headers used unconventional wording
    if "employee_name" not in col_map or "contact_number" not in col_map or "aadhaar_number" not in col_map:
        mapped_cols = set(col_map.values()) | {dc["col_idx"] for dc in date_columns}
        sample_rows = list(ws.iter_rows(min_row=header_row + 1, max_row=header_row + 25, values_only=True))
        num_cols = max((len(r) for r in sample_rows), default=len(header_vals))
        if "contact_number" not in col_map:
            for c_idx in range(1, num_cols + 1):
                if c_idx in mapped_cols:
                    continue
                hits = sum(
                    1 for r in sample_rows
                    if c_idx - 1 < len(r) and len(normalize_digits(str(r[c_idx - 1] or ""))) == 10
                )
                if hits >= 3:
                    col_map["contact_number"] = c_idx
                    mapped_cols.add(c_idx)
                    break
        if "aadhaar_number" not in col_map:
            for c_idx in range(1, num_cols + 1):
                if c_idx in mapped_cols:
                    continue
                hits = sum(
                    1 for r in sample_rows
                    if c_idx - 1 < len(r) and len(normalize_digits(str(r[c_idx - 1] or ""))) == 12
                )
                if hits >= 3:
                    col_map["aadhaar_number"] = c_idx
                    mapped_cols.add(c_idx)
                    break
        if "employee_name" not in col_map:
            best_name_col = None
            best_hits = 0
            for c_idx in range(1, num_cols + 1):
                if c_idx in mapped_cols:
                    continue
                hits = sum(
                    1 for r in sample_rows
                    if c_idx - 1 < len(r) and re.search(r"[A-Za-z]{2,}", str(r[c_idx - 1] or ""))
                )
                if hits > best_hits:
                    best_hits = hits
                    best_name_col = c_idx
            if best_name_col is not None and best_hits >= 3:
                col_map["employee_name"] = best_name_col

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

    # Resolve vertically merged cells (e.g., State, City, Center Name, Representative)
    merged_val_map: Dict[Tuple[int, int], Any] = {}
    for rng in ws.merged_cells.ranges:
        top_val = ws.cell(rng.min_row, rng.min_col).value
        if top_val is None:
            continue
        for rr in range(rng.min_row, rng.max_row + 1):
            for cc in range(rng.min_col, rng.max_col + 1):
                if (rr, cc) != (rng.min_row, rng.min_col):
                    merged_val_map[(rr, cc)] = top_val

    for r_idx, row in enumerate(ws.iter_rows(min_row=header_row + 1, values_only=True), start=header_row + 1):
        # Check if this is a grand total row
        first_cell = str(row[0] or "").upper() if row else ""
        if "GRAND TOTAL" in first_cell or "TOTAL VERIFIED" in first_cell:
            total_row_index = r_idx
            continue

        def _get(col_1based: Optional[int]) -> str:
            if col_1based is None:
                return ""
            v = row[col_1based - 1] if col_1based - 1 < len(row) else None
            if v is None:
                v = merged_val_map.get((r_idx, col_1based))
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


_DEFAULT_THEME_COLORS = [
    "FFFFFF", "000000", "E7E6E6", "44546A",
    "4472C4", "ED7D31", "A5A5A5", "FFC000",
    "5B9BD5", "70AD47", "0563C1", "954F72",
]


def _extract_theme_colors(wb: openpyxl.Workbook) -> List[str]:
    """Parse workbook theme XML to extract the 12 base theme hex colors."""
    colors = list(_DEFAULT_THEME_COLORS)
    theme_bytes = getattr(wb, "loaded_theme", None)
    if not theme_bytes:
        return colors
    try:
        import xml.etree.ElementTree as ET
        root = ET.fromstring(theme_bytes)
        ns = {"a": "http://schemas.openxmlformats.org/drawingml/2006/main"}
        clr_scheme = root.find(".//a:clrScheme", ns)
        if clr_scheme is None:
            return colors
        tag_order = [
            "lt1", "dk1", "lt2", "dk2",
            "accent1", "accent2", "accent3", "accent4",
            "accent5", "accent6", "hlink", "folHlink",
        ]
        for idx, tag in enumerate(tag_order):
            el = clr_scheme.find(f"a:{tag}", ns)
            if el is None:
                continue
            srgb = el.find("a:srgbClr", ns)
            sys_clr = el.find("a:sysClr", ns)
            if srgb is not None and srgb.attrib.get("val"):
                colors[idx] = srgb.attrib["val"].upper()
            elif sys_clr is not None and sys_clr.attrib.get("lastClr"):
                colors[idx] = sys_clr.attrib["lastClr"].upper()
    except Exception:
        pass
    return colors


def _apply_tint(hex_rgb: str, tint: float) -> str:
    """Apply OpenXML tint (-1.0 to 1.0) to a 6-char hex RGB color."""
    if not tint:
        return f"#{hex_rgb}"
    r = int(hex_rgb[0:2], 16)
    g = int(hex_rgb[2:4], 16)
    b = int(hex_rgb[4:6], 16)
    if tint < 0:
        factor = 1.0 + tint
        r = int(round(r * factor))
        g = int(round(g * factor))
        b = int(round(b * factor))
    else:
        r = int(round(r * (1.0 - tint) + 255 * tint))
        g = int(round(g * (1.0 - tint) + 255 * tint))
        b = int(round(b * (1.0 - tint) + 255 * tint))
    r = max(0, min(255, r))
    g = max(0, min(255, g))
    b = max(0, min(255, b))
    return f"#{r:02X}{g:02X}{b:02X}"


def _resolve_color(color_obj: Any, theme_colors: List[str], is_fill: bool = False) -> Optional[str]:
    if color_obj is None:
        return None
    ctype = getattr(color_obj, "type", None)
    if ctype == "rgb":
        rgb = str(color_obj.rgb or "").upper()
        if len(rgb) == 8:
            if rgb == "00000000" and is_fill:
                return None
            if rgb.startswith("00") and is_fill:
                return None
            return f"#{rgb[2:]}"
        if len(rgb) == 6:
            return f"#{rgb}"
    elif ctype == "theme":
        t_idx = color_obj.theme
        if isinstance(t_idx, int) and 0 <= t_idx < len(theme_colors):
            base = theme_colors[t_idx]
            tint = float(getattr(color_obj, "tint", 0.0) or 0.0)
            return _apply_tint(base, tint)
    elif ctype == "indexed":
        idx = color_obj.indexed
        from openpyxl.styles.colors import COLOR_INDEX
        if isinstance(idx, int) and 0 <= idx < len(COLOR_INDEX):
            rgb = COLOR_INDEX[idx]
            if len(rgb) == 8 and rgb != "00000000":
                return f"#{rgb[2:]}"
    return None


def _format_cell_value(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, datetime.datetime):
        if val.hour == 0 and val.minute == 0 and val.second == 0:
            return val.strftime("%d-%b-%Y")
        return val.strftime("%d-%b-%Y %H:%M")
    if isinstance(val, datetime.date):
        return val.strftime("%d-%b-%Y")
    if isinstance(val, float):
        if val.is_integer():
            return str(int(val))
        return f"{val:.2f}".rstrip("0").rstrip(".")
    return str(val)


def read_workbook_view(filepath: Path) -> Dict[str, Any]:
    """Read all sheets with exact cell values, formulas, colors, fonts, merges, and dimensions."""
    wb_f = openpyxl.load_workbook(filepath, data_only=False)
    wb_v = openpyxl.load_workbook(filepath, data_only=True)
    theme_colors = _extract_theme_colors(wb_f)

    sheets: List[Dict[str, Any]] = []

    for name in wb_f.sheetnames:
        ws_f = wb_f[name]
        ws_v = wb_v[name]

        max_row = min(ws_f.max_row or 1, 800)
        max_col = min(ws_f.max_column or 1, 80)

        # Column widths in px
        col_widths: List[int] = []
        for c in range(1, max_col + 1):
            col_letter = openpyxl.utils.get_column_letter(c)
            dim = ws_f.column_dimensions.get(col_letter)
            w = getattr(dim, "width", None) if dim else None
            if w and w > 0:
                col_widths.append(max(45, min(360, int(w * 7.5 + 10))))
            else:
                col_widths.append(100)

        # Merged cells map
        merges: Dict[Tuple[int, int], Dict[str, int]] = {}
        covered_cells = set()
        for rng in ws_f.merged_cells.ranges:
            if rng.min_row > max_row or rng.min_col > max_col:
                continue
            r_end = min(rng.max_row, max_row)
            c_end = min(rng.max_col, max_col)
            merges[(rng.min_row, rng.min_col)] = {
                "rowSpan": r_end - rng.min_row + 1,
                "colSpan": c_end - rng.min_col + 1,
            }
            for rr in range(rng.min_row, r_end + 1):
                for cc in range(rng.min_col, c_end + 1):
                    if (rr, cc) != (rng.min_row, rng.min_col):
                        covered_cells.add((rr, cc))

        rows_data: List[Dict[str, Any]] = []
        for r in range(1, max_row + 1):
            r_dim = ws_f.row_dimensions.get(r)
            r_height_pt = getattr(r_dim, "height", None) if r_dim else None
            r_height = max(22, min(120, int(r_height_pt * 1.33))) if r_height_pt else 24

            cells_data: List[Optional[Dict[str, Any]]] = []
            for c in range(1, max_col + 1):
                if (r, c) in covered_cells:
                    cells_data.append(None)
                    continue

                cell_f = ws_f.cell(r, c)
                cell_v = ws_v.cell(r, c)
                raw_f = cell_f.value
                raw_v = cell_v.value

                formula = None
                if isinstance(raw_f, str) and raw_f.startswith("="):
                    formula = raw_f
                    display_val = _format_cell_value(raw_v) if raw_v is not None else raw_f
                else:
                    display_val = _format_cell_value(raw_f)

                style: Dict[str, Any] = {}
                fill = cell_f.fill
                if fill and fill.fill_type and fill.fill_type != "none":
                    bg = _resolve_color(fill.fgColor, theme_colors, is_fill=True)
                    if bg:
                        style["bg"] = bg

                font = cell_f.font
                if font:
                    fg = _resolve_color(font.color, theme_colors, is_fill=False)
                    if fg:
                        style["fg"] = fg
                    if font.bold:
                        style["bold"] = True
                    if font.italic:
                        style["italic"] = True
                    if font.underline and font.underline != "none":
                        style["underline"] = True
                    if font.size and font.size != 11:
                        style["fontSize"] = int(font.size)

                align = cell_f.alignment
                if align:
                    if align.horizontal and align.horizontal != "general":
                        style["align"] = align.horizontal
                    if align.vertical:
                        style["valign"] = align.vertical
                    if align.wrap_text:
                        style["wrap"] = True

                border = cell_f.border
                if border:
                    b_sides = {}
                    for side_name in ("top", "bottom", "left", "right"):
                        side = getattr(border, side_name, None)
                        if side and side.style:
                            b_col = _resolve_color(side.color, theme_colors, is_fill=False) or "#4b5563"
                            b_sides[side_name] = {
                                "style": side.style,
                                "color": b_col,
                            }
                    if b_sides:
                        style["borders"] = b_sides

                merge_info = merges.get((r, c))
                cell_obj: Dict[str, Any] = {
                    "v": display_val,
                }
                if formula:
                    cell_obj["f"] = formula
                if style:
                    cell_obj["s"] = style
                if merge_info:
                    cell_obj["rowSpan"] = merge_info["rowSpan"]
                    cell_obj["colSpan"] = merge_info["colSpan"]

                cells_data.append(cell_obj)

            rows_data.append({
                "row_number": r,
                "height": r_height,
                "cells": cells_data,
            })

        sheets.append({
            "name": name,
            "max_row": max_row,
            "max_col": max_col,
            "col_widths": col_widths,
            "rows": rows_data,
        })

    wb_f.close()
    wb_v.close()
    return {"sheets": sheets}

