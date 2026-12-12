import os
import threading
import time
import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.schemas.models import (
    AttendanceRecord,
    ConfidenceLevel,
    OcrModel,
    ProcessRequest,
    ProcessingStatusResponse,
)
from app.services.db_service import get_recent_logs, log_activity
from app.services.excel_reader import read_master_excel
from app.services.gemini_ocr_service import (
    extract_rows_from_page_with_gemini,
    is_gemini_ocr_enabled,
)
from app.services.image_service import deskew_image
from app.services.job_store import PROCESSED_DIR, JobState, store
from app.services.matching_service import match_records_against_excel
from app.services.paddle_ocr_service import is_english_rec_model_active
from app.services.pdf_service import iter_pdf_pages_as_images
from app.services.template_service import extract_rows_from_page
from app.services.veryfi_service import (
    extract_rows_from_page_with_veryfi,
    is_veryfi_enabled,
)
from app.utils.security import mask_aadhaar, mask_contact, normalize_digits

router = APIRouter(prefix="/api/attendance", tags=["processing"])

MAX_CONCURRENT_OCR_JOBS = max(1, int(os.getenv("MAX_CONCURRENT_OCR_JOBS", "2")))
_ocr_semaphore = threading.Semaphore(MAX_CONCURRENT_OCR_JOBS)


def _format_date_column_header(iso_date: str) -> str:
    """Format YYYY-MM-DD into DD-MM-YYYY for newly created Excel date columns."""
    parts = (iso_date or "").strip().split("-")
    if len(parts) == 3 and len(parts[0]) == 4:
        return f"{parts[2]}-{parts[1]}-{parts[0]}"
    return iso_date


def _update_job(job: JobState, stage_index: int, stage: str, progress: int, message: str):
    job.stage_index = stage_index
    job.stage = stage
    job.progress_percent = progress
    job.message = message


