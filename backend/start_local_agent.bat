@echo off
title Eduquity Local OCR Agent (127.0.0.1:8765)
cd /d "%~dp0"
echo Starting Eduquity Local OCR Agent on http://127.0.0.1:8765 ...
echo Keep this window open while scanning PDFs in the browser.
echo.
if exist "venv\Scripts\python.exe" (
    venv\Scripts\python.exe local_agent.py
) else (
    python local_agent.py
)
pause
