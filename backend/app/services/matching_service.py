from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Tuple

from app.schemas.models import (
    AttendanceRecord,
    ConfidenceLevel,
    MatchCandidate,
    MatchingStatus,
    VerificationStatus,
)
from app.services.excel_reader import ExcelWorkbookData
from app.utils.security import (
    mask_aadhaar,
    mask_contact,
    normalize_center,
    normalize_digits,
    normalize_name,
)


def _name_similarity(a: str, b: str) -> float:
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def _center_matches(pdf_center: str, excel_center: str) -> bool:
    nc_pdf = normalize_center(pdf_center)
    nc_xls = normalize_center(excel_center)
    if not nc_pdf or not nc_xls:
        return False
    if nc_pdf == nc_xls or nc_pdf in nc_xls or nc_xls in nc_pdf:
        return True
    compact_pdf = nc_pdf.replace(" ", "")
    compact_xls = nc_xls.replace(" ", "")
    return compact_pdf == compact_xls or compact_pdf in compact_xls or compact_xls in compact_pdf


def _digit_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def _score_employees(
    pool: List[Dict[str, Any]],
    pdf_contact: str,
    pdf_aadhaar: str,
    pdf_name: str,
    pdf_center: str,
) -> List[Tuple[float, Dict[str, Any], str, bool]]:
    """Score candidate Excel rows against one extracted PDF record."""
    scored: List[Tuple[float, Dict[str, Any], str, bool]] = []
    pdf_mob10 = pdf_contact[-10:] if len(pdf_contact) >= 10 else pdf_contact
    pdf_aad12 = pdf_aadhaar[-12:] if len(pdf_aadhaar) >= 12 else pdf_aadhaar

    for emp in pool:
        same_center = _center_matches(pdf_center, emp["center_name"])
        emp_mob = emp["contact_digits"]
        emp_mob10 = emp_mob[-10:] if len(emp_mob) >= 10 else emp_mob
        emp_aad = emp["aadhaar_digits"]
        emp_aad12 = emp_aad[-12:] if len(emp_aad) >= 12 else emp_aad

        contact_match = len(pdf_mob10) == 10 and len(emp_mob10) == 10 and pdf_mob10 == emp_mob10
        aadhaar_match = len(pdf_aad12) == 12 and len(emp_aad12) == 12 and pdf_aad12 == emp_aad12
        name_sim = _name_similarity(pdf_name, emp["employee_name"])

        score = 0.0
        reasons = []
        if contact_match:
            score += 0.55
            reasons.append("Contact match")
        elif len(pdf_mob10) >= 8 and len(emp_mob10) == 10:
            mob_sim = _digit_similarity(pdf_mob10, emp_mob10)
            if mob_sim >= 0.80:
                score += 0.35 * mob_sim
                reasons.append(f"Fuzzy contact ({int(mob_sim * 100)}%)")

        if aadhaar_match:
            score += 0.45
            reasons.append("Aadhaar match")
        elif len(pdf_aad12) >= 10 and len(emp_aad12) == 12:
            aad_sim = _digit_similarity(pdf_aad12, emp_aad12)
            if aad_sim >= 0.83:
                score += 0.30 * aad_sim
                reasons.append(f"Fuzzy Aadhaar ({int(aad_sim * 100)}%)")

        if name_sim >= 0.85:
            score += 0.30 * name_sim
            reasons.append(f"Name match ({int(name_sim * 100)}%)")
        elif name_sim >= 0.60:
            score += 0.15 * name_sim
            reasons.append(f"Partial name ({int(name_sim * 100)}%)")

        if same_center and score > 0:
            score += 0.20
            reasons.append("Center match")

        if score >= 0.35:
            scored.append((score, emp, ", ".join(reasons), same_center))

    scored.sort(key=lambda x: x[0], reverse=True)
    return scored


