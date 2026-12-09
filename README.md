# AI Attendance Automation (PDF to Master Excel)

A focused, local-first web application that extracts printed and handwritten attendance records from scanned **Eduquity Attendance Sheet** PDFs, matches them against an existing **Master Excel** workbook (`Employee + Center + Date`), provides a human-in-the-loop verification table, and exports an updated copy of the Master Excel workbook while preserving all sheets, formulas, and formatting.

## Architecture

- **Backend** (`backend/`): Python 3.11 + FastAPI + Uvicorn
  - **PDF & Image Processing**: `PyMuPDF` (`pymupdf`) + `OpenCV` (`opencv-python`) for page-by-page rendering, skew correction, and dynamic table grid detection.
  - **OCR & Handwriting**: `RapidOCR` (`rapidocr-onnxruntime`, ONNX-based PaddleOCR) for printed text and cropped handwritten cell recognition, with strict time/role normalization (never inventing missing digits) and OpenCV ink-presence detection for signatures.
  - **Excel Engine**: `OpenPyXL` for configurable header/date column detection, `Employee + Center + Date` matching (with ambiguity, duplicate, and center-mismatch detection), internal backups, and style/formula-preserving Excel export.
- **Frontend** (`frontend/`): React 18 + Vite + Tailwind CSS + Axios + PDF.js
  - **Screen 1 (`Upload.jsx`)**: Upload Attendance PDF(s) and Master Excel (`.xlsx`/`.xlsm`) with PDF preview.
  - **Screen 2 (`Processing.jsx`)**: Real-time 11-stage processing progress polling.
  - **Screen 3 (`Verification.jsx`)**: Review extracted records, edit In/Out times or roles inline, inspect Aadhaar-blurred source PDF row crops, resolve unmatched/ambiguous/duplicate records, approve eligible records, and download the updated Master Excel.

## Setup & Running Locally

### 1. Backend

```powershell
cd F:\attendance_sheet_scanner\backend
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 2. Frontend

```powershell
cd F:\attendance_sheet_scanner\frontend
npm install
npm run dev
```

Open `http://localhost:5173` in your browser. Vite proxies `/api/*` requests to `http://127.0.0.1:8000`.

## Notes & Observed Reference File Behavior

- **Local Privacy**: All OCR runs locally via ONNX Runtime; no data is sent to external APIs. Aadhaar and contact numbers are masked in the UI and blurred in row-crop previews.
- **Handwritten Times**: Cropped handwritten `IN TIME` and `OUT TIME` cells with missing/clipped digits or ambiguous strokes (e.g., `:12`, `30`, `6180`) are flagged as `low` or `medium` confidence for manual review rather than invented.
- **Date Column Mapping**: The reference PDF header contains `DATE: 27-11-2026`, whereas the reference Master Excel contains date columns from `28th Sep'26` to `28th Oct'26`. When an extracted PDF date is not found in the Master Excel, Screen 3 displays a warning and allows selecting an existing date column or entering a new date column header before export.
