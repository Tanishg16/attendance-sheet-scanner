@echo off
title AI Attendance Automation (Production)
echo Building Frontend...
cd /d F:\attendance_sheet_scanner\frontend
call npm run build
if errorlevel 1 (
    echo Frontend build failed!
    pause
    exit /b 1
)

echo Starting Production Server on http://127.0.0.1:8000 ...
cd /d F:\attendance_sheet_scanner\backend
start http://127.0.0.1:8000
F:\attendance_sheet_scanner\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000
