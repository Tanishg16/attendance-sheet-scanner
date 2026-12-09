import shutil
import uuid
from pathlib import Path
from typing import List
from fastapi import APIRouter, File, HTTPException, UploadFile

from app.schemas.models import ExcelUploadResponse, PdfFileInfo, PdfUploadResponse
from app.services.excel_reader import read_master_excel
from app.services.job_store import TEMP_DIR, store
from app.services.pdf_service import get_pdf_page_count
from app.utils.security import mask_aadhaar, mask_contact

router = APIRouter(prefix="/api", tags=["upload"])


@router.post("/attendance/upload", response_model=PdfUploadResponse)
async def upload_attendance_pdfs(files: List[UploadFile] = File(...)):
    if not files:
        raise HTTPException(status_code=400, detail="No PDF files uploaded.")

    store.run_retention_cleanup()
    batch_id = f"batch_{uuid.uuid4().hex[:10]}"
    batch_dir = TEMP_DIR / batch_id
    batch_dir.mkdir(parents=True, exist_ok=True)

    uploaded_infos: List[PdfFileInfo] = []
    batch_meta = []

    for f in files:
        filename = Path(f.filename or "attendance.pdf").name
        if not filename.lower().endswith(".pdf"):
            shutil.rmtree(batch_dir, ignore_errors=True)
            raise HTTPException(status_code=400, detail=f"Invalid file type '{filename}'. Only PDF files are allowed.")

        file_id = f"pdf_{uuid.uuid4().hex[:8]}"
        dest = batch_dir / f"{file_id}_{filename}"
        with open(dest, "wb") as out:
            shutil.copyfileobj(f.file, out)

        size_bytes = dest.stat().st_size
        try:
            page_count = get_pdf_page_count(dest)
        except Exception as exc:
            shutil.rmtree(batch_dir, ignore_errors=True)
            raise HTTPException(status_code=400, detail=f"Could not read PDF '{filename}': {exc}")

        uploaded_infos.append(
            PdfFileInfo(file_id=file_id, filename=filename, page_count=page_count, size_bytes=size_bytes)
        )
        batch_meta.append({"file_id": file_id, "filename": filename, "path": dest, "page_count": page_count})

    with store.lock:
        store.batches[batch_id] = batch_meta

    return PdfUploadResponse(batch_id=batch_id, files=uploaded_infos)


@router.post("/master-excel/upload", response_model=ExcelUploadResponse)
async def upload_master_excel(file: UploadFile = File(...)):
    filename = Path(file.filename or "master.xlsx").name
    if not (filename.lower().endswith(".xlsx") or filename.lower().endswith(".xlsm")):
        raise HTTPException(status_code=400, detail="Invalid file type. Only .xlsx and .xlsm files are allowed.")

    excel_id = f"xls_{uuid.uuid4().hex[:10]}"
    excel_dir = TEMP_DIR / excel_id
    excel_dir.mkdir(parents=True, exist_ok=True)
    dest = excel_dir / filename

    with open(dest, "wb") as out:
        shutil.copyfileobj(file.file, out)

    try:
        excel_data = read_master_excel(dest)
    except Exception as exc:
        shutil.rmtree(excel_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=f"Failed to read Excel workbook: {exc}")

    with store.lock:
        store.excels[excel_id] = {
            "excel_id": excel_id,
            "filename": filename,
            "path": dest,
            "data": excel_data,
        }

    preview_rows = [
        {
            "row_number": emp["row_number"],
            "cells": emp.get("raw_cells", []),
        }
        for emp in excel_data.employees
    ]

    return ExcelUploadResponse(
        excel_id=excel_id,
        filename=filename,
        sheet_names=excel_data.sheet_names,
        primary_sheet=excel_data.primary_sheet,
        summary_sheet=excel_data.summary_sheet,
        date_columns=[dc["header"] for dc in excel_data.date_columns],
        employee_count=len(excel_data.employees),
        centers=excel_data.centers,
        column_mapping=excel_data.column_mapping,
        preview_headers=excel_data.raw_headers,
        preview_rows=preview_rows,
    )
