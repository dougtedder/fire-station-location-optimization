"""
Experience modifier: calibrate osmnx drive-time predictions using historical
dispatch-to-on-scene data.

Two-level modifier structure
-----------------------------
global_modifier  — scalar applied uniformly to the whole matrix for a
                   given (season, day_type, time_bucket) segment.
zone_premium     — additional multiplier stacked on top for town-centre
                   demand nodes (Districts 1 & 2), where congestion is
                   disproportionately worse during commute hours.

Typical usage
-------------
    mod_table = build_modifier_table(incidents, tt_matrix, demand_coords,
                                     all_candidates, EXISTING_STATIONS, config)

    modifier = lookup_modifier(mod_table, 'winter', 'weekday', 'morning_rush')
    adjusted = apply_modifier(tt_matrix, modifier, zone_labels=demand_zones)
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree


# ── constants ─────────────────────────────────────────────────────────────────

SEASON_MAP: dict[int, str] = {
    12: "winter", 1: "winter",  2: "winter",
     3: "spring", 4: "spring",  5: "spring",
     6: "summer", 7: "summer",  8: "summer",
     9: "fall",  10: "fall",   11: "fall",
}

_DEFAULT_TOWN_CENTRE_ZONES = {"2 - District 2"}  # fallback only; prefer config["town_centre_zones"]


def _town_centre_zones(config: dict) -> set[str]:
    return set(config.get("town_centre_zones", _DEFAULT_TOWN_CENTRE_ZONES))

# Incidents with actual/predicted ratio outside this range are likely data
# errors (cancelled en-route, duplicate records, GPS drift) and are excluded.
RATIO_MIN = 0.3
RATIO_MAX = 3.0

# Minimum incidents in a town-centre sub-group to trust the zone premium;
# if fewer, fall back to 1.0 (no premium).
MIN_ZONE_INCIDENTS = 10


# ── temporal helpers ──────────────────────────────────────────────────────────

def _season(month: pd.Series) -> pd.Series:
    return month.map(SEASON_MAP)


def _day_type(dow: pd.Series) -> pd.Series:
    return np.where(dow < 5, "weekday", "weekend")


def _time_bucket(hour: pd.Series) -> pd.Series:
    conditions = [
        (hour < 6) | (hour >= 22),
        (hour >= 6)  & (hour < 9),
        (hour >= 9)  & (hour < 16),
        (hour >= 16) & (hour < 19),
        (hour >= 19) & (hour < 22),
    ]
    choices = ["overnight", "morning_rush", "midday", "evening_rush", "evening"]
    return pd.Series(np.select(conditions, choices, default="unknown"), index=hour.index)


# ── station → candidate index map ─────────────────────────────────────────────

def _build_station_map(existing_stations: dict, cand_arr: np.ndarray) -> dict[str, int]:
    """Map station keys and labels to their nearest index in the candidate array."""
    mapping: dict[str, int] = {}
    for key, info in existing_stations.items():
        coord = np.array(info["coords"])
        idx = int(np.argmin(np.sum((cand_arr - coord) ** 2, axis=1)))
        mapping[key] = idx
        mapping[info["label"]] = idx
    return mapping


# ── core computation ──────────────────────────────────────────────────────────

def build_modifier_table(
    incidents: pd.DataFrame,
    tt_matrix: np.ndarray,
    demand_coords: list | np.ndarray,
    candidate_coords: list | np.ndarray,
    existing_stations: dict,
    config: dict,
) -> pd.DataFrame:
    """Derive experience modifiers from historical dispatch-to-arrival data.

    Args:
        incidents:         Incident dataframe produced by load_incidents() +
                           classify_incidents().  Must contain:
                             first_unit_travel_time_min,
                             response_first_dispatch_datetime,
                             dispatch_latitude, dispatch_longitude,
                             station (optional), zone (optional).
        tt_matrix:         (N_demand, N_candidates) matrix in minutes.
        demand_coords:     (N_demand, 2) lat/lon array for each demand node.
        candidate_coords:  (N_candidates, 2) lat/lon array for each candidate.
        existing_stations: EXISTING_STATIONS dict from config.
        config:            DEFAULT_CONFIG — supplies town_centre_zones.

    Returns:
        DataFrame indexed by (season, day_type, time_bucket) with columns:
            global_modifier  — median(actual / predicted) for the segment.
            zone_premium     — extra multiplier for Districts 1 & 2 on top of
                               global_modifier; 1.0 when data is too sparse.
            n_global         — incident count used for global_modifier.
            n_zone           — town-centre incident count used for zone_premium.
    """
    df = _prepare(incidents, tt_matrix, demand_coords, candidate_coords,
                  existing_stations, config)

    if df.empty:
        raise ValueError(
            "No usable incidents after filtering. Check that "
            "first_unit_travel_time_min is populated in the incident master."
        )

    rows = []
    for (season, day_type, time_bucket), grp in df.groupby(
        ["season", "day_type", "time_bucket"], observed=True
    ):
        global_mod = float(np.median(grp["ratio"]))
        n_global   = len(grp)

        tc = grp[grp["in_town_centre"]]
        if len(tc) >= MIN_ZONE_INCIDENTS:
            zone_premium = float(np.median(tc["ratio"]) / global_mod)
        else:
            zone_premium = 1.0

        rows.append({
            "season":          season,
            "day_type":        day_type,
            "time_bucket":     time_bucket,
            "global_modifier": global_mod,
            "zone_premium":    zone_premium,
            "n_global":        n_global,
            "n_zone":          len(tc),
        })

    return (
        pd.DataFrame(rows)
        .set_index(["season", "day_type", "time_bucket"])
        .sort_index()
    )


def _prepare(
    incidents: pd.DataFrame,
    tt_matrix: np.ndarray,
    demand_coords,
    candidate_coords,
    existing_stations: dict,
    config: dict,
) -> pd.DataFrame:
    """Filter incidents and attach actual/predicted ratio to each row."""
    df = incidents.copy()

    df["response_first_dispatch_datetime"] = pd.to_datetime(
        df["response_first_dispatch_datetime"], errors="coerce"
    )

    df = df.dropna(subset=[
        "first_unit_travel_time_min",
        "dispatch_latitude",
        "dispatch_longitude",
    ])

    df["actual_travel_min"] = df["first_unit_travel_time_min"]
    df = df[(df["actual_travel_min"] > 0) & (df["actual_travel_min"] < 60)].copy()

    # Map each incident to its nearest demand node and look up predicted time
    demand_arr = np.array(demand_coords)
    cand_arr   = np.array(candidate_coords)

    incident_coords = df[["dispatch_latitude", "dispatch_longitude"]].values
    _, demand_idx = cKDTree(demand_arr).query(incident_coords)

    # Map responding station key → candidate index
    station_map = _build_station_map(existing_stations, cand_arr)
    if "station" in df.columns:
        cand_idx = df["station"].map(station_map).fillna(-1).astype(int).values
    else:
        # Fall back to nearest existing station when station column is absent
        _, cand_idx = cKDTree(cand_arr[: len(existing_stations)]).query(incident_coords)

    valid = cand_idx >= 0
    df = df[valid].copy()
    demand_idx = demand_idx[valid]
    cand_idx   = cand_idx[valid]

    df["predicted_travel_min"] = tt_matrix[demand_idx, cand_idx]
    df = df[df["predicted_travel_min"] > 0].copy()

    df["ratio"] = df["actual_travel_min"] / df["predicted_travel_min"]
    df = df[(df["ratio"] >= RATIO_MIN) & (df["ratio"] <= RATIO_MAX)].copy()

    # Temporal features
    dt = df["response_first_dispatch_datetime"]
    df["season"]      = _season(dt.dt.month)
    df["day_type"]    = _day_type(dt.dt.dayofweek)
    df["time_bucket"] = _time_bucket(dt.dt.hour)

    # Town-centre flag from zone column
    if "zone" in df.columns:
        df["in_town_centre"] = df["zone"].isin(_town_centre_zones(config))
    else:
        df["in_town_centre"] = False

    return df


# ── lookup and apply ──────────────────────────────────────────────────────────

def lookup_modifier(
    mod_table: pd.DataFrame,
    season: str,
    day_type: str,
    time_bucket: str,
) -> dict[str, float]:
    """Return modifier values for a temporal segment.

    Falls back to no-op (1.0) when the segment has no historical data.
    """
    key = (season, day_type, time_bucket)
    if key not in mod_table.index:
        return {"global_modifier": 1.0, "zone_premium": 1.0}
    row = mod_table.loc[key]
    return {
        "global_modifier": float(row["global_modifier"]),
        "zone_premium":    float(row["zone_premium"]),
    }


def apply_modifier(
    tt_matrix: np.ndarray,
    modifier: dict[str, float],
    zone_labels: list[str | None] | None = None,
    config: dict | None = None,
) -> np.ndarray:
    """Apply a modifier dict to the drive-time matrix.

    Args:
        tt_matrix:   (N_demand, N_candidates) matrix in minutes.
        modifier:    dict from lookup_modifier().
        zone_labels: (N_demand,) zone string per demand node.  When provided,
                     town-centre rows receive the zone_premium on top of the
                     global modifier.
        config:      DEFAULT_CONFIG — used to resolve town_centre_zones.
                     Falls back to the module default when omitted.

    Returns:
        Adjusted matrix of the same shape — does not modify tt_matrix in place.
    """
    adjusted = tt_matrix * modifier["global_modifier"]

    if zone_labels is not None and modifier["zone_premium"] != 1.0:
        tc_zones = _town_centre_zones(config or {})
        tc_rows = np.array([z in tc_zones for z in zone_labels])
        adjusted = adjusted.copy()
        adjusted[tc_rows] *= modifier["zone_premium"]

    return adjusted


def build_validation_df(
    incidents: pd.DataFrame,
    tt_matrix: np.ndarray,
    demand_coords: np.ndarray,
    candidate_coords: list,
    existing_stations: dict,
    config: dict,
) -> pd.DataFrame:
    """Return per-incident matched DataFrame for drive-time validation.

    Columns include actual_travel_min, predicted_travel_min, ratio,
    season, day_type, time_bucket, in_town_centre, zone.
    One row per incident that has a valid station match and travel time.
    """
    return _prepare(incidents, tt_matrix, demand_coords, candidate_coords, existing_stations, config)
