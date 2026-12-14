# Creates a single root-level .venv covering ETL, modeling, and EDA.
# Run from the repo root: .\scripts\setup_venv.ps1

py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
pip install -e etl_pipeline/
pip install -e modeling/
python -m ipykernel install --user --name fire-station-313 --display-name "Python (fire-station-313)"
Write-Host "Done. Kernel 'fire-station-313' registered."
