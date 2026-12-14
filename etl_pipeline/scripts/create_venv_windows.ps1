py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
python -m ipykernel install --user --name fire-station-313 --display-name "Python (fire-station-313)"
