import json
import secrets
import shutil
import time
import uuid
from pathlib import Path
from typing import List, Optional
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.services.doc_scan_service import (
    apply_document_enhancements,
    decode_image_bytes,
    detect_document_corners,
    encode_jpeg,
    images_to_pdf_bytes,
    perspective_warp,
)
from app.services.job_store import TEMP_DIR

router = APIRouter(prefix="/api/scan", tags=["document-scanner"])

SCAN_STORAGE = TEMP_DIR / "doc_scans"
SCAN_STORAGE.mkdir(parents=True, exist_ok=True)
SESSION_TTL_SECONDS = 7200  # 2 hours


def _cleanup_expired_scan_sessions():
    now = time.time()
    for p in SCAN_STORAGE.iterdir():
        try:
            if p.is_dir() and now - p.stat().st_mtime > SESSION_TTL_SECONDS:
                shutil.rmtree(p, ignore_errors=True)
        except OSError:
            pass


def _get_session_dir(session_id: str) -> Path:
    if not session_id or any(c in session_id for c in ("/", "\\", "..")):
        raise HTTPException(status_code=400, detail="Invalid scan session token.")
    sdir = SCAN_STORAGE / session_id
    if not sdir.exists():
        sdir.mkdir(parents=True, exist_ok=True)
    return sdir


class ProcessPageRequest(BaseModel):
    session_id: str
    raw_id: str
    corners: List[List[float]]
    filter_mode: str = "magic"  # magic | bw | grayscale | original
    brightness: int = 0
    contrast: float = 1.0
    rotate_deg: int = 0
    sharpen: bool = True


class GeneratePdfRequest(BaseModel):
    session_id: str
    page_ids: List[str]
    filename: Optional[str] = "Scanned_Document.pdf"


@router.post("/session")
def create_scan_session():
    _cleanup_expired_scan_sessions()
    token = secrets.token_urlsafe(16)
    sdir = SCAN_STORAGE / token
    sdir.mkdir(parents=True, exist_ok=True)
    return {"session_id": token, "expires_in_seconds": SESSION_TTL_SECONDS}


@router.post("/detect-corners")
async def detect_corners_endpoint(
    file: UploadFile = File(...),
    session_id: Optional[str] = Form(None),
):
    _cleanup_expired_scan_sessions()
    sid = session_id or secrets.token_urlsafe(16)
    sdir = _get_session_dir(sid)

    raw_bytes = await file.read()
    try:
        img = decode_image_bytes(raw_bytes)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid image: {exc}")

    raw_id = f"raw_{uuid.uuid4().hex[:10]}"
    raw_path = sdir / f"{raw_id}.jpg"
    raw_path.write_bytes(encode_jpeg(img, quality=92))

    corners, confident = detect_document_corners(img)
    h, w = img.shape[:2]
    return {
        "session_id": sid,
        "raw_id": raw_id,
        "raw_url": f"/api/scan/image/{sid}/{raw_id}",
        "width": w,
        "height": h,
        "corners": corners,
        "confident": confident,
    }


@router.post("/process-page")
def process_page_endpoint(req: ProcessPageRequest):
    sdir = _get_session_dir(req.session_id)
    if any(c in req.raw_id for c in ("/", "\\", "..")):
        raise HTTPException(status_code=400, detail="Invalid image ID.")
    raw_path = sdir / f"{req.raw_id}.jpg"
    if not raw_path.exists():
        raise HTTPException(status_code=404, detail="Original captured image expired or not found.")

    img = decode_image_bytes(raw_path.read_bytes())
    warped = perspective_warp(img, req.corners)
    enhanced = apply_document_enhancements(
        warped,
        filter_mode=req.filter_mode,
        brightness=req.brightness,
        contrast=req.contrast,
        rotate_deg=req.rotate_deg,
        sharpen=req.sharpen,
    )

    page_id = f"pg_{uuid.uuid4().hex[:10]}"
    out_path = sdir / f"{page_id}.jpg"
    out_path.write_bytes(encode_jpeg(enhanced, quality=90))
    h, w = enhanced.shape[:2]

    return {
        "session_id": req.session_id,
        "page_id": page_id,
        "processed_url": f"/api/scan/image/{req.session_id}/{page_id}",
        "width": w,
        "height": h,
    }


@router.get("/image/{session_id}/{image_id}")
def get_scan_image(session_id: str, image_id: str):
    if any(c in image_id for c in ("/", "\\", "..")):
        raise HTTPException(status_code=400, detail="Invalid image ID.")
    img_path = _get_session_dir(session_id) / f"{image_id}.jpg"
    if not img_path.exists():
        raise HTTPException(status_code=404, detail="Image not found.")
    return FileResponse(img_path, media_type="image/jpeg")


@router.post("/generate-pdf")
def generate_scanned_pdf(req: GeneratePdfRequest):
    if not req.page_ids:
        raise HTTPException(status_code=400, detail="No scanned pages provided.")
    sdir = _get_session_dir(req.session_id)

    jpeg_pages: List[bytes] = []
    for pid in req.page_ids:
        if any(c in pid for c in ("/", "\\", "..")):
            raise HTTPException(status_code=400, detail="Invalid page ID.")
        p_path = sdir / f"{pid}.jpg"
        if not p_path.exists():
            raise HTTPException(status_code=404, detail=f"Scanned page '{pid}' not found.")
        jpeg_pages.append(p_path.read_bytes())

    pdf_bytes = images_to_pdf_bytes(jpeg_pages)
    pdf_id = f"doc_{uuid.uuid4().hex[:10]}"
    safe_name = Path(req.filename or "Scanned_Document.pdf").name
    if not safe_name.lower().endswith(".pdf"):
        safe_name += ".pdf"

    pdf_path = sdir / f"{pdf_id}.pdf"
    pdf_path.write_bytes(pdf_bytes)
    meta_path = sdir / f"{pdf_id}.json"
    meta_path.write_text(json.dumps({"filename": safe_name, "page_count": len(jpeg_pages)}))

    return {
        "session_id": req.session_id,
        "pdf_id": pdf_id,
        "filename": safe_name,
        "page_count": len(jpeg_pages),
        "size_bytes": len(pdf_bytes),
        "download_url": f"/api/scan/download-pdf/{req.session_id}/{pdf_id}",
    }


@router.get("/download-pdf/{session_id}/{pdf_id}")
def download_scanned_pdf(session_id: str, pdf_id: str):
    if any(c in pdf_id for c in ("/", "\\", "..")):
        raise HTTPException(status_code=400, detail="Invalid PDF ID.")
    sdir = _get_session_dir(session_id)
    pdf_path = sdir / f"{pdf_id}.pdf"
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="Generated PDF not found.")

    filename = "Scanned_Document.pdf"
    meta_path = sdir / f"{pdf_id}.json"
    if meta_path.exists():
        try:
            filename = json.loads(meta_path.read_text()).get("filename", filename)
        except Exception:
            pass

    return FileResponse(pdf_path, filename=filename, media_type="application/pdf")