def match_records_against_excel(
    records: List[AttendanceRecord],
    excel_data: ExcelWorkbookData,
    target_date_column: Optional[str] = None,
) -> List[AttendanceRecord]:
    """Match extracted PDF attendance records against normalized Master Excel rows."""
    employees = excel_data.employees

    # Resolve target date column from PDF date if not explicitly specified
    date_col_by_iso = {dc["iso_date"]: dc["header"] for dc in excel_data.date_columns}

    seen_excel_rows: Dict[Tuple[int, str], str] = {}  # (row_number, date_key) -> first record_id
    seen_pdf_keys: Dict[Tuple[str, str], str] = {}    # (contact|aadhaar|name, date_key) -> first record_id

    for rec in records:
        rec.notes = [n for n in rec.notes if not n.startswith("Match:")]
        rec.match_candidates = []

        # Determine target date column for this record
        col_header = target_date_column or rec.target_date_column
        if not col_header and rec.attendance_date:
            col_header = date_col_by_iso.get(rec.attendance_date)
        rec.target_date_column = col_header
        date_key = (col_header or rec.attendance_date or "__no_date__").strip()

        pdf_contact = normalize_digits(rec.contact_number)
        pdf_aadhaar = normalize_digits(rec.aadhaar_number)
        pdf_name = normalize_name(rec.employee_name)
        pdf_center = normalize_center(rec.center_name)
        pdf_state = normalize_name(rec.state).replace(" ", "")
        pdf_city = normalize_name(rec.city).replace(" ", "")

        # Check duplicate in PDF batch (only within the same attendance date)
        pdf_key = pdf_contact if len(pdf_contact) >= 10 else (pdf_aadhaar if len(pdf_aadhaar) >= 12 else pdf_name)
        is_dup_pdf = False
        if pdf_key and (pdf_key, date_key) in seen_pdf_keys:
            is_dup_pdf = True
            rec.notes.append(f"Duplicate entry in PDF batch for {date_key} (same as {seen_pdf_keys[(pdf_key, date_key)]})")
        elif pdf_key:
            seen_pdf_keys[(pdf_key, date_key)] = rec.record_id

        # Step 1: Filter by State + City + Center first (if matching center rows exist in Excel)
        center_pool = [
            emp for emp in employees
            if _center_matches(pdf_center, emp["center_name"])
            and (not pdf_state or not emp["state"] or pdf_state in normalize_name(emp["state"]).replace(" ", "") or normalize_name(emp["state"]).replace(" ", "") in pdf_state)
            and (not pdf_city or not emp["city"] or pdf_city in normalize_name(emp["city"]).replace(" ", "") or normalize_name(emp["city"]).replace(" ", "") in pdf_city)
        ]
        if not center_pool and pdf_center:
            center_pool = [emp for emp in employees if _center_matches(pdf_center, emp["center_name"])]
        search_pool = center_pool if center_pool else employees

        # Step 2: Score employees within the filtered pool, falling back to full workbook if none match
        scored = _score_employees(search_pool, pdf_contact, pdf_aadhaar, pdf_name, pdf_center)
        if not scored and search_pool is not employees:
            scored = _score_employees(employees, pdf_contact, pdf_aadhaar, pdf_name, pdf_center)

        # Build top candidates for UI
        for sc, emp, reason, _ in scored[:5]:
            rec.match_candidates.append(
                MatchCandidate(
                    row_number=emp["row_number"],
                    employee_name=emp["employee_name"],
                    contact_masked=mask_contact(emp["contact_number"]),
                    aadhaar_masked=mask_aadhaar(emp["aadhaar_number"]),
                    contact_number=emp["contact_number"],
                    aadhaar_number=emp["aadhaar_number"],
                    center_name=emp["center_name"],
                    score=round(min(sc, 1.0), 3),
                    match_reason=reason,
                )
            )

        if not scored:
            rec.matching_status = MatchingStatus.UNMATCHED
            rec.matched_excel_row = None
            rec.matched_employee_name = None
            rec.matched_center = None
            rec.match_method = None
            rec.notes.append("No matching employee found in Master Excel")
            rec.verification_status = VerificationStatus.NEEDS_REVIEW
            continue

        best_score, best_emp, best_reason, best_same_center = scored[0]

        # Check if user manually pinned a row earlier
        if rec.matched_excel_row is not None:
            pinned = next((e for e in employees if e["row_number"] == rec.matched_excel_row), None)
            if pinned:
                best_emp = pinned
                best_same_center = _center_matches(pdf_center, pinned["center_name"])
                best_reason = "Manual selection"

        # Determine matching status
        # Check for ambiguity: multiple strong matches at the same center with close scores
        same_center_strong = [
            s for s in scored if s[3] and s[0] >= 0.65 and abs(s[0] - best_score) < 0.08
        ]

        # Tie-breaker 1: if multiple centers share the same name, prefer exact State + City match
        if len(same_center_strong) > 1 and (pdf_state or pdf_city):
            loc_filtered = [
                s for s in same_center_strong
                if (not pdf_state or not s[1]["state"] or pdf_state in normalize_name(s[1]["state"]).replace(" ", "") or normalize_name(s[1]["state"]).replace(" ", "") in pdf_state)
                and (not pdf_city or not s[1]["city"] or pdf_city in normalize_name(s[1]["city"]).replace(" ", "") or normalize_name(s[1]["city"]).replace(" ", "") in pdf_city)
            ]
            if loc_filtered and len(loc_filtered) < len(same_center_strong):
                same_center_strong = loc_filtered
                best_score, best_emp, best_reason, best_same_center = loc_filtered[0]

        # Tie-breaker 2: if all strong candidates are the same person (same mobile/aadhaar), pick first unused row
        if len(same_center_strong) > 1 and best_score >= 0.85:
            unique_ids = {
                (s[1]["contact_digits"][-10:] if len(s[1]["contact_digits"]) >= 10 else s[1]["aadhaar_digits"])
                for s in same_center_strong
            }
            if len(unique_ids) == 1 and "" not in unique_ids:
                unused = [s for s in same_center_strong if (s[1]["row_number"], date_key) not in seen_excel_rows]
                chosen = unused[0] if unused else same_center_strong[0]
                best_score, best_emp, best_reason, best_same_center = chosen
                same_center_strong = [chosen]

        if is_dup_pdf:
            rec.matching_status = MatchingStatus.DUPLICATE_PDF
        elif not best_same_center and best_emp["center_name"].strip() and pdf_center and rec.matched_excel_row is None:
            rec.matching_status = MatchingStatus.CENTER_MISMATCH
            rec.notes.append(f"Matched employee belongs to center '{best_emp['center_name']}', not '{rec.center_name}'")
        elif len(same_center_strong) > 1 and rec.matched_excel_row is None:
            rec.matching_status = MatchingStatus.AMBIGUOUS
            rec.notes.append(f"Multiple possible matches in center ({len(same_center_strong)} candidates)")
        elif best_score >= 0.65 or rec.matched_excel_row is not None:
            rec.matching_status = MatchingStatus.MATCHED
        else:
            rec.matching_status = MatchingStatus.AMBIGUOUS
            rec.notes.append("Low-confidence match; please verify employee")

        rec.matched_excel_row = best_emp["row_number"]
        rec.matched_employee_name = best_emp["employee_name"]
        rec.matched_center = best_emp["center_name"]
        rec.match_method = best_reason

        # Check duplicate in Excel for target date column
        if col_header:
            existing_val = best_emp["existing_attendance"].get(col_header, "")
            rec.existing_excel_value = existing_val or None
            if existing_val and rec.matching_status == MatchingStatus.MATCHED:
                rec.matching_status = MatchingStatus.DUPLICATE_EXCEL
                rec.notes.append(f"Attendance already marked in Excel for {col_header}: '{existing_val}'")
        else:
            rec.existing_excel_value = None

        # Check if same Excel row was matched by another record on the same date
        excel_date_key = (best_emp["row_number"], date_key)
        if excel_date_key in seen_excel_rows and rec.matching_status == MatchingStatus.MATCHED:
            rec.matching_status = MatchingStatus.DUPLICATE_PDF
            rec.notes.append(f"Excel row {best_emp['row_number']} already matched on {date_key} to {seen_excel_rows[excel_date_key]}")
        elif rec.matching_status == MatchingStatus.MATCHED:
            seen_excel_rows[excel_date_key] = rec.record_id

        # Verification status rules (never auto-approve!)
        if (
            rec.matching_status == MatchingStatus.MATCHED
            and rec.confidence_level == ConfidenceLevel.HIGH
            and rec.in_time
            and rec.out_time
            and rec.signature_present
        ):
            rec.verification_status = VerificationStatus.PENDING
        else:
            rec.verification_status = VerificationStatus.NEEDS_REVIEW

    return records