def _run_processing_job(job: JobState, req: ProcessRequest):
    job.message = "Waiting in processing queue..."
    with _ocr_semaphore:
        try:
            job.status = "processing"
            _update_job(job, 1, "Validating files", 5, "Validating uploaded PDF batch and Master Excel workbook...")

            batch_files = store.batches.get(req.batch_id)
            excel_entry = store.excels.get(req.excel_id)
            if not batch_files or not excel_entry:
                raise ValueError("Uploaded batch or Master Excel session not found.")

            crops_dir = PROCESSED_DIR / job.job_id / "crops"
            crops_dir.mkdir(parents=True, exist_ok=True)

            total_pages = sum(f["page_count"] for f in batch_files)
            job.total_pages = max(1, total_pages)
            all_records = []
            headers_collected: List[Dict] = []
            serial = 1
            processed_pages = 0

            for f_info in batch_files:
                pdf_path = f_info["path"]
                fname = f_info["filename"]
                _update_job(job, 2, "Reading attendance PDF", 12, f"Reading PDF '{fname}' ({f_info['page_count']} pages)...")

                last_valid_date = ""
                for page_num, img in iter_pdf_pages_as_images(pdf_path, dpi=250):
                    processed_pages += 1
                    job.current_page = processed_pages
                    base_pct = 15 + int((processed_pages - 1) / max(1, total_pages) * 55)

                    _update_job(job, 3, "Detecting attendance template", base_pct, f"Page {page_num}/{total_pages}: Deskewing & detecting table grid...")
                    img, _skew = deskew_image(img)

                    _update_job(job, 4, "Extracting printed information", base_pct + 4, f"Page {page_num}/{total_pages}: Extracting headers, names, contacts & Aadhaar...")
                    _update_job(job, 5, "Recognizing handwritten In/Out Times", base_pct + 8, f"Page {page_num}/{total_pages}: Recognizing handwritten In/Out Times, roles & signatures ({req.ocr_model.value})...")

                    if req.ocr_model == OcrModel.VERYFI:
                        hdr, recs = extract_rows_from_page_with_veryfi(img, page_num, fname, serial, crops_dir, job.job_id)
                    elif req.ocr_model == OcrModel.GEMINI:
                        hdr, recs = extract_rows_from_page_with_gemini(img, page_num, fname, serial, crops_dir, job.job_id)
                    else:
                        page_span = max(8, int(55 / max(1, total_pages)) - 8)

                        def _on_row_progress(done_rows: int, total_rows: int):
                            pct = min(70, base_pct + 8 + int((done_rows / max(1, total_rows)) * page_span))
                            _update_job(
                                job,
                                5,
                                "Recognizing handwritten In/Out Times",
                                pct,
                                f"Page {page_num}/{total_pages}: Scanning row {done_rows}/{total_rows} (paddle)...",
                            )

                        hdr, recs = extract_rows_from_page(
                            img, page_num, fname, serial, crops_dir, job.job_id, progress_cb=_on_row_progress
                        )

                    if hdr.get("attendance_date"):
                        last_valid_date = hdr["attendance_date"]
                    elif last_valid_date:
                        hdr["attendance_date"] = last_valid_date
                        for r in recs:
                            if not r.attendance_date or len(r.attendance_date) < 8:
                                r.attendance_date = last_valid_date

                    headers_collected.append({"file": fname, "page": page_num, **hdr})
                    all_records.extend(recs)
                    job.recent_records.extend(
                        {
                            "serial_number": r.serial_number,
                            "employee_name": r.employee_name,
                            "contact_masked": r.contact_masked,
                            "in_time": r.in_time,
                            "out_time": r.out_time,
                            "role": r.role,
                            "confidence_level": r.confidence_level.value,
                        }
                        for r in recs
                    )
                    serial += len(recs)

            _update_job(job, 6, "Extracting handwritten role", 72, f"Completed OCR extraction for {len(all_records)} employee rows.")
            _update_job(job, 7, "Detecting signature presence", 76, "Verified signature ink presence across all extracted rows.")

            _update_job(job, 8, "Reading Master Excel", 82, f"Loading Master Excel '{excel_entry['filename']}'...")
            excel_data = read_master_excel(
                excel_entry["path"],
                custom_mapping=excel_entry.get("custom_mapping"),
            )
            excel_entry["data"] = excel_data

            selected_col = req.target_date_column
            date_warning = None
            iso_to_hdr = {dc["iso_date"]: dc["header"] for dc in excel_data.date_columns}
            extracted_dates = [h.get("attendance_date") for h in headers_collected if h.get("attendance_date")]

            if not selected_col and extracted_dates:
                # Assign per-record target_date_column so multi-date PDFs mark each date's own column
                missing_cols = []
                for r in all_records:
                    if r.attendance_date:
                        mapped = iso_to_hdr.get(r.attendance_date)
                        if mapped:
                            r.target_date_column = mapped
                        else:
                            formatted = _format_date_column_header(r.attendance_date)
                            r.target_date_column = formatted
                            if formatted not in missing_cols:
                                missing_cols.append(formatted)

                primary_iso = extracted_dates[0]
                selected_col = iso_to_hdr.get(primary_iso) or _format_date_column_header(primary_iso)
                if missing_cols:
                    joined = ", ".join(missing_cols)
                    if excel_data.date_columns:
                        date_warning = (
                            f"Date column(s) [{joined}] were not found in Master Excel "
                            f"({excel_data.date_columns[0]['header']} .. {excel_data.date_columns[-1]['header']}). "
                            "They will be created automatically when generating Excel."
                        )
                    else:
                        date_warning = (
                            f"Master Excel has no date columns. New date column(s) [{joined}] "
                            "will be created automatically when generating Excel."
                        )
            elif not selected_col and not excel_data.date_columns:
                date_warning = (
                    "Master Excel has no date columns and no date was detected from the PDF. "
                    "Please enter a New Date Column Header before generating Excel."
                )

            job.selected_date_column = selected_col
            job.date_match_warning = date_warning

            _update_job(job, 9, "Matching employee records", 90, "Matching extracted records by Employee + Center + Date...")
            # Only force a single target_date_column when the user explicitly picked one;
            # otherwise preserve each record's own date column for multi-date PDFs.
            matched_records = match_records_against_excel(
                all_records,
                excel_data,
                target_date_column=req.target_date_column,
            )

            _update_job(job, 10, "Preparing attendance updates", 96, "Preparing verification table and confidence flags...")
            with store.lock:
                job.extracted_headers = headers_collected
                job.records = matched_records
                for r in matched_records:
                    store.record_to_job[r.record_id] = job.job_id

            _update_job(job, 11, "Ready for verification", 100, f"Extracted and matched {len(matched_records)} attendance records.")
            job.status = "completed"
            matched_cnt = sum(1 for r in matched_records if r.matching_status.value == "matched")
            log_activity(
                "success",
                f"ocr:{req.ocr_model.value}",
                f"Completed {len(matched_records)} record(s) ({matched_cnt} matched)",
                job_id=job.job_id,
                details=f"pages={total_pages}",
            )
        except Exception as exc:
            job.status = "failed"
            job.error = str(exc)
            job.message = f"Processing failed: {exc}"
            log_activity("error", f"ocr:{req.ocr_model.value}", f"Processing failed: {exc}", job_id=job.job_id)


