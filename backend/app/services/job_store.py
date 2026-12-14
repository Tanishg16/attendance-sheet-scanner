import os
from pathlib import Path
from threading import Lock
from typing import Any, Dict, List, Optional

from app.schemas.models import AttendanceRecord, ProcessingStatusResponse
from app.services.excel_reader import ExcelWorkbookData
from app.utils.security import cleanup_old_files

BASE_DIR = Path(__file__).resolve().parents[2]
_DATA_DIR_ENV = os.getenv("ATTENDANCE_DATA_DIR", "").strip()
STORAGE_DIR = (Path(_DATA_DIR_ENV) / "storage") if _DATA_DIR_ENV else (BASE_DIR / "storage")
TEMP_DIR = STORAGE_DIR / "temporary"
PROCESSED_DIR = STORAGE_DIR / "processed"
EXPORTS_DIR = STORAGE_DIR / "exports"
BACKUPS_DIR = STORAGE_DIR / "backups"

for d in (TEMP_DIR, PROCESSED_DIR, EXPORTS_DIR, BACKUPS_DIR):
    d.mkdir(parents=True, exist_ok=True)


class JobState:
    def __init__(self, job_id: str, batch_id: str, excel_id: str):
        self.job_id = job_id
        self.batch_id = batch_id
        self.excel_id = excel_id
        self.status = "queued"
        self.stage = "Validating files"
        self.stage_index = 1
        self.total_stages = 11
        self.progress_percent = 0
        self.message = "Queued for processing"
        self.error: Optional[str] = None
        self.extracted_headers: List[Dict[str, Any]] = []
        self.records: List[AttendanceRecord] = []
        self.selected_date_column: Optional[str] = None
        self.date_match_warning: Optional[str] = None
        self.export_path: Optional[Path] = None
        self.current_page: int = 1
        self.total_pages: int = 1
        self.recent_records: List[Dict[str, Any]] = []

    def to_status_response(self) -> ProcessingStatusResponse:
        return ProcessingStatusResponse(
            job_id=self.job_id,
            status=self.status,
            stage=self.stage,
            stage_index=self.stage_index,
            total_stages=self.total_stages,
            progress_percent=self.progress_percent,
            message=self.message,
            error=self.error,
            current_page=self.current_page,
            total_pages=self.total_pages,
            recent_records=list(self.recent_records),
        )


class AppStore:
    def __init__(self):
        self.lock = Lock()
        self.batches: Dict[str, List[Dict[str, Any]]] = {}
        self.excels: Dict[str, Dict[str, Any]] = {}
        self.jobs: Dict[str, JobState] = {}
        self.record_to_job: Dict[str, str] = {}

    def run_retention_cleanup(self):
        cleanup_old_files(TEMP_DIR, 86400)
        cleanup_old_files(EXPORTS_DIR, 86400)
        cleanup_old_files(BACKUPS_DIR, 86400 * 3)


store = AppStore()
