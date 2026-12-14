python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
python -m ipykernel install --user --name fire-station-313 --display-name "Python (fire-station-313)"
