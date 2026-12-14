@echo off
REM One-time install of the Python environment.
REM Requires Python 3.13 to already be installed (https://www.python.org/downloads/).
REM
REM Run this once on a new machine. It creates the .venv folder, installs all
REM dependencies, and registers the Jupyter kernel. Takes ~5 minutes.

setlocal
cd /d "%~dp0\.."

where py >NUL 2>&1
if errorlevel 1 (
    echo ERROR: 'py' launcher not found. Install Python 3.13 from python.org first.
    pause
    exit /b 1
)

echo Running setup_venv.ps1 ...
powershell -ExecutionPolicy Bypass -File "%~dp0\setup_venv.ps1"
if errorlevel 1 (
    echo.
    echo Install failed. See errors above.
    pause
    exit /b 1
)

echo.
echo ============================================
echo Install complete.
echo You can now double-click LaunchApp.bat to open the viewer,
echo or RefreshData.bat to regenerate incident_master.csv.
echo ============================================
pause
