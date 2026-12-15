"""Standalone desktop sidecar entrypoint for Tauri (Windows / macOS / Linux).

Runs the FastAPI backend locally on 127.0.0.1 with writable user data storage,
background RapidOCR warmup, and safe headless logging for --noconsole builds.
"""

import argparse
import logging
import multiprocessing
import os
import sys
import threading
import traceback
import warnings
from pathlib import Path


def _configure_frozen_stdio() -> None:
    """Redirect stdout/stderr to a user-writable log file when running windowless."""
    data_dir = os.getenv("ATTENDANCE_DATA_DIR", "").strip()
    if sys.stdout is not None and sys.stderr is not None:
        return

    log_dir = Path(data_dir) / "logs" if data_dir else Path.cwd() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = open(log_dir / "backend.log", "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = log_file
    if sys.stderr is None:
        sys.stderr = log_file


def main() -> None:
    multiprocessing.freeze_support()
    _configure_frozen_stdio()
    warnings.filterwarnings("ignore", message=".*fitz.*", category=FutureWarning)

    parser = argparse.ArgumentParser(description="Eduquity Attendance Desktop Backend")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=18765)
    args = parser.parse_args()

    print("sidecar: importing FastAPI app...", flush=True)
    # Load app only after stdio + ATTENDANCE_DATA_DIR env are ready
    import uvicorn
    from app.main import app
    from app.services.paddle_ocr_service import get_ocr_engine

    def _warm_ocr_background() -> None:
        try:
            get_ocr_engine()
            print("sidecar: RapidOCR warmup complete", flush=True)
        except Exception as exc:  # pragma: no cover - logged for diagnostics
            logging.getLogger("desktop_sidecar").warning("OCR warmup failed: %s", exc)

    # Start OCR warmup slightly after uvicorn binds so /api/health replies immediately
    timer = threading.Timer(0.5, _warm_ocr_background)
    timer.daemon = True
    timer.start()

    print(f"sidecar: starting uvicorn on {args.host}:{args.port}", flush=True)
    try:
        # Use plain logging config so --noconsole Windows binaries never touch isatty()
        uvicorn.run(
            app,
            host=args.host,
            port=args.port,
            log_level="warning",
            log_config=None,
        )
    except Exception:
        traceback.print_exc()
        raise


if __name__ == "__main__":
    main()
