"""Lightweight Local OCR Agent for Hybrid Mode (8 GB RAM friendly).

Runs only PDF -> RapidOCR -> JSON extraction locally on http://127.0.0.1:8765
so heavy OCR executes on each user's PC while Master Excel matching stays centralized.
"""

import gc
import os
import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any, Dict, List

import uvicorn
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from app.services.image_service import deskew_image
from app.services.paddle_ocr_service import get_ocr_engine, is_english_rec_model_active
from app.services.pdf_service import iter_pdf_pages_as_images
from app.services.template_service import extract_rows_from_page

AGENT_HOST = os.getenv("LOCAL_AGENT_HOST", "127.0.0.1")
AGENT_PORT = int(os.getenv("LOCAL_AGENT_PORT", "8765"))

app = FastAPI(title="Eduquity Local OCR Agent", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def _warm_ocr():
    get_ocr_engine()


@app.get("/health")
def health():
    return {
        "status": "ok",
        "agent": "eduquity-local-ocr",
        "model": "en_PP-OCRv3" if is_english_rec_model_active() else "ch_PP-OCRv4",
        "port": AGENT_PORT,
    }


@app.post("/scan")
async def scan_pdfs_locally(files: List[UploadFile] = File(...)):
    """Extract attendance records from uploaded PDF(s) locally and return clean JSON."""
    if not files:
        raise HTTPException(status_code=400, detail="No PDF files provided.")

    tmp_dir = Path(tempfile.mkdtemp(prefix="eduquity_local_"))
    crops_dir = tmp_dir / "crops"
    crops_dir.mkdir(parents=True, exist_ok=True)
    agent_job_id = f"local_{uuid.uuid4().hex[:8]}"

    all_records: List[Dict[str, Any]] = []
    headers_collected: List[Dict[str, Any]] = []
    serial = 1
    total_pages = 0

    try:
        for upload in files:
            fname = Path(upload.filename or "attendance.pdf").name
            pdf_path = tmp_dir / f"{uuid.uuid4().hex[:6]}_{fname}"
            with open(pdf_path, "wb") as out:
                shutil.copyfileobj(upload.file, out)

            last_valid_date = ""
            for page_num, img in iter_pdf_pages_as_images(pdf_path, dpi=250):
                total_pages += 1
                img, _ = deskew_image(img)
                hdr, recs = extract_rows_from_page(
                    img, page_num, fname, serial, crops_dir, agent_job_id
                )

                if hdr.get("attendance_date"):
                    last_valid_date = hdr["attendance_date"]
                elif last_valid_date:
                    hdr["attendance_date"] = last_valid_date
                    for r in recs:
                        if not r.attendance_date or len(r.attendance_date) < 8:
                            r.attendance_date = last_valid_date

                headers_collected.append({"file": fname, "page": page_num, **hdr})
                for r in recs:
                    all_records.append(
                        {
                            "serial_number": r.serial_number,
                            "source_file": r.source_file,
                            "page_number": r.page_number,
                            "row_index": r.row_index,
                            "employee_name": r.employee_name,
                            "contact_number": r.contact_number,
                            "aadhaar_number": r.aadhaar_number,
                            "center_name": r.center_name,
                            "state": r.state,
                            "city": r.city,
                            "attendance_date": r.attendance_date,
                            "in_time": r.in_time,
                            "out_time": r.out_time,
                            "role": r.role,
                            "signature_present": r.signature_present,
                            "signature_ink_ratio": r.signature_ink_ratio,
                            "ocr_confidence": r.ocr_confidence,
                            "in_time_confidence": r.in_time_confidence,
                            "out_time_confidence": r.out_time_confidence,
                            "role_confidence": r.role_confidence,
                            "confidence_level": r.confidence_level.value,
                            "notes": r.notes,
                            "row_bbox": r.row_bbox,
                        }
                    )
                serial += len(recs)
                del img
                gc.collect()
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        gc.collect()

    return {
        "total_pages": total_pages,
        "extracted_headers": headers_collected,
        "records": all_records,
    }


if __name__ == "__main__":
    uvicorn.run(app, host=AGENT_HOST, port=AGENT_PORT, log_level="warning")
