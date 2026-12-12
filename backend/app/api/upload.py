import shutil
import uuid
from pathlib import Path
from typing import Dict, List, Optional
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
import openpyxl

from app.schemas.models import ExcelUploadResponse, PdfFileInfo, PdfUploadResponse
from app.services.db_service import (
    WORKBOOKS_DIR,
    delete_workbook_from_db,
    get_workbook_meta_from_db,
    list_workbooks_from_db,
    log_activity,
    save_workbook_to_db,
)
from app.services.excel_reader import ExcelWorkbookData, read_master_excel
from app.services.excel_reader import ExcelWorkbookData, read_master_excel, read_workbook_view
from app.services.excel_writer import restore_formula_cached_values, snapshot_formula_cached_values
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

    log_activity("info", "upload", f"Uploaded {len(uploaded_infos)} PDF(s)", details=f"batch={batch_id}")
    return PdfUploadResponse(batch_id=batch_id, files=uploaded_infos)


def _build_excel_response(excel_id: str, filename: str, excel_data: ExcelWorkbookData) -> ExcelUploadResponse:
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


@router.post("/master-excel/upload", response_model=ExcelUploadResponse)
async def upload_master_excel(file: UploadFile = File(...)):
    filename = Path(file.filename or "master.xlsx").name
    if not (filename.lower().endswith(".xlsx") or filename.lower().endswith(".xlsm")):
        raise HTTPException(status_code=400, detail="Invalid file type. Only .xlsx and .xlsm files are allowed.")

    excel_id = f"xls_{uuid.uuid4().hex[:10]}"
    excel_dir = WORKBOOKS_DIR / excel_id
    excel_dir.mkdir(parents=True, exist_ok=True)
    dest = excel_dir / filename

    with open(dest, "wb") as out:
        shutil.copyfileobj(file.file, out)

    try:
        excel_data = read_master_excel(dest)
    except Exception as exc:
        shutil.rmtree(excel_dir, ignore_errors=True)
        raise HTTPException(status_code=400, detail=f"Failed to read Excel workbook: {exc}")

    save_workbook_to_db(excel_id, filename, dest, excel_data)
    log_activity(
        "info",
        "excel",
        f"Uploaded Excel '{filename}' ({len(excel_data.employees)} staff, {len(excel_data.date_columns)} dates)",
        details=f"excel_id={excel_id}",
    )

    with store.lock:
        store.excels[excel_id] = {
            "excel_id": excel_id,
            "filename": filename,
            "path": dest,
            "data": excel_data,
        }

    return _build_excel_response(excel_id, filename, excel_data)


@router.get("/master-excel/list")
def list_saved_master_excels():
    return {"workbooks": list_workbooks_from_db()}