@router.get("/logs")
def list_recent_activity_logs(hours: float = 8.0, level: str = "", limit: int = 300):
    """Return activity logs from the last 7-8 hours (default 8h)."""
    logs = get_recent_logs(hours=hours, level=level, limit=limit)
    return {"hours": hours, "count": len(logs), "logs": logs}


@router.get("/ocr-models")
def list_ocr_models():
    """Return available OCR engines and whether their API credentials are configured."""
    en_active = is_english_rec_model_active()
    return {
        "models": [
            {
                "id": OcrModel.PADDLE.value,
                "label": "PaddleOCR (English ONNX)" if en_active else "PaddleOCR (Local ONNX v4)",
                "provider": "Local",
                "configured": True,
                "description": (
                    "Local CPU English-only ONNX OCR — faster & lightweight"
                    if en_active
                    else "Local CPU OCR — zero external data transfer"
                ),
            },
            {
                "id": OcrModel.VERYFI.value,
                "label": "Veryfi OCR",
                "provider": "Cloud API",
                "configured": is_veryfi_enabled(),
                "description": "Full-page Veryfi OCR API (requires VERYFI_* keys)",
            },
            {
                "id": OcrModel.GEMINI.value,
                "label": "Gemini OCR",
                "provider": "Cloud API",
                "configured": is_gemini_ocr_enabled(),
                "description": "Full-page Gemini Vision OCR (requires GEMINI_API_KEY)",
            },
        ]
    }


@router.post("/process", response_model=ProcessingStatusResponse)
def start_processing(req: ProcessRequest):
    if req.batch_id not in store.batches:
        raise HTTPException(status_code=404, detail="Uploaded PDF batch not found.")
    if req.excel_id not in store.excels:
        raise HTTPException(status_code=404, detail="Uploaded Master Excel not found.")
    if req.ocr_model == OcrModel.VERYFI and not is_veryfi_enabled():
        raise HTTPException(
            status_code=400,
            detail="Veryfi OCR is not configured. Set VERYFI_CLIENT_ID, VERYFI_CLIENT_SECRET, VERYFI_USERNAME, and VERYFI_API_KEY.",
        )
    if req.ocr_model == OcrModel.GEMINI and not is_gemini_ocr_enabled():
        raise HTTPException(
            status_code=400,
            detail="Gemini OCR is not configured. Set GEMINI_API_KEY.",
        )

    job_id = f"job_{uuid.uuid4().hex[:10]}"
    job = JobState(job_id=job_id, batch_id=req.batch_id, excel_id=req.excel_id)
    with store.lock:
        store.jobs[job_id] = job

    t = threading.Thread(target=_run_processing_job, args=(job, req), daemon=True)
    t.start()
    log_activity("info", f"ocr:{req.ocr_model.value}", "Started attendance scan job", job_id=job_id)
    return job.to_status_response()


@router.get("/process/status/{job_id}", response_model=ProcessingStatusResponse)
def get_processing_status(job_id: str):
    job = store.jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Processing job not found.")
    return job.to_status_response()


@router.get("/process/stream/{job_id}")
def stream_processing_status(job_id: str):
    """Stream job progress over SSE so the browser does not need to poll repeatedly."""
    if job_id not in store.jobs:
        raise HTTPException(status_code=404, detail="Processing job not found.")

    def _event_stream():
        last_signature = None
        last_heartbeat = time.monotonic()
        while True:
            job = store.jobs.get(job_id)
            if not job:
                yield 'event: error\ndata: {"detail":"Processing job not found."}\n\n'
                break
            snap = job.to_status_response()
            sig = (snap.status, snap.stage_index, snap.progress_percent, snap.message, snap.current_page, len(snap.recent_records))
            now = time.monotonic()
            if sig != last_signature:
                last_signature = sig
                last_heartbeat = now
                yield f"data: {snap.model_dump_json()}\n\n"
            elif now - last_heartbeat >= 5.0:
                last_heartbeat = now
                yield ": keepalive\n\n"

            if snap.status in ("completed", "failed"):
                break
            time.sleep(0.35)

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


