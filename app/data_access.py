"""Read-only access to Results/ and ModelInputData/ outputs.

Runs are organized as a 2x2 grid:
- Objective: Coverage | Balanced Response Time
- Constraint: Locked Primary Station | Unconstrained
"""
from __future__ import annotations

import datetime as _dt
from pathlib import Path

import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = PROJECT_ROOT / "Results"
TABLES_DIR = RESULTS_DIR / "tables"
FIGURES_DIR = RESULTS_DIR / "figures"
MODEL_INPUT_DIR = PROJECT_ROOT / "ModelInputData"
LOGO_PATH = PROJECT_ROOT / "app" / "static" / "app_logo.png"

OBJECTIVES = ["Coverage", "Balanced"]
CONSTRAINTS = ["Locked Primary Station", "Unconstrained"]

RUNS = {
    ("Coverage", "Locked Primary Station"): {
        "xlsx": TABLES_DIR / "coverage_locked_central.xlsx",
        "map_pattern": "coverage_locked_central_{k}_stations.html",
        "k_values": [3, 4],
    },
    ("Coverage", "Unconstrained"): {
        "xlsx": TABLES_DIR / "coverage_unconstrained.xlsx",
        "map_pattern": "coverage_unconstrained_{k}_stations.html",
        "k_values": [3, 4],
    },
    ("Balanced", "Locked Primary Station"): {
        "xlsx": TABLES_DIR / "balanced_zone_response_times_locked_central.xlsx",
        "map_pattern": "balanced_zone_response_times_locked_central_{k}_stations.html",
        "k_values": [3, 4, 5, 6],
    },
    ("Balanced", "Unconstrained"): {
        "xlsx": TABLES_DIR / "balanced_zone_response_times_unconstrained.xlsx",
        "map_pattern": "balanced_zone_response_times_unconstrained_{k}_stations.html",
        "k_values": [3, 4, 5, 6],
    },
}


def objectives() -> list[str]:
    return OBJECTIVES


def constraints() -> list[str]:
    return CONSTRAINTS


def k_values_for(objective: str, constraint: str) -> list[int]:
    return RUNS[(objective, constraint)]["k_values"]


def xlsx_path_for(objective: str, constraint: str) -> Path:
    return RUNS[(objective, constraint)]["xlsx"]


def map_path_for(objective: str, constraint: str, k: int) -> Path:
    cfg = RUNS[(objective, constraint)]
    return FIGURES_DIR / cfg["map_pattern"].format(k=k)


@st.cache_data(show_spinner=False)
def list_xlsx_sheets(xlsx_path: str) -> list[str]:
    """Names of sheets in an xlsx, in order."""
    return list(pd.ExcelFile(xlsx_path).sheet_names)


@st.cache_data(show_spinner=False)
def load_sheet(xlsx_path: str, sheet_name: str) -> pd.DataFrame:
    """Read a single sheet as a DataFrame."""
    return pd.read_excel(xlsx_path, sheet_name=sheet_name)


@st.cache_data(show_spinner=False)
def load_map_html(map_path: str) -> str | None:
    """Return the HTML contents of a folium map file, or None if missing."""
    p = Path(map_path)
    if not p.exists():
        return None
    return p.read_text(encoding="utf-8")


def incident_master_mtime() -> _dt.datetime | None:
    """Last modified time of incident_master.csv, or None if not present."""
    p = MODEL_INPUT_DIR / "incident_master.csv"
    if not p.exists():
        return None
    return _dt.datetime.fromtimestamp(p.stat().st_mtime)


# Thresholds + colors for the cell-coloring overlay in `comparison_display_df`.
# Tune in place if the user wants different "improved / neutral / worse" cuts.
DELTA_THRESHOLD_MIN = 0.5      # |delta time| <= 0.5 min = neutral

# Projected Coverage cells are colored by the percentage-point delta from the
# matching Historic Coverage cell in the same row.
COVERAGE_NEUTRAL_PP = 3.0      # |Δ| <=  3 pp → neutral
COVERAGE_MILD_PP    = 10.0     # |Δ| <= 10 pp → mild improvement / regression
COVERAGE_STRONG_PP  = 25.0     # |Δ| <= 25 pp → improvement / regression; beyond = major

# 7-tier discrete palette (white text on each). Lighter shades for smaller deltas.
_GREEN_DEEP   = "background-color: #0a4d1a; color: white"
_GREEN        = "background-color: #1e6e3c; color: white"
_GREEN_LIGHT  = "background-color: #3a8f4f; color: white"
_NEUTRAL      = "background-color: #6e6e2a; color: white"
_RED_LIGHT    = "background-color: #8b4a4a; color: white"
_RED          = "background-color: #8b2a3a; color: white"
_RED_DEEP     = "background-color: #5a1a1f; color: white"


def _color_delta(val):
    """Green if proj is meaningfully faster than hist, red if slower, amber in between."""
    if pd.isna(val):
        return ""
    if val < -DELTA_THRESHOLD_MIN:
        return _GREEN
    if val > DELTA_THRESHOLD_MIN:
        return _RED
    return _NEUTRAL


def _gradient_for_coverage_delta(delta_pp: float) -> str:
    """7-tier gradient: deep green for big improvements through deep red for big regressions."""
    if pd.isna(delta_pp):
        return ""
    if delta_pp >  COVERAGE_STRONG_PP:   return _GREEN_DEEP
    if delta_pp >  COVERAGE_MILD_PP:     return _GREEN
    if delta_pp >  COVERAGE_NEUTRAL_PP:  return _GREEN_LIGHT
    if delta_pp >= -COVERAGE_NEUTRAL_PP: return _NEUTRAL
    if delta_pp >= -COVERAGE_MILD_PP:    return _RED_LIGHT
    if delta_pp >= -COVERAGE_STRONG_PP:  return _RED
    return _RED_DEEP


