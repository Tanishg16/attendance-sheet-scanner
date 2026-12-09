@echo off
title AI Attendance Automation
echo Clearing any old process on port 8000...
for /f "tokens=5" %%a in ('netstat -aon ^| findstr ":8000 " ^| findstr "LISTENING"') do taskkill /F /PID %%a >nul 2>&1

echo Starting Backend (FastAPI on http://127.0.0.1:8000)...
start "Attendance Backend" cmd /k "cd /d F:\attendance_sheet_scanner\backend && F:\attendance_sheet_scanner\backend\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"

echo Starting Frontend (Vite on http://localhost:5173)...
start "Attendance Frontend" cmd /k "cd /d F:\attendance_sheet_scanner\frontend && npm run dev"

timeout /t 3 /nobreak >nul
start http://localhost:5173
echo Both servers started! Open http://localhost:5173 in your browser.
