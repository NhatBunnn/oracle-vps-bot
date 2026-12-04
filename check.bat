@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [Loi] Khong tim thay .venv\Scripts\python.exe
    pause
    exit /b 1
)

if not exist ".env" (
    echo [Loi] Chua co file .env! Hay copy .env.example thanh .env va dien thong tin.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" bot.py --check
pause