def _make_coverage_styler(ems_label: str, fire_label: str, other_label: str):
    """Factory: returns a func usable with Styler.apply(axis=None) that colors
    each Projected Coverage cell by its delta from the matching Historic Coverage cell.
    """
    pairs = [
        (("Projected Coverage", ems_label),   ("Historic Coverage", ems_label)),
        (("Projected Coverage", fire_label),  ("Historic Coverage", fire_label)),
        (("Projected Coverage", other_label), ("Historic Coverage", other_label)),
    ]

    def _apply(df: pd.DataFrame) -> pd.DataFrame:
        styles = pd.DataFrame("", index=df.index, columns=df.columns)
        for proj_col, hist_col in pairs:
            if proj_col not in df.columns or hist_col not in df.columns:
                continue
            for idx in df.index:
                p = df.loc[idx, proj_col]
                h = df.loc[idx, hist_col]
                if pd.isna(p) or pd.isna(h):
                    continue
                styles.loc[idx, proj_col] = _gradient_for_coverage_delta(p - h)
        return styles

    return _apply


def comparison_display_df(flat_df: pd.DataFrame, config: dict):
    """Rebuild the historic-vs-projected DataFrame as a Styler with grouped
    two-row column headers and formatting applied.

    Top header level: 'Historic', 'Projected', 'Delta', 'Coverage'.
    Bottom level: simple metric names; Coverage entries include the type-specific
    threshold in parens, pulled from `*_drive_time_threshold_min` config keys.
    """
    ems_t   = config["ems_drive_time_threshold_min"]
    fire_t  = config["fire_drive_time_threshold_min"]
    other_t = config["other_drive_time_threshold_min"]
    fmt_int = lambda t: f"{int(t)}" if float(t).is_integer() else f"{t:g}"

    ems_label   = f"EMS (≤{fmt_int(ems_t)} min)"
    fire_label  = f"Fire (≤{fmt_int(fire_t)} min)"
    other_label = f"Other (≤{fmt_int(other_t)} min)"

    flat_to_pair = {
        "n_hist":             ("Historic",            "n"),
        "n_total_hist":       ("Historic",            "n_total"),
        "hist_mean":          ("Historic",            "mean"),
        "hist_p50":           ("Historic",            "p50"),
        "hist_p75":           ("Historic",            "p75"),
        "hist_p90":           ("Historic",            "p90"),
        "n_virt":             ("Projected",           "n"),
        "proj_mean":          ("Projected",           "mean"),
        "proj_p50":           ("Projected",           "p50"),
        "proj_p75":           ("Projected",           "p75"),
        "proj_p90":           ("Projected",           "p90"),
        "delta_mean":         ("Delta",               "mean"),
        "delta_p90":          ("Delta",               "p90"),
        "hist_ems_cov_pct":   ("Historic Coverage",   ems_label),
        "hist_fire_cov_pct":  ("Historic Coverage",   fire_label),
        "hist_other_cov_pct": ("Historic Coverage",   other_label),
        "proj_ems_cov_pct":   ("Projected Coverage",  ems_label),
        "proj_fire_cov_pct":  ("Projected Coverage",  fire_label),
        "proj_other_cov_pct": ("Projected Coverage",  other_label),
    }

    out = pd.DataFrame()
    out[("", "# of Stations")] = flat_df["# of Stations"]
    out[("", "Zone")] = flat_df["zone"]
    for flat_col, pair in flat_to_pair.items():
        if flat_col in flat_df.columns:
            out[pair] = flat_df[flat_col]
    out.columns = pd.MultiIndex.from_tuples(list(out.columns))

    fmt = {
        ("Historic",  "n"):       "{:,.0f}",
        ("Historic",  "n_total"): "{:,.0f}",
        ("Historic",  "mean"):    "{:.2f}",
        ("Historic",  "p50"):  "{:.2f}",
        ("Historic",  "p75"):  "{:.2f}",
        ("Historic",  "p90"):  "{:.2f}",
        ("Projected", "n"):    "{:,.0f}",
        ("Projected", "mean"): "{:.2f}",
        ("Projected", "p50"):  "{:.2f}",
        ("Projected", "p75"):  "{:.2f}",
        ("Projected", "p90"):  "{:.2f}",
        ("Delta",     "mean"): "{:+.2f}",
        ("Delta",     "p90"):  "{:+.2f}",
        ("Historic Coverage",   ems_label):   "{:.2f}%",
        ("Historic Coverage",   fire_label):  "{:.2f}%",
        ("Historic Coverage",   other_label): "{:.2f}%",
        ("Projected Coverage",  ems_label):   "{:.2f}%",
        ("Projected Coverage",  fire_label):  "{:.2f}%",
        ("Projected Coverage",  other_label): "{:.2f}%",
    }
    fmt = {k: v for k, v in fmt.items() if k in out.columns}
    styler = out.style.format(fmt)

    delta_cols = [c for c in out.columns if c[0] == "Delta"]
    if delta_cols:
        styler = styler.map(_color_delta, subset=delta_cols)
    if any(c[0] == "Projected Coverage" for c in out.columns):
        styler = styler.apply(
            _make_coverage_styler(ems_label, fire_label, other_label),
            axis=None,
        )
    return styler
