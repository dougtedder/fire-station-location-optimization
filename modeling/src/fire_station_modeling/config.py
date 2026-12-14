from pathlib import Path

_PACKAGE_ROOT = Path(__file__).resolve().parent


def _find_project_root() -> Path:
    """Locate the project root in both dev and installed layouts.

    Walks up from this file looking for ``app/App.py`` — that file exists
    at the project root in the dev repo *and* at the install root in the
    bundled deployment. Without this, a hard-coded ``parents[N]`` chain works
    for editable installs but lands inside ``python_dist/`` when the package
    is installed non-editable into a portable Python distribution.
    """
    for parent in [_PACKAGE_ROOT] + list(_PACKAGE_ROOT.parents):
        if (parent / "app" / "App.py").exists():
            return parent
    # Last-resort fallback: editable-install convention
    # (fire_station_modeling/ → src/ → modeling/ → repo_root)
    return _PACKAGE_ROOT.parents[2]


REPO_ROOT = _find_project_root()
MODEL_INPUT_DIR = REPO_ROOT / "ModelInputData"
RESULTS_DIR = REPO_ROOT / "Results"

# Existing station locations.
# Keys must match the `station` column in incident_master.csv. If you fork this
# repo to analyze a different service area, replace these with your department's
# station identifiers and coordinates. The coords below sit on the road graph
# for the configured `place` (see isochrones.py) so the OSM Dijkstra succeeds.
EXISTING_STATIONS = {
    "D-1 - Station 1": {"label": "Station 1", "coords": (43.73750, -70.42473)},
    "D-2 - Station 2": {"label": "Station 2", "coords": (43.68523154066995, -70.42918596148601)},
    "D-3 - Station 3": {"label": "Station 3", "coords": (43.75907737602188, -70.4676921066869)},
    "D-4 - Station 4": {"label": "Station 4", "coords": (43.79841878774131, -70.45537773829)},
    "D-5 - Station 5": {"label": "Station 5", "coords": (43.64164233377274, -70.398123955983)},
    "D-6 - Station 6": {"label": "Station 6", "coords": (43.70005931541813, -70.49848422380092)},
}


# Turnout time — seconds from dispatch to truck moving.
# Uniform across all call types (configurable per department policy).
TURNOUT_TIME_SEC: int = 120

DEFAULT_CONFIG = {
    # Parallelism — set to -1 to use all cores, -2 to leave one free, or a positive int
    # drive_time_matrix: one Dijkstra per candidate site (biggest bottleneck, most benefit)
    # k_sweep: one PuLP solve per k value
    # pareto_sweep: one PuLP solve per weight combination
    "n_jobs_matrix": -1,      # leave one core free during matrix computation
    "n_jobs_k_sweep": -1,      # sequential by default — each solve is fast post-aggregation
    "n_jobs_pareto": -1,       # sequential by default — can parallelize if sweep is large
    # Optimization scope
    "num_stations": 3,                       # baseline scenario — reduction from current count; vary in k_sweep
    "locked_station_keys": ["D-2 - Station 2"],  # always selected (the designated primary station)
    "candidate_grid_spacing_m": 1000,        # grid spacing for new candidate locations
    "n_demand_clusters": 1000,               # k-means clusters for demand aggregation; higher = more accurate, slower LP

    # Zone coverage floors — disabled for k-sweep (all zeros = no hard constraint).
    # The k-sweep uses these as a post-hoc reporting check, not an LP constraint.
    # To enforce minimum coverage in a specific solve, override this dict with non-zero values.
    # Keys must match zone values in incident_master.csv exactly.
    "zone_coverage_floors": {
        "1 - District 1": 0.0,
        "2 - District 2": 0.0,
        "3 - District 3": 0.0,
        "4 - District 4": 0.0,
        "5 - District 5": 0.0,
        "6 - District 6": 0.0,
    },

    # Time-tier coverage thresholds — [short, long] in total response-time minutes.
    # short (index 0): tighter zone, analogous to fire suppression priority (e.g. 4 min)
    # long  (index 1): broader zone, analogous to ALS/EMS response (e.g. 8 min)
    # These drive LP objectives, map isochrones, and per-type % reporting.
    "coverage_thresholds_min": [6.0, 8.0],

    # Diminishing-returns threshold for recommended-k selection.
    # The sweep recommends the smallest k where adding one more station
    # yields less than this fraction of additional long-zone coverage.
    "recommendation_marginal_gain_threshold": 0.05,

    # Turnout time — minutes from dispatch to truck moving (derived from constant above).
    # Subtracted from response-time thresholds to get the effective drive-time budget.
    # Both keys retained for compatibility with downstream callsites; both evaluate
    # to the same uniform value.
    "turnout_time_ems_min":        TURNOUT_TIME_SEC / 60,
    "turnout_time_fire_other_min": TURNOUT_TIME_SEC / 60,

    # Total response-time standards (dispatch → on-scene, including turnout).
    # The optimizer converts these to effective drive-time thresholds by subtracting turnout.
    "ems_drive_time_threshold_min": 8.0,
    "fire_drive_time_threshold_min": 6.0,
    "other_drive_time_threshold_min": 10.0,
    "existing_station_proximity_min": 1.0,   # drive-time within which an existing station is "close enough" to an optimal point

    # Zones that receive the town-centre zone premium in the experience modifier.
    # Set to whichever districts have disproportionate congestion (e.g. near
    # the town centre or major arterial corridor). Verify against incident zone
    # value_counts() before assuming district numbers map to geography.
    "town_centre_zones": ["2 - District 2"],

    # Financial model
    "npv_discount_rate": 0.04,               # 4% — typical municipal GO bond rate
    "npv_horizons_years": [10, 20],

    # Weighted multi-objective — weights must sum to 1.0.
    # long_coverage  = all incidents within coverage_thresholds_min[1] (e.g. 8 min)
    # short_coverage = all incidents within coverage_thresholds_min[0] (e.g. 4 min)
    "objectives": [
        {"name": "long_coverage",     "weight": 0.40, "direction": "maximize"},
        {"name": "short_coverage",    "weight": 0.20, "direction": "maximize"},
        {"name": "avg_response_time", "weight": 0.20, "direction": "minimize"},
        {"name": "cost",              "weight": 0.20, "direction": "minimize"},
    ],
}
