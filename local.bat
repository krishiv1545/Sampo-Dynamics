@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    python -m venv .venv || exit /b 1
)
.venv\Scripts\python.exe -c "import app, fastapi, uvicorn, docling, rapidocr" 2>nul
if errorlevel 1 (
    .venv\Scripts\python.exe -m pip install -e ".[ocr]" || exit /b 1
)
.venv\Scripts\python.exe -u scripts\run_app.py local
exit /b %errorlevel%