@router.get("/master-excel/{excel_id}", response_model=ExcelUploadResponse)
def select_saved_master_excel(excel_id: str):
    meta = get_workbook_meta_from_db(excel_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Saved Master Excel not found in database.")
    path = Path(meta["stored_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Stored Excel file missing on disk.")

    excel_data = read_master_excel(path)
    with store.lock:
        store.excels[excel_id] = {
            "excel_id": excel_id,
            "filename": meta["filename"],
            "path": path,
            "data": excel_data,
        }

    return _build_excel_response(excel_id, meta["filename"], excel_data)


class ColumnMappingRequest(BaseModel):
    column_mapping: Dict[str, Optional[int]]


@router.patch("/master-excel/{excel_id}/column-mapping", response_model=ExcelUploadResponse)
def update_master_excel_column_mapping(excel_id: str, req: ColumnMappingRequest):
    """Apply user-declared column indices (1-based) for name, contact, aadhaar, center, state, city."""
    meta = get_workbook_meta_from_db(excel_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Master Excel not found.")
    path = Path(meta["stored_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Excel file missing on disk.")

    allowed_keys = {"employee_name", "contact_number", "aadhaar_number", "center_name", "state", "city"}
    clean_mapping = {
        k: int(v) for k, v in req.column_mapping.items()
        if k in allowed_keys and v is not None and int(v) >= 1
    }
    excel_data = read_master_excel(path, custom_mapping=clean_mapping)
    save_workbook_to_db(excel_id, meta["filename"], path, excel_data)
    log_activity(
        "info",
        "excel",
        f"Updated column mapping for '{meta['filename']}' ({len(excel_data.employees)} staff)",
        details=json.dumps(clean_mapping) if "json" in globals() else str(clean_mapping),
    )
    with store.lock:
        store.excels[excel_id] = {
            "excel_id": excel_id,
            "filename": meta["filename"],
            "path": path,
            "data": excel_data,
            "custom_mapping": clean_mapping,
        }
    return _build_excel_response(excel_id, meta["filename"], excel_data)


@router.delete("/master-excel/{excel_id}")
def delete_saved_master_excel(excel_id: str):
    with store.lock:
        store.excels.pop(excel_id, None)
    deleted = delete_workbook_from_db(excel_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Saved Master Excel not found.")
    return {"status": "deleted", "excel_id": excel_id}


class CellUpdateRequest(BaseModel):
    row_number: int
    col_index: int  # 0-based index in preview_headers
    col_index: int  # 0-based index
    value: str
    sheet_name: Optional[str] = None


@router.get("/master-excel/{excel_id}/workbook-view")
def get_master_excel_workbook_view(excel_id: str):
    meta = get_workbook_meta_from_db(excel_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Master Excel not found.")
    path = Path(meta["stored_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Excel file missing on disk.")
    try:
        return read_workbook_view(path)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to render workbook view: {exc}")


@router.get("/master-excel/{excel_id}/download")
def download_master_excel(excel_id: str):
    meta = get_workbook_meta_from_db(excel_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Master Excel not found.")
    path = Path(meta["stored_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Excel file missing on disk.")
    return FileResponse(
        path=path,
        filename=meta["filename"],
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@router.patch("/master-excel/{excel_id}/cell", response_model=ExcelUploadResponse)
def update_master_excel_cell(excel_id: str, req: CellUpdateRequest):
    meta = get_workbook_meta_from_db(excel_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Master Excel not found.")
    path = Path(meta["stored_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Excel file missing on disk.")

    formula_cache = snapshot_formula_cached_values(path)
    wb = openpyxl.load_workbook(path)
    ws = wb[meta["primary_sheet"]]
    target_sheet = req.sheet_name if req.sheet_name and req.sheet_name in wb.sheetnames else meta["primary_sheet"]
    ws = wb[target_sheet]
    ws.cell(req.row_number, req.col_index + 1, value=req.value if req.value != "" else None)
    wb.save(path)
    wb.close()
    restore_formula_cached_values(path, formula_cache)

    excel_data = read_master_excel(path)
    save_workbook_to_db(excel_id, meta["filename"], path, excel_data)
    with store.lock:
        store.excels[excel_id] = {
            "excel_id": excel_id,
            "filename": meta["filename"],
            "path": path,
            "data": excel_data,
        }
    return _build_excel_response(excel_id, meta["filename"], excel_data)


class ColumnMappingRequest(BaseModel):
    column_mapping: Dict[str, Optional[int]]


@router.patch("/master-excel/{excel_id}/column-mapping", response_model=ExcelUploadResponse)
def update_master_excel_column_mapping(excel_id: str, req: ColumnMappingRequest):
    """Apply user-declared column indices (1-based) for name, contact, aadhaar, center, state, city."""
    meta = get_workbook_meta_from_db(excel_id)
    if not meta:
        raise HTTPException(status_code=404, detail="Master Excel not found.")
    path = Path(meta["stored_path"])
    if not path.exists():
        raise HTTPException(status_code=404, detail="Excel file missing on disk.")

    allowed_keys = {"employee_name", "contact_number", "aadhaar_number", "center_name", "state", "city"}
    clean_mapping = {
        k: int(v) for k, v in req.column_mapping.items()
        if k in allowed_keys and v is not None and int(v) >= 1
    }
    excel_data = read_master_excel(path, custom_mapping=clean_mapping)
    save_workbook_to_db(excel_id, meta["filename"], path, excel_data)
    log_activity(
        "info",
        "excel",
        f"Updated column mapping for '{meta['filename']}' ({len(excel_data.employees)} staff)",
        details=json.dumps(clean_mapping) if "json" in globals() else str(clean_mapping),
    )
    with store.lock:
        store.excels[excel_id] = {
            "excel_id": excel_id,
            "filename": meta["filename"],
            "path": path,
            "data": excel_data,
            "custom_mapping": clean_mapping,
        }
    return _build_excel_response(excel_id, meta["filename"], excel_data)


@router.delete("/master-excel/{excel_id}")
def delete_saved_master_excel(excel_id: str):
    with store.lock:
        store.excels.pop(excel_id, None)
    deleted = delete_workbook_from_db(excel_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Saved Master Excel not found.")
    return {"status": "deleted", "excel_id": excel_id}
