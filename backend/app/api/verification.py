from typing import List, Optional
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.schemas.models import (
    ApproveRecordsRequest,
    AttendanceRecord,
    ConfidenceLevel,
    JobResultsResponse,
    MatchingStatus,
    RecordUpdateRequest,
    VerificationStatus,
)
from app.services.job_store import PROCESSED_DIR, store
from app.services.matching_service import match_records_against_excel
from app.utils.security import mask_aadhaar, mask_contact

router = APIRouter(prefix="/api/attendance", tags=["verification"])


def _build_summary(records: List[AttendanceRecord]) -> dict:
    return {
        "total": len(records),
        "matched": sum(1 for r in records if r.matching_status == MatchingStatus.MATCHED),
        "ambiguous": sum(1 for r in records if r.matching_status == MatchingStatus.AMBIGUOUS),
        "unmatched": sum(1 for r in records if r.matching_status == MatchingStatus.UNMATCHED),
        "duplicates": sum(
            1 for r in records if r.matching_status in (MatchingStatus.DUPLICATE_PDF, MatchingStatus.DUPLICATE_EXCEL)
        ),
        "center_mismatch": sum(1 for r in records if r.matching_status == MatchingStatus.CENTER_MISMATCH),
        "low_confidence": sum(1 for r in records if r.confidence_level == ConfidenceLevel.LOW),
        "approved": sum(1 for r in records if r.verification_status == VerificationStatus.APPROVED),
        "needs_review": sum(1 for r in records if r.verification_status == VerificationStatus.NEEDS_REVIEW),
    }


@router.get("/results/{job_id}", response_model=JobResultsResponse)
def get_job_results(job_id: str):
    job = store.jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    excel_entry = store.excels.get(job.excel_id)
    date_cols = [dc["header"] for dc in excel_entry["data"].date_columns] if excel_entry else []

    return JobResultsResponse(
        job_id=job.job_id,
        status=job.status,
        extracted_headers=job.extracted_headers,
        excel_date_columns=date_cols,
        selected_date_column=job.selected_date_column,
        date_match_warning=job.date_match_warning,
        records=job.records,
        summary=_build_summary(job.records),
        excel_ready=bool(job.export_path and job.export_path.exists()),
        download_url=f"/api/attendance/download/{job.job_id}" if job.export_path else None,
    )


@router.get("/excel-employees/{job_id}")
def get_excel_employees(job_id: str, q: Optional[str] = None, center: Optional[str] = None):
    job = store.jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    excel_entry = store.excels.get(job.excel_id)
    if not excel_entry:
        raise HTTPException(status_code=404, detail="Master Excel not found.")

    employees = excel_entry["data"].employees
    results = []
    q_low = (q or "").strip().lower()
    c_low = (center or "").strip().lower()
    for emp in employees:
        if c_low and c_low not in emp["center_name"].lower():
            continue
        if q_low and q_low not in emp["employee_name"].lower() and q_low not in emp["contact_digits"]:
            continue
        results.append({
            "row_number": emp["row_number"],
            "employee_name": emp["employee_name"],
            "contact_number": emp["contact_number"],
            "aadhaar_number": emp["aadhaar_number"],
            "contact_masked": mask_contact(emp["contact_number"]),
            "aadhaar_masked": mask_aadhaar(emp["aadhaar_number"]),
            "center_name": emp["center_name"],
        })
        if len(results) >= 50:
            break
    return {"employees": results}


@router.get("/crop/{job_id}/{record_id}")
def get_row_crop(job_id: str, record_id: str):
    crop_path = PROCESSED_DIR / job_id / "crops" / f"{record_id}.jpg"
    if not crop_path.exists():
        raise HTTPException(status_code=404, detail="Row crop image not found.")
    return FileResponse(crop_path, media_type="image/jpeg")


@router.patch("/records/{record_id}", response_model=AttendanceRecord)
def update_record(record_id: str, payload: RecordUpdateRequest):
    job_id = store.record_to_job.get(record_id)
    if not job_id or job_id not in store.jobs:
        raise HTTPException(status_code=404, detail="Record not found.")

    job = store.jobs[job_id]
    excel_entry = store.excels.get(job.excel_id)

    target_rec: Optional[AttendanceRecord] = None
    for r in job.records:
        if r.record_id == record_id:
            target_rec = r
            break
    if not target_rec:
        raise HTTPException(status_code=404, detail="Record not found.")

    if payload.in_time is not None:
        target_rec.in_time = payload.in_time.strip()
    if payload.out_time is not None:
        target_rec.out_time = payload.out_time.strip()
    if payload.role is not None:
        target_rec.role = payload.role.strip().upper()
    if payload.employee_name is not None:
        target_rec.employee_name = payload.employee_name.strip()
    if payload.center_name is not None:
        target_rec.center_name = payload.center_name.strip()
    if payload.attendance_date is not None:
        target_rec.attendance_date = payload.attendance_date.strip()
    if payload.target_date_column is not None:
        target_rec.target_date_column = payload.target_date_column.strip()
    if payload.signature_present is not None:
        target_rec.signature_present = payload.signature_present

    if payload.matched_excel_row is not None and excel_entry:
        target_rec.matched_excel_row = payload.matched_excel_row
        # Re-run matching for this record / batch to update status cleanly
        match_records_against_excel(job.records, excel_entry["data"], target_date_column=job.selected_date_column)

    if payload.verification_status is not None:
        target_rec.verification_status = payload.verification_status

    return target_rec


@router.post("/approve/{job_id}")
def approve_records(job_id: str, payload: ApproveRecordsRequest):
    job = store.jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    target_ids = set(payload.record_ids) if payload.record_ids is not None else None
    approved_count = 0
    skipped_reasons = []

    for rec in job.records:
        if target_ids is not None and rec.record_id not in target_ids:
            continue

        if rec.matching_status in (MatchingStatus.UNMATCHED, MatchingStatus.AMBIGUOUS, MatchingStatus.CENTER_MISMATCH):
            skipped_reasons.append(f"#{rec.serial_number} {rec.employee_name}: {rec.matching_status.value}")
            continue
        if rec.matching_status in (MatchingStatus.DUPLICATE_PDF, MatchingStatus.DUPLICATE_EXCEL) and target_ids is None:
            skipped_reasons.append(f"#{rec.serial_number} {rec.employee_name}: {rec.matching_status.value}")
            continue
        if not rec.in_time or not rec.out_time:
            skipped_reasons.append(f"#{rec.serial_number} {rec.employee_name}: missing In/Out time")
            continue
        if not rec.matched_excel_row:
            skipped_reasons.append(f"#{rec.serial_number} {rec.employee_name}: no Excel row matched")
            continue

        rec.verification_status = VerificationStatus.APPROVED
        approved_count += 1

    return {
        "approved_count": approved_count,
        "skipped_count": len(skipped_reasons),
        "skipped_reasons": skipped_reasons[:20],
        "summary": _build_summary(job.records),
    }
