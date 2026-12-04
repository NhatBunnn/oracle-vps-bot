@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [Loi] Khong tim thay .venv\Scripts\python.exe
    pause
    exit /b 1
)

echo Dang mo giao dien Oracle Cloud VPS Bot...
".venv\Scripts\python.exe" gui.py
if %errorlevel% neq 0 (
    echo.
    echo [Loi] Giao dien gap su co khi khoi dong.
    pause
)
