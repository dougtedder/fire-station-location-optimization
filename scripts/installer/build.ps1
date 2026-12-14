# Build the FireStationOptimizer-Setup .exe by invoking the Inno Setup Compiler.
#
# Prerequisites:
#   1. Inno Setup 6 installed. Default path: C:\Program Files (x86)\Inno Setup 6\ISCC.exe
#   2. A populated staging tree containing python_dist\, app\, etl_pipeline\,
#      modeling\, scripts\, Results\, ModelInputData\, deliverables\,
#      pyproject.toml. See scripts\installer\README.md for how to build it.
#
# Usage:
#   .\scripts\installer\build.ps1                              # uses default staging path
#   .\scripts\installer\build.ps1 -StagingRoot D:\FSO-Staging  # custom staging
#   .\scripts\installer\build.ps1 -IsccPath "C:\Tools\ISCC.exe"

[CmdletBinding()]
param(
    [string]$StagingRoot = (Join-Path (Split-Path $PSScriptRoot -Parent | Split-Path -Parent) "..\FireStationOptimizer-Staging"),
    [string]$IsccPath    = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    [string]$OutputDir   = (Join-Path $PSScriptRoot "Output")
)

$ErrorActionPreference = "Stop"

$StagingRoot = (Resolve-Path -Path $StagingRoot -ErrorAction Stop).Path
$IssPath     = Join-Path $PSScriptRoot "FireStationOptimizer.iss"

if (-not (Test-Path $IsccPath)) {
    Write-Error "Inno Setup Compiler not found at: $IsccPath`nInstall Inno Setup 6 from https://jrsoftware.org/isinfo.php or pass -IsccPath."
}
if (-not (Test-Path $IssPath)) {
    Write-Error "Inno Setup script not found at: $IssPath"
}

# Sanity-check the staging tree
$required = @("python_dist", "app", "scripts", "modeling", "etl_pipeline",
              "Results\figures", "Results\tables", "ModelInputData\incident_master.csv",
              "deliverables", "pyproject.toml")
foreach ($p in $required) {
    $full = Join-Path $StagingRoot $p
    if (-not (Test-Path $full)) {
        Write-Error "Missing required staging path: $full"
    }
}

# Output filename gets a date stamp; Inno's OutputBaseFilename handles the prefix.
$stamp     = Get-Date -Format "yyyy-MM-dd"
$outputExe = "FireStationOptimizer-Setup-$stamp"

if (-not (Test-Path $OutputDir)) {
    New-Item -ItemType Directory -Path $OutputDir | Out-Null
}

Write-Host "Building installer..."
Write-Host "  Inno Setup: $IsccPath"
Write-Host "  Staging:    $StagingRoot"
Write-Host "  Output:     $OutputDir\$outputExe.exe"
Write-Host ""

& $IsccPath `
    "/DStagingRoot=$StagingRoot" `
    "/O$OutputDir" `
    "/F$outputExe" `
    $IssPath

if ($LASTEXITCODE -ne 0) {
    Write-Error "ISCC failed with exit code $LASTEXITCODE"
}

$builtExe = Join-Path $OutputDir "$outputExe.exe"
if (Test-Path $builtExe) {
    $sizeMB = (Get-Item $builtExe).Length / 1MB
    Write-Host ""
    Write-Host "============================================"
    Write-Host "Installer built successfully:"
    Write-Host "  $builtExe"
    Write-Host "  Size: $('{0:N1}' -f $sizeMB) MB"
    Write-Host "============================================"
} else {
    Write-Error "ISCC reported success but the expected output file is missing: $builtExe"
}
