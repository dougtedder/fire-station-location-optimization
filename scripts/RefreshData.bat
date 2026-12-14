@echo off
REM Regenerate ModelInputData/incident_master.csv from the files currently
REM in RawInputData/. Also writes a date-stamped backup copy.
REM
REM Drop new dispatch logs into RawInputData/ before running this.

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

echo Running ETL: %PY% -m fire_station_etl.cli build-master
"%PY%" -m fire_station_etl.cli build-master
if errorlevel 1 (
    echo.
    echo ETL failed. See errors above.
    pause
    exit /b 1
)

REM Date-stamped backup
for /f "tokens=2 delims==" %%I in ('"wmic os get localdatetime /value"') do set DT=%%I
set STAMP=%DT:~0,4%-%DT:~4,2%-%DT:~6,2%
if exist "ModelInputData\incident_master.csv" (
    copy /Y "ModelInputData\incident_master.csv" "ModelInputData\incident_master_%STAMP%.csv" >NUL
    echo Backup saved: ModelInputData\incident_master_%STAMP%.csv
)

echo.
echo ============================================
echo Refresh complete. Open ModelInputData\incident_master.csv to verify.
echo ============================================
pause