class JsonRecordInput(BaseModel):
    serial_number: int = 1
    source_file: str = "client-json"
    page_number: int = 1
    row_index: int = 1
    employee_name: str
    contact_number: str = ""
    aadhaar_number: str = ""
    center_name: str = ""
    state: str = ""
    city: str = ""
    attendance_date: str = ""
    in_time: str = ""
    out_time: str = ""
    role: str = ""
    signature_present: bool = False
    signature_ink_ratio: float = 0.0
    ocr_confidence: float = 0.9
    in_time_confidence: float = 0.9
    out_time_confidence: float = 0.9
    role_confidence: float = 0.9
    confidence_level: Optional[str] = None
    notes: List[str] = Field(default_factory=list)
    row_bbox: Optional[List[float]] = None


class MatchJsonRequest(BaseModel):
    excel_id: str
    batch_id: str = "client_json"
    target_date_column: Optional[str] = None
    attendance_mark_value: str = "P"
    overwrite_existing: bool = False
    extracted_headers: List[Dict[str, Any]] = Field(default_factory=list)
    records: List[JsonRecordInput] = Field(default_factory=list)


@router.post("/match-json", response_model=ProcessingStatusResponse)
def match_pre_scanned_json(req: MatchJsonRequest):
    """Single-shot endpoint: accept pre-scanned JSON records and match against Master Excel immediately."""
    excel_entry = store.excels.get(req.excel_id)
    if not excel_entry:
        raise HTTPException(status_code=404, detail="Uploaded Master Excel not found.")

    excel_data = excel_entry.get("data") or read_master_excel(
        excel_entry["path"],
        custom_mapping=excel_entry.get("custom_mapping"),
    )
    excel_entry["data"] = excel_data

    job_id = f"job_{uuid.uuid4().hex[:10]}"
    job = JobState(job_id=job_id, batch_id=req.batch_id, excel_id=req.excel_id)
    job.status = "processing"
    job.attendance_mark_value = req.attendance_mark_value
    job.overwrite_existing = req.overwrite_existing

    built_records: List[AttendanceRecord] = []
    for idx, item in enumerate(req.records, start=1):
        rec_id = f"rec_{uuid.uuid4().hex[:10]}"
        conf = float(item.ocr_confidence or 0.9)
        if item.confidence_level in ("high", "medium", "low"):
            conf_level = ConfidenceLevel(item.confidence_level)
        else:
            conf_level = (
                ConfidenceLevel.HIGH
                if conf >= 0.86
                else (ConfidenceLevel.MEDIUM if conf >= 0.72 else ConfidenceLevel.LOW)
            )
        built_records.append(
            AttendanceRecord(
                record_id=rec_id,
                serial_number=item.serial_number or idx,
                source_file=item.source_file,
                page_number=item.page_number,
                row_index=item.row_index or idx,
                employee_name=item.employee_name.strip(),
                contact_number=normalize_digits(item.contact_number),
                contact_masked=mask_contact(item.contact_number),
                aadhaar_number=normalize_digits(item.aadhaar_number),
                aadhaar_masked=mask_aadhaar(item.aadhaar_number),
                center_name=item.center_name,
                state=item.state,
                city=item.city,
                attendance_date=item.attendance_date,
                in_time=item.in_time,
                out_time=item.out_time,
                role=item.role,
                signature_present=item.signature_present,
                signature_ink_ratio=item.signature_ink_ratio,
                ocr_confidence=conf,
                in_time_confidence=item.in_time_confidence,
                out_time_confidence=item.out_time_confidence,
                role_confidence=item.role_confidence,
                confidence_level=conf_level,
                notes=list(item.notes),
                row_bbox=item.row_bbox,
            )
        )

    matched_records = match_records_against_excel(
        built_records,
        excel_data,
        target_date_column=req.target_date_column,
    )

    with store.lock:
        job.extracted_headers = req.extracted_headers
        job.records = matched_records
        job.selected_date_column = req.target_date_column or (
            matched_records[0].target_date_column if matched_records else None
        )
        for r in matched_records:
            store.record_to_job[r.record_id] = job.job_id
        _update_job(
            job,
            11,
            "Ready for verification",
            100,
            f"Matched {len(matched_records)} local-OCR attendance records.",
        )
        job.status = "completed"
        store.jobs[job_id] = job

    matched_cnt = sum(1 for r in matched_records if r.matching_status.value == "matched")
    log_activity(
        "success",
        "local-agent",
        f"Matched {len(matched_records)} local-OCR record(s) ({matched_cnt} matched)",
        job_id=job_id,
    )
    return job.to_status_response()
