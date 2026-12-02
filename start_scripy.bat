@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0dist\scripy-v4.2.exe" (
    start "" "%~dp0dist\scripy-v4.2.exe"
    exit /b
)
if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0scripy.py"
    exit /b
)
echo A first-time setup is needed. Follow the Setup section in README.md.
echo Or use the standalone Windows app in dist\scripy-v4.2.exe.
pause
