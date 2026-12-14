# Build the frozen findings bundle (zip) for stakeholder handoff.
# Copies the polished outputs from Results/ into a staging folder, drops in the
# Index.html and Reading-Guide.pdf, and zips the result.
#
# Re-run after producing new outputs to refresh the bundle.

$ErrorActionPreference = "Stop"
$repoRoot = Resolve-Path "$PSScriptRoot\.."
$stamp    = Get-Date -Format "yyyy-MM-dd"
$stagingRoot = Join-Path $repoRoot "Results\FireStationOptimizer-Findings"
$zipPath  = Join-Path $repoRoot "Results\FireStationOptimizer-Findings-$stamp.zip"

if (Test-Path $stagingRoot) { Remove-Item $stagingRoot -Recurse -Force }
if (Test-Path $zipPath)     { Remove-Item $zipPath -Force }
New-Item -ItemType Directory -Path $stagingRoot | Out-Null
New-Item -ItemType Directory -Path (Join-Path $stagingRoot "Maps")   | Out-Null
New-Item -ItemType Directory -Path (Join-Path $stagingRoot "Tables") | Out-Null
New-Item -ItemType Directory -Path (Join-Path $stagingRoot "Charts") | Out-Null

# --- Maps: all canonical run maps plus the two context maps ---
$mapPatterns = @(
    "balanced_zone_response_times_locked_central_*_stations.html",
    "balanced_zone_response_times_unconstrained_*_stations.html",
    "coverage_locked_central_*_stations.html",
    "coverage_unconstrained_*_stations.html",
    "candidates_vs_demand_map.html",
    "demand_by_zone_map.html"
)
$figDir = Join-Path $repoRoot "Results\figures"
$copiedMaps = 0
foreach ($pat in $mapPatterns) {
    Get-ChildItem -Path $figDir -Filter $pat -ErrorAction SilentlyContinue | ForEach-Object {
        Copy-Item $_.FullName -Destination (Join-Path $stagingRoot "Maps") -Force
        $copiedMaps++
    }
}
Write-Host "Copied $copiedMaps map(s)."

# --- Tables: all xlsx in Results/tables/ ---
$tblDir = Join-Path $repoRoot "Results\tables"
$copiedTables = 0
Get-ChildItem -Path $tblDir -Filter "*.xlsx" -ErrorAction SilentlyContinue | ForEach-Object {
    Copy-Item $_.FullName -Destination (Join-Path $stagingRoot "Tables") -Force
    $copiedTables++
}
Write-Host "Copied $copiedTables table(s)."

# --- Charts: selected PNGs ---
$chartFiles = @("k_sweep.png", "k_sweep_unconstrained.png", "demand_by_zone.png",
                "drive_time_validation_post.png", "candidates_vs_demand.png")
$copiedCharts = 0
foreach ($f in $chartFiles) {
    $src = Join-Path $figDir $f
    if (Test-Path $src) {
        Copy-Item $src -Destination (Join-Path $stagingRoot "Charts") -Force
        $copiedCharts++
    }
}
Write-Host "Copied $copiedCharts chart(s)."

# --- Deliverable docs ---
$deliv = Join-Path $repoRoot "deliverables"
Copy-Item (Join-Path $deliv "Index.html") -Destination $stagingRoot -Force
if (Test-Path (Join-Path $deliv "Reading-Guide.pdf")) {
    Copy-Item (Join-Path $deliv "Reading-Guide.pdf") -Destination $stagingRoot -Force
} else {
    # Markdown fallback if PDF hasn't been authored yet
    Copy-Item (Join-Path $deliv "Reading-Guide.md") -Destination $stagingRoot -Force
    Write-Warning "Reading-Guide.pdf not found; copied Reading-Guide.md instead. Export the .md to PDF before final delivery."
}

# --- Zip ---
Compress-Archive -Path "$stagingRoot\*" -DestinationPath $zipPath -CompressionLevel Optimal
$zipSizeMB = (Get-Item $zipPath).Length / 1MB
Write-Host ""
Write-Host "============================================"
Write-Host "Bundle complete:"
Write-Host "  Staging: $stagingRoot"
Write-Host "  Zip:     $zipPath  ($("{0:N1}" -f $zipSizeMB) MB)"
Write-Host "============================================"
