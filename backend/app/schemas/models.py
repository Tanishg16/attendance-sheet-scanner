from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class ConfidenceLevel(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class MatchingStatus(str, Enum):
    MATCHED = "matched"
    AMBIGUOUS = "ambiguous"
    UNMATCHED = "unmatched"
    DUPLICATE_PDF = "duplicate_pdf"
    DUPLICATE_EXCEL = "duplicate_excel"
    CENTER_MISMATCH = "center_mismatch"


class VerificationStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    NEEDS_REVIEW = "needs_review"
    REJECTED = "rejected"


class PdfFileInfo(BaseModel):
    file_id: str
    filename: str
    page_count: int
    size_bytes: int


class PdfUploadResponse(BaseModel):
    batch_id: str
    files: List[PdfFileInfo]


class ExcelUploadResponse(BaseModel):
    excel_id: str
    filename: str
    sheet_names: List[str]
    primary_sheet: str
    summary_sheet: Optional[str] = None
    date_columns: List[str]
    employee_count: int
    centers: List[str]
    column_mapping: Dict[str, Any]
    preview_headers: List[str] = Field(default_factory=list)
    preview_rows: List[Dict[str, Any]] = Field(default_factory=list)


class OcrModel(str, Enum):
    PADDLE = "paddle"
    VERYFI = "veryfi"
    GEMINI = "gemini"


class ProcessRequest(BaseModel):
    batch_id: str
    excel_id: str
    target_date_column: Optional[str] = None
    attendance_mark_value: str = "P"
    overwrite_existing: bool = False
    ocr_model: OcrModel = OcrModel.PADDLE


class ProcessingStatusResponse(BaseModel):
    job_id: str
    status: str  # queued, processing, completed, failed
    stage: str
    stage_index: int
    total_stages: int
    progress_percent: int
    message: str
    error: Optional[str] = None
    current_page: int = 1
    total_pages: int = 1
    recent_records: List[Dict[str, Any]] = Field(default_factory=list)


class MatchCandidate(BaseModel):
    row_number: int
    employee_name: str
    contact_masked: str
    aadhaar_masked: str
    contact_number: str = ""
    aadhaar_number: str = ""
    center_name: str
    score: float
    match_reason: str


class AttendanceRecord(BaseModel):
    record_id: str
    serial_number: int
    source_file: str
    page_number: int
    row_index: int
    employee_name: str
    contact_number: str = ""
    contact_masked: str = ""
    aadhaar_number: str = ""
    aadhaar_masked: str = ""
    center_name: str = ""
    state: str = ""
    city: str = ""
    attendance_date: str = ""
    in_time: str = ""
    out_time: str = ""
    role: str = ""
    signature_present: bool = False
    signature_ink_ratio: float = 0.0
    ocr_confidence: float = 0.0
    in_time_confidence: float = 0.0
    out_time_confidence: float = 0.0
    role_confidence: float = 0.0
    confidence_level: ConfidenceLevel = ConfidenceLevel.LOW
    matching_status: MatchingStatus = MatchingStatus.UNMATCHED
    matched_excel_row: Optional[int] = None
    matched_employee_name: Optional[str] = None
    matched_center: Optional[str] = None
    match_method: Optional[str] = None
    match_candidates: List[MatchCandidate] = Field(default_factory=list)
    verification_status: VerificationStatus = VerificationStatus.NEEDS_REVIEW
    target_date_column: Optional[str] = None
    existing_excel_value: Optional[str] = None
    notes: List[str] = Field(default_factory=list)
    row_crop_url: Optional[str] = None
    row_bbox: Optional[List[float]] = None  # [x1, y1, x2, y2] normalized 0..1


class JobResultsResponse(BaseModel):
    job_id: str
    status: str
    extracted_headers: List[Dict[str, Any]]
    excel_date_columns: List[str]
    selected_date_column: Optional[str] = None
    date_match_warning: Optional[str] = None
    records: List[AttendanceRecord]
    summary: Dict[str, int]
    excel_ready: bool = False
    download_url: Optional[str] = None


class RecordUpdateRequest(BaseModel):
    in_time: Optional[str] = None
    out_time: Optional[str] = None
    role: Optional[str] = None
    employee_name: Optional[str] = None
    center_name: Optional[str] = None
    attendance_date: Optional[str] = None
    matched_excel_row: Optional[int] = None
    target_date_column: Optional[str] = None
    verification_status: Optional[VerificationStatus] = None
    signature_present: Optional[bool] = None


class ApproveRecordsRequest(BaseModel):
    record_ids: Optional[List[str]] = None  # None means approve all eligible


class GenerateExcelRequest(BaseModel):
    target_date_column: Optional[str] = None
    attendance_mark_value: str = "P"
    overwrite_existing: bool = False
    add_unmatched_records: bool = False
