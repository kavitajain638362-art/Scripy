@echo off
cd /d "%~dp0"
if not exist ".venv-web\Scripts\python.exe" (
  echo First install Python 3.14 and run the setup commands in README.md.
  pause
  exit /b 1
)
".venv-web\Scripts\python.exe" tools\dev.py --open
pause
