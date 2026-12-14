from __future__ import annotations

from pathlib import Path


PACKAGE_ROOT = Path(__file__).resolve().parent


def _find_project_root() -> Path:
    """Locate the project root in both dev and installed layouts.

    Walks up from this file looking for ``app/App.py`` — that file exists
    at the project root in the dev repo *and* at the install root in the
    bundled deployment (the installer's .iss ships ``app/`` at ``{app}/app/``).

    Without this, a hard-coded ``Path(__file__).parents[N]`` chain works for
    editable installs but lands inside ``python_dist/`` when the package is
    installed non-editable into a portable Python distribution.
    """
    for parent in [PACKAGE_ROOT] + list(PACKAGE_ROOT.parents):
        if (parent / "app" / "App.py").exists():
            return parent
    # Last-resort fallback: editable-install convention
    # (fire_station_etl/ → src/ → etl_pipeline/ → repo_root)
    return PACKAGE_ROOT.parent.parent.parent


REPO_ROOT = _find_project_root()
ETL_ROOT = REPO_ROOT / "etl_pipeline"          # kept for back-compat
PROJECT_ROOT = REPO_ROOT                       # kept for back-compat with config.py imports
RAW_INPUT_DIR = REPO_ROOT / "RawInputData"
MODEL_INPUT_DIR = REPO_ROOT / "ModelInputData"
RESULTS_DIR = REPO_ROOT / "Results"
