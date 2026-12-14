@echo off
REM Re-run the station-optimization modeling pipeline against the current
REM ModelInputData/incident_master.csv. Regenerates the HTML maps in
REM Results/figures/ and the xlsx tables in Results/tables/ used by the
REM Streamlit app.
REM
REM Optional. Takes 5-30 minutes depending on whether the OSM road-network
REM and travel-time caches are warm. If anything goes wrong, uninstalling
REM and reinstalling restores the original shipped baseline.

setlocal
cd /d "%~dp0\.."

REM --- Pick a Python: bundled python_dist (installer) preferred, .venv fallback (dev) ---
if exist "python_dist\python.exe" (
    set "PY=python_dist\python.exe"
    echo Using bundled Python: %PY%
) else if exist ".venv\Scripts\python.exe" (
    set "PY=.venv\Scripts\python.exe"
    echo Using developer venv: %PY%
) else (
    echo ERROR: no Python found. Expected python_dist\ ^(installer^) or .venv\ ^(developer^).
    pause
    exit /b 1
)

if not exist "ModelInputData\incident_master.csv" (
    echo ERROR: ModelInputData\incident_master.csv not found.
    echo Run scripts\RefreshData.bat first to build the incident master file.
    pause
    exit /b 1
)

echo.
echo ============================================
echo Re-running modeling pipeline. This may take 5-30 minutes.
echo Do not close this window. Progress will appear below.
echo ============================================
echo.

REM Delegate to a Python wrapper that invokes the fire_station_modeling CLI and
REM filters benign loky/zmq shutdown noise out of stderr (cosmetic tracebacks
REM that appear AFTER the pipeline has finished writing its outputs). Real
REM errors pass through unchanged.
"%PY%" scripts\_rerun_modeling.py

if errorlevel 1 (
    echo.
    echo ============================================
    echo Re-run FAILED. See errors above.
    echo To restore the shipped outputs, uninstall and reinstall.
    echo ============================================
    pause
    exit /b 1
)

echo.
echo ============================================
echo Re-run complete. Regenerated outputs:
echo   Results\figures\*.html   (station maps)
echo   Results\figures\*.png    (supporting charts)
echo   Results\tables\*.xlsx    (per-run workbooks)
echo.
echo Launch the Streamlit app (scripts\LaunchApp.bat or Start Menu)
echo and reload your browser to see the updated content.
echo ============================================
pause
