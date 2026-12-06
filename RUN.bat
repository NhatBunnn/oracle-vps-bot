@echo off
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo [Error] .venv\Scripts\pythonw.exe not found
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" gui.py
