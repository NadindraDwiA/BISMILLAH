@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Menyiapkan PhoneCast pertama kali...
  python -m venv .venv || exit /b 1
  .venv\Scripts\python -m pip install -r requirements-dev.txt || exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m phonecast
