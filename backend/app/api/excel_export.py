from typing import Any, Dict, List, Optional
import shutil
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.schemas.models import GenerateExcelRequest, VerificationStatus
from app.services.db_service import WORKBOOKS_DIR, record_attendance_updates_in_db
from app.services.excel_reader import read_master_excel
from app.services.excel_writer import generate_updated_excel
from app.services.job_store import BACKUPS_DIR, EXPORTS_DIR, store

router = APIRouter(prefix="/api/attendance", tags=["excel_export"])


class CommitJsonRequest(BaseModel):
    target_date_column: Optional[str] = None
    attendance_mark_value: str = "P"
    overwrite_existing: bool = False
    require_ink_valid: bool = True
    add_unmatched_records: bool = True


def _is_ink_valid(rec) -> bool:
    """Record must have handwritten signature ink plus in_time, out_time, and role."""
    return bool(
        rec.signature_present
        and (rec.in_time or "").strip()
        and (rec.out_time or "").strip()
        and (rec.role or "").strip()
    )


def _build_structured_ocr_json(job) -> Dict[str, Any]:
    groups_map: Dict[tuple, Dict[str, Any]] = {}
    ink_valid_count = 0
    matched_count = 0

    for rec in job.records:
        ink_valid = _is_ink_valid(rec)
        if ink_valid:
            ink_valid_count += 1
        if rec.matched_excel_row:
            matched_count += 1

        key = (
            rec.center_name or "",
            rec.attendance_date or "",
            rec.city or "",
            rec.state or "",
        )
        if key not in groups_map:
            groups_map[key] = {
                "center_name": rec.center_name or "",
                "date": rec.attendance_date or "",
                "city_name": rec.city or "",
                "state": rec.state or "",
                "records": [],
            }
        groups_map[key]["records"].append(
            {
                "record_id": rec.record_id,
                "name": rec.employee_name,
                "aadhaar_number": rec.aadhaar_number or rec.aadhaar_masked,
                "role": rec.role,
                "contact_number": rec.contact_number or rec.contact_masked,
                "in_time": rec.in_time,
                "out_time": rec.out_time,
                "signature": bool(rec.signature_present),
                "signature_ink_ratio": round(float(rec.signature_ink_ratio or 0.0), 4),
                "ink_valid": ink_valid,
                "matched_excel_row": rec.matched_excel_row,
                "matching_status": rec.matching_status.value,
                "verification_status": rec.verification_status.value,
            }
        )

    return {
        "job_id": job.job_id,
        "excel_id": job.excel_id,
        "target_date_column": job.selected_date_column,
        "groups": list(groups_map.values()),
        "summary": {
            "total_records": len(job.records),
            "ink_valid_records": ink_valid_count,
            "matched_records": matched_count,
        },
    }


@router.get("/ocr-json/{job_id}")
def get_structured_ocr_json(job_id: str):
    """Return PaddleOCR extracted records grouped by center, date, city, and state."""
    job = store.jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    return _build_structured_ocr_json(job)


@router.post("/commit-json/{job_id}")
def commit_ocr_json_to_excel(job_id: str, req: CommitJsonRequest):
    """
    Validate ink-written records from OCR JSON and permanently update the saved Master Excel.
    """
    job = store.jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")

    approved_count = 0
    for rec in job.records:
        if rec.verification_status == VerificationStatus.REJECTED:
            continue
        if not rec.matched_excel_row and not req.add_unmatched_records:
            continue
        if not req.require_ink_valid or _is_ink_valid(rec):
            rec.verification_status = VerificationStatus.APPROVED
            approved_count += 1

    gen_req = GenerateExcelRequest(
        target_date_column=req.target_date_column,
        attendance_mark_value=req.attendance_mark_value,
        overwrite_existing=req.overwrite_existing,
        add_unmatched_records=req.add_unmatched_records,
    )
    export_res = generate_excel(job_id, gen_req)
    return {
        **export_res,
        "approved_committed": approved_count,
        "ocr_json": _build_structured_ocr_json(job),
    }


@router.post("/generate-excel/{job_id}")
def generate_excel(job_id: str, req: GenerateExcelRequest):
    job = store.jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    excel_entry = store.excels.get(job.excel_id)
    if not excel_entry:
        raise HTTPException(status_code=404, detail="Original Master Excel not found.")

    target_col = req.target_date_column or job.selected_date_column
    if not target_col:
        raise HTTPException(
            status_code=400,
            detail="Target date column is required because the extracted PDF date did not match an existing Excel column.",
        )

    job.selected_date_column = target_col
    orig_name = excel_entry["filename"]
    stem = orig_name.rsplit(".", 1)[0]
    ext = orig_name.rsplit(".", 1)[1] if "." in orig_name else "xlsx"
    out_path = EXPORTS_DIR / job_id / f"{stem}_Updated.{ext}"

    stats = generate_updated_excel(
        source_excel_path=excel_entry["path"],
        excel_data=excel_entry["data"],
        records=job.records,
        output_path=out_path,
        backup_dir=BACKUPS_DIR / job_id,
        default_date_column=target_col,
        attendance_mark_value=req.attendance_mark_value,
        overwrite_existing=req.overwrite_existing,
        add_unmatched_records=req.add_unmatched_records,
    )

    db_updates = [
        {
            "row_number": rec.matched_excel_row,
            "date_header": rec.target_date_column or target_col,
            "mark_value": req.attendance_mark_value,
        }
        for rec in job.records
        if rec.verification_status == VerificationStatus.APPROVED and rec.matched_excel_row
    ]
    latest_wb_path = WORKBOOKS_DIR / job.excel_id / f"latest_{orig_name}"
    latest_wb_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(out_path, latest_wb_path)
    updated_excel_data = read_master_excel(latest_wb_path)
    record_attendance_updates_in_db(
        job.excel_id,
        db_updates,
        updated_path=latest_wb_path,
        updated_data=updated_excel_data,
    )
    excel_entry["path"] = latest_wb_path
    excel_entry["data"] = updated_excel_data

    job.export_path = out_path
    return {
        "job_id": job_id,
        "filename": out_path.name,
        "download_url": f"/api/attendance/download/{job_id}",
        **stats,
    }


@router.get("/download/{job_id}")
def download_excel(job_id: str):
    job = store.jobs.get(job_id)
    if not job or not job.export_path or not job.export_path.exists():
        raise HTTPException(status_code=404, detail="Updated Excel file not generated yet.")

    return FileResponse(
        path=job.export_path,
        filename=job.export_path.name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
