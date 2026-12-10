from pathlib import Path
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool

from app.services.gemini_ocr_service import (
    GeminiOcrConfigError,
    is_gemini_ocr_enabled,
    run_gemini_ocr,
)

router = APIRouter(prefix="/api", tags=["Gemini OCR"])

MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB


@router.get("/gemini-ocr/health")
def gemini_ocr_health():
    """Check whether GEMINI_API_KEY is configured without calling the Gemini API."""
    return {
        "configured": is_gemini_ocr_enabled(),
    }


@router.post("/gemini-ocr")
async def gemini_ocr(
    file: UploadFile = File(...),
    prompt: Optional[str] = Form(default=None),
    model: Optional[str] = Form(default=None),
    max_pages: int = Form(default=10, ge=1, le=25),
):
    """
    Isolated Gemini OCR endpoint for images and PDFs.
    Does not alter the existing attendance upload/processing pipeline.
    """
    filename = Path(file.filename or "document.jpg").name
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds 20 MB limit.")

    try:
        return await run_in_threadpool(
            run_gemini_ocr,
            raw_bytes,
            filename,
            prompt,
            model,
            max_pages,
        )
    except GeminiOcrConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Gemini OCR request failed: {exc}") from exc
