@echo off
REM Launch the Streamlit viewer app. Run this from the project root by
REM double-clicking it, or from the repo: scripts\LaunchApp.bat

setlocal
cd /d "%~dp0\.."

REM --- Pick a Python: bundled python_dist (installer) preferred, .venv fallback (dev) ---
if exist "python_dist\python.exe" (
    set "PY=python_dist\python.exe"
) else if exist ".venv\Scripts\python.exe" (
    set "PY=.venv\Scripts\python.exe"
) else (
    echo ERROR: no Python found. Expected python_dist\ ^(installer^) or .venv\ ^(developer^).
    echo Developers: run scripts\InstallOnce.bat first.
    pause
    exit /b 1
)

REM Kill any leftover Streamlit process from a previous launch so we don't
REM hit a stale in-memory module cache (port 8501 stays bound otherwise).
taskkill /F /IM streamlit.exe >nul 2>nul

REM Pre-populate streamlit's credentials.toml so it doesn't prompt for an
REM email address on first run. (Leaving email blank skips the prompt; the
REM "if not exist" guard means we never overwrite a user's prior choice.)
if not exist "%USERPROFILE%\.streamlit" mkdir "%USERPROFILE%\.streamlit"
if not exist "%USERPROFILE%\.streamlit\credentials.toml" (
    > "%USERPROFILE%\.streamlit\credentials.toml" echo [general]
    >> "%USERPROFILE%\.streamlit\credentials.toml" echo email = ""
)

echo Starting Streamlit viewer at http://localhost:8501 ...
echo Close this window or press Ctrl+C to stop the app.
"%PY%" -m streamlit run app\App.py --server.address=localhost
