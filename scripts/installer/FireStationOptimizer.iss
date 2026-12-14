; Inno Setup script for the Fire Station Location Optimizer deployment.
; Builds FireStationOptimizer-Setup-YYYY-MM-DD.exe — a single-file installer
; that drops a self-contained Python distribution, the Streamlit app, the
; shipped maps/tables/data, and Start Menu shortcuts onto a Windows machine.
; No prior Python install or GitHub access required.
;
; Build prerequisites:
;   1. Inno Setup 6 installed (iscc.exe on PATH or referenced in build.ps1).
;   2. A populated portable Python tree at <staging_root>\python_dist\ with
;      all project deps installed (see scripts\installer\README.md).
;   3. The project tree staged at <staging_root>\ excluding .venv, .git,
;      __pycache__, and the Results\FireStationOptimizer-Findings\ working folder.
;
; Run: scripts\installer\build.ps1 (or iscc.exe scripts\installer\FireStationOptimizer.iss)

#define MyAppName          "Fire Station Location Optimizer"
#define MyAppVersion       "1.0.0"
#define MyAppPublisher     "Portfolio Project"
#define MyAppURL           "https://github.com/<user>/fire-station-location-optimization"
#define MyAppExeName       "scripts\LaunchApp.bat"
#define MyAppRefreshName   "scripts\RefreshData.bat"
#define MyAppRerunName     "scripts\RerunModeling.bat"

; StagingRoot is the directory containing python_dist\, app\, scripts\, etc.
; Override on the iscc command line: iscc /DStagingRoot=C:\path\to\staging FireStationOptimizer.iss
#ifndef StagingRoot
  #define StagingRoot "..\..\..\FireStationOptimizer-Staging"
#endif

[Setup]
AppId={{A1F3D0C5-2E68-4B47-9D3A-7C8F42E1B690}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
DefaultDirName={autopf}\FireStationOptimizer
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
AllowNoIcons=yes
OutputDir=Output
OutputBaseFilename=FireStationOptimizer-Setup
Compression=lzma2/ultra
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
UninstallDisplayName={#MyAppName}
UninstallDisplayIcon={app}\app\static\app_logo.ico
SetupIconFile={#StagingRoot}\app\static\app_logo.ico
SetupLogging=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a Desktop shortcut for the app"; \
    GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
; Portable Python distribution (Python interpreter + all site-packages).
Source: "{#StagingRoot}\python_dist\*"; DestDir: "{app}\python_dist"; \
    Flags: ignoreversion recursesubdirs createallsubdirs

; Streamlit viewer app.
Source: "{#StagingRoot}\app\*"; DestDir: "{app}\app"; \
    Flags: ignoreversion recursesubdirs createallsubdirs

; ETL package (fire_station_etl).
Source: "{#StagingRoot}\etl_pipeline\*"; DestDir: "{app}\etl_pipeline"; \
    Flags: ignoreversion recursesubdirs createallsubdirs

; Modeling package + notebook (notebook shipped for developer convenience; RerunModeling.bat uses fire_station_modeling.cli).
Source: "{#StagingRoot}\modeling\*"; DestDir: "{app}\modeling"; \
    Excludes: "*\__pycache__\*,*.pyc,*\Scratch.ipynb"; \
    Flags: ignoreversion recursesubdirs createallsubdirs

; Scripts (launcher .bat files).
Source: "{#StagingRoot}\scripts\LaunchApp.bat"; DestDir: "{app}\scripts"; \
    Flags: ignoreversion
Source: "{#StagingRoot}\scripts\RefreshData.bat"; DestDir: "{app}\scripts"; \
    Flags: ignoreversion
Source: "{#StagingRoot}\scripts\RerunModeling.bat"; DestDir: "{app}\scripts"; \
    Flags: ignoreversion
Source: "{#StagingRoot}\scripts\_rerun_modeling.py"; DestDir: "{app}\scripts"; \
    Flags: ignoreversion

; Shipped baseline outputs (maps + tables).
Source: "{#StagingRoot}\Results\figures\*"; DestDir: "{app}\Results\figures"; \
    Flags: ignoreversion recursesubdirs createallsubdirs; \
    Excludes: "*.zip"
Source: "{#StagingRoot}\Results\tables\*"; DestDir: "{app}\Results\tables"; \
    Flags: ignoreversion recursesubdirs createallsubdirs

; Shipped incident master.
Source: "{#StagingRoot}\ModelInputData\incident_master.csv"; \
    DestDir: "{app}\ModelInputData"; Flags: ignoreversion onlyifdoesntexist

; Deliverables (User Guide, Reading Guide, Index landing page — Markdown + HTML).
Source: "{#StagingRoot}\deliverables\*"; DestDir: "{app}\deliverables"; \
    Flags: ignoreversion recursesubdirs createallsubdirs

; Root-level files needed for editable-install resolution.
Source: "{#StagingRoot}\pyproject.toml"; DestDir: "{app}"; Flags: ignoreversion

; Empty placeholder for RawInputData/ so users have a clear drop target.
[Dirs]
; Every directory the user writes to during normal use needs users-modify so
; the .bat shortcuts work without UAC. Without these, Program Files' default
; ACL blocks non-admin writes and RefreshData/RerunModeling fail with ACCESS
; DENIED. Parents listed before children so Inno Setup creates them in order.
Name: "{app}\RawInputData"; Permissions: users-modify
Name: "{app}\ModelInputData"; Permissions: users-modify
Name: "{app}\Results"; Permissions: users-modify
Name: "{app}\Results\figures"; Permissions: users-modify
Name: "{app}\Results\tables"; Permissions: users-modify
Name: "{app}\cache"; Permissions: users-modify

[Icons]
Name: "{group}\Fire Station Location Optimizer"; Filename: "{app}\{#MyAppExeName}"; \
    WorkingDir: "{app}"; IconFilename: "{app}\app\static\app_logo.ico"; \
    Comment: "Launch the Streamlit viewer for the station location analysis"
Name: "{group}\Refresh Incident Data"; Filename: "{app}\{#MyAppRefreshName}"; \
    WorkingDir: "{app}"; \
    Comment: "Re-run the ETL on whatever is currently in RawInputData\"
Name: "{group}\Re-run Modeling (Optional)"; Filename: "{app}\{#MyAppRerunName}"; \
    WorkingDir: "{app}"; \
    Comment: "Regenerate the proposed station layouts from current data (5-30 min)"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{commondesktop}\Fire Station Location Optimizer"; Filename: "{app}\{#MyAppExeName}"; \
    WorkingDir: "{app}"; IconFilename: "{app}\app\static\app_logo.ico"; \
    Tasks: desktopicon

[UninstallDelete]
; Clean up generated content on uninstall. Leave RawInputData and
; ModelInputData alone so users don't lose dispatch files they've added.
Type: filesandordirs; Name: "{app}\python_dist"
Type: filesandordirs; Name: "{app}\Results\figures"
Type: filesandordirs; Name: "{app}\Results\tables"
Type: filesandordirs; Name: "{app}\app\__pycache__"
Type: filesandordirs; Name: "{app}\etl_pipeline\src\fire_station_etl\__pycache__"
Type: filesandordirs; Name: "{app}\modeling\src\fire_station_modeling\__pycache__"
