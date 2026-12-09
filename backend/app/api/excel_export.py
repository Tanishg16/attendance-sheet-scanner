from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.schemas.models import GenerateExcelRequest
from app.services.excel_writer import generate_updated_excel
from app.services.job_store import BACKUPS_DIR, EXPORTS_DIR, store

router = APIRouter(prefix="/api/attendance", tags=["excel_export"])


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
    )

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
