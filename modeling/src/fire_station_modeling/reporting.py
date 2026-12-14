"""Summary tables and recommendation helpers for the station-optimisation notebook.

Functions return raw DataFrames; the notebook handles styling and display.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd


def _haversine_km(c1, c2) -> float:
    """Great-circle distance in km between two (lat, lon) points."""
    lat1, lon1, lat2, lon2 = map(math.radians, [c1[0], c1[1], c2[0], c2[1]])
    dlat = lat2 - lat1
    dlon = lon2 - lon1
    a = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def balanced_summary(results: dict, adjusted_tt_matrix: np.ndarray,
                     incident_weights: np.ndarray) -> pd.DataFrame:
    """Per-k summary table: avg/p75/p90 RT + EMS/Fire/Other coverage %."""
    rows = []
    for k, r in results.items():
        sel_times = adjusted_tt_matrix[:, r["selected_indices"]]
        min_times = sel_times.min(axis=1)
        rows.append({
            "# of Stations": k,
            "avg_rt_min": r["scores"]["avg_response_time"],
            "p75_rt_min": float(np.percentile(np.repeat(min_times, incident_weights.astype(int)), 75)),
            "p90_rt_min": float(np.percentile(np.repeat(min_times, incident_weights.astype(int)), 90)),
            "ems_cov_pct": r["scores"]["ems_coverage"] * 100,
            "fire_cov_pct": r["scores"]["fire_coverage"] * 100,
            "other_cov_pct": r["scores"]["other_coverage"] * 100,
        })
    return pd.DataFrame(rows).set_index("# of Stations")


def per_zone_response_time_stats(results, adjusted_tt_matrix: np.ndarray,
                                 incident_weights: np.ndarray, demand_zones: list,
                                 type_weights: dict, config: dict) -> pd.DataFrame:
    """Per-(# of Stations, zone) full-RT stats + per-type coverage %.

    Accepts either {k: result_dict} or a DataFrame with 'num_stations' +
    'selected_indices' columns.

    Time columns are full dispatch-to-arrival (drive + per-type turnout) so they
    match `projected_rt_stats`. Coverage uses the canonical thresholds from
    `coverage_thresholds_min` minus the appropriate per-type turnout — same as
    `objectives.coverage`.
    """
    if isinstance(results, pd.DataFrame):
        results = {int(row["num_stations"]):
                   {"selected_indices": list(row["selected_indices"])}
                   for _, row in results.iterrows()}

    t_ems = config.get("turnout_time_ems_min", 0.0)
    t_fire = config.get("turnout_time_fire_other_min", 0.0)
    ems_drive_t = config["ems_drive_time_threshold_min"] - t_ems
    fire_drive_t = config["fire_drive_time_threshold_min"] - t_fire
    other_drive_t = config["other_drive_time_threshold_min"] - t_fire
    zone_list = sorted(set(z for z in demand_zones if z is not None))

    rows = []
    for k in sorted(results.keys()):
        r = results[k]
        sel_times = adjusted_tt_matrix[:, r["selected_indices"]]
        min_times = sel_times.min(axis=1)
        for z in zone_list:
            mask = np.array([zz == z for zz in demand_zones])
            if mask.sum() == 0:
                continue
            tts = min_times[mask]
            wts_ems = type_weights["ems"][mask]
            wts_fire = type_weights["fire"][mask]
            wts_other = type_weights["other"][mask]
            virt = _virtual_incident_rts(tts, wts_ems, wts_fire, wts_other, t_ems, t_fire)
            if len(virt) == 0:
                avg = p75 = p90 = float("nan")
            else:
                avg = float(virt.mean())
                p75 = float(np.percentile(virt, 75))
                p90 = float(np.percentile(virt, 90))
            rows.append({
                "# of Stations": k,
                "zone": z,
                "weighted_avg_min": avg,
                "p75_min": p75,
                "p90_min": p90,
                "ems_cov_pct": _coverage_pct(tts, wts_ems, ems_drive_t),
                "fire_cov_pct": _coverage_pct(tts, wts_fire, fire_drive_t),
                "other_cov_pct": _coverage_pct(tts, wts_other, other_drive_t),
            })
    return pd.DataFrame(rows)


def export_zone_tables_xlsx(zone_rt_df: pd.DataFrame, ks, path,
                            stations_df: pd.DataFrame | None = None,
                            comparison_df: pd.DataFrame | None = None) -> Path:
    """Write one sheet per station count to `path`.

    Optional front sheets (written in this order before the per-count sheets):
    'Stations' then 'Historic vs Projected'.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        if stations_df is not None:
            stations_df.to_excel(xw, sheet_name="Stations")
        if comparison_df is not None:
            comparison_df.to_excel(xw, sheet_name="Historic vs Projected", index=False)
        for k in ks:
            sheet = (zone_rt_df[zone_rt_df["# of Stations"] == k]
                     .drop(columns="# of Stations").set_index("zone"))
            sheet.to_excel(xw, sheet_name=f"{k} Stations")
    return path


def export_stations_xlsx(stations_df: pd.DataFrame, path,
                         comparison_df: pd.DataFrame | None = None) -> Path:
    """xlsx with a 'Stations' sheet and (optionally) a 'Historic vs Projected' sheet."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        stations_df.to_excel(xw, sheet_name="Stations")
        if comparison_df is not None:
            comparison_df.to_excel(xw, sheet_name="Historic vs Projected", index=False)
    return path


def station_locations_table(results, existing_stations: dict,
                            ks: list[int] | None = None,
                            proximity_km: float = 1.0) -> pd.DataFrame:
    """One row per k, columns Station 1..N showing existing label or 'lat, lon'.

    A selected coord within `proximity_km` straight-line km of any existing station
    is labeled with that station's name (nearest wins); otherwise the cell shows
    lat/lon formatted to 6 decimals.

    Accepts either:
    - dict of {k: result_dict} (balanced/variance) where result_dict has 'selected_coords'
    - DataFrame with 'num_stations' and 'selected_coords' columns (coverage sweeps)

    Within each row, existing-station reuses come first (in `existing_stations` dict
    order, broken by which station they snap to); new sites follow, sorted by (lat, lon).
    """
    if isinstance(results, pd.DataFrame):
        coords_by_k = {int(row["num_stations"]): list(row["selected_coords"])
                       for _, row in results.iterrows()}
    else:
        coords_by_k = {int(k): list(r["selected_coords"]) for k, r in results.items()}

    if ks is None:
        ks = sorted(coords_by_k.keys())

    existing_list = [(i, s["label"], tuple(s["coords"]))
                     for i, s in enumerate(existing_stations.values())]

    def snap(coord):
        """Returns (priority, label) if within threshold, else (None, None)."""
        best = None
        for i, label, ecoord in existing_list:
            d = _haversine_km(coord, ecoord)
            if d <= proximity_km and (best is None or d < best[2]):
                best = (i, label, d)
        if best is None:
            return None, None
        return best[0], best[1]

    max_k = max(ks)
    columns = [f"Station {i + 1}" for i in range(max_k)]

    rows = []
    for k in ks:
        coords = coords_by_k.get(k, [])

        def sort_key(c):
            prio, _ = snap(c)
            if prio is not None:
                return (0, prio)
            return (1, c[0], c[1])

        ordered = sorted(coords, key=sort_key)
        cells = []
        for c in ordered:
            _, label = snap(c)
            if label is not None:
                cells.append(label)
            else:
                cells.append(f"{c[0]:.6f}, {c[1]:.6f}")
        cells.extend([""] * (max_k - len(cells)))
        rows.append(cells)

    df = pd.DataFrame(rows, columns=columns, index=ks)
    df.index.name = "# of Stations"
    return df


def locked_vs_unconstrained_table(sweep_df: pd.DataFrame, unc_sweep: pd.DataFrame,
                                  locked_bal_results: dict, unc_bal_results: dict,
                                  ks=(3, 4, 5, 6)) -> pd.DataFrame:
    """Side-by-side comparison of coverage-max + balanced, locked vs unconstrained."""
    rows = []
    for k in ks:
        locked_cov = sweep_df[sweep_df["num_stations"] == k].iloc[0]
        unc_cov = unc_sweep[unc_sweep["num_stations"] == k].iloc[0]
        locked_bal = locked_bal_results.get(k)
        unc_bal = unc_bal_results.get(k)
        rows.append({
            "k": k,
            "cov_locked_long%":  locked_cov["score_long_coverage"] * 100,
            "cov_locked_short%": locked_cov["score_short_coverage"] * 100,
            "cov_locked_rt":     locked_cov["score_avg_response_time"],
            "cov_unc_long%":     unc_cov["score_long_coverage"] * 100,
            "cov_unc_short%":    unc_cov["score_short_coverage"] * 100,
            "cov_unc_rt":        unc_cov["score_avg_response_time"],
            "bal_locked_long%":  locked_bal["scores"]["long_coverage"] * 100 if locked_bal else float("nan"),
            "bal_locked_short%": locked_bal["scores"]["short_coverage"] * 100 if locked_bal else float("nan"),
            "bal_locked_rt":     locked_bal["scores"]["avg_response_time"] if locked_bal else float("nan"),
            "bal_unc_long%":     unc_bal["scores"]["long_coverage"] * 100 if unc_bal else float("nan"),
            "bal_unc_short%":    unc_bal["scores"]["short_coverage"] * 100 if unc_bal else float("nan"),
            "bal_unc_rt":        unc_bal["scores"]["avg_response_time"] if unc_bal else float("nan"),
        })
    return pd.DataFrame(rows).set_index("k")


def select_recommended_k(sweep_df: pd.DataFrame, config: dict) -> dict:
    """Pick k via composite long+short marginal-gain threshold.

    Returns {'recommended_k', 'marginal': DataFrame of per-step deltas,
    'composite_weights': (w_long, w_short)}.
    """
    sweep = sweep_df.sort_values("num_stations").reset_index(drop=True)
    ks = sweep["num_stations"].tolist()
    long_scores = sweep["score_long_coverage"].tolist()
    short_scores = sweep["score_short_coverage"].tolist()
    threshold = config["recommendation_marginal_gain_threshold"]

    obj_weights = {o["name"]: o["weight"] for o in config["objectives"]}
    w_long = obj_weights.get("long_coverage", 0.40)
    w_short = obj_weights.get("short_coverage", 0.20)
    w_sum = w_long + w_short

    marginal_rows = []
    for i in range(1, len(ks)):
        k = ks[i]
        d_long = long_scores[i] - long_scores[i - 1]
        d_short = short_scores[i] - short_scores[i - 1]
        composite = (w_long * d_long + w_short * d_short) / w_sum
        marginal_rows.append({
            "from_k": ks[i - 1],
            "to_k": k,
            "d_long": d_long,
            "d_short": d_short,
            "composite": composite,
            "above_threshold": composite >= threshold,
        })

    recommended = ks[0]
    for row in marginal_rows:
        if row["composite"] >= threshold:
            recommended = row["to_k"]

    return {
        "recommended_k": recommended,
        "marginal": pd.DataFrame(marginal_rows),
        "composite_weights": (w_long / w_sum, w_short / w_sum),
        "threshold": threshold,
    }


def historic_rt_stats(incidents: pd.DataFrame, config: dict) -> pd.DataFrame:
    """Per-zone historic dispatch-to-arrival stats (full window: drive + turnout).

    Reconstructs the full dispatch-to-arrival window as
    `first_unit_travel_time_min + turnout_time_sec / 60`. The ETL produced
    `first_unit_travel_time_min` by subtracting an estimated `turnout_time_sec` from
    `(arrival - dispatch)`, so adding it back recovers the raw timestamp diff.

    One row per zone in `config['zone_coverage_floors']` order, plus an 'Overall' row.
    Incidents with NaN RT/turnout or zones outside the 6 official districts are excluded.
    """
    zones = list(config["zone_coverage_floors"].keys())
    df_pre = incidents[incidents["zone"].isin(zones)].copy()
    df = df_pre.dropna(subset=["first_unit_travel_time_min", "turnout_time_sec"]).copy()
    df["_full_rt_min"] = df["first_unit_travel_time_min"] + df["turnout_time_sec"] / 60.0
    df = df[df["_full_rt_min"] > 0]

    ems_t   = config["ems_drive_time_threshold_min"]
    fire_t  = config["fire_drive_time_threshold_min"]
    other_t = config["other_drive_time_threshold_min"]

    def _row_for(sub: pd.DataFrame, n_total: int) -> dict:
        arr = sub["_full_rt_min"].values
        ems   = sub[sub["is_ems"]]["_full_rt_min"].values
        fire  = sub[sub["is_fire"]]["_full_rt_min"].values
        other = sub[~sub["is_ems"] & ~sub["is_fire"]]["_full_rt_min"].values

        def _pct(a, threshold):
            return float((a <= threshold).mean() * 100) if len(a) else float("nan")

        if len(arr) == 0:
            return {"n_incidents": 0, "n_total": int(n_total),
                    "mean_min": float("nan"),
                    "p50_min": float("nan"), "p75_min": float("nan"),
                    "p90_min": float("nan"),
                    "ems_cov_pct": float("nan"), "fire_cov_pct": float("nan"),
                    "other_cov_pct": float("nan")}
        return {
            "n_incidents": int(len(arr)),
            "n_total": int(n_total),
            "mean_min": float(arr.mean()),
            "p50_min": float(np.percentile(arr, 50)),
            "p75_min": float(np.percentile(arr, 75)),
            "p90_min": float(np.percentile(arr, 90)),
            "ems_cov_pct":   _pct(ems,   ems_t),
            "fire_cov_pct":  _pct(fire,  fire_t),
            "other_cov_pct": _pct(other, other_t),
        }

    rows = []
    for z in zones:
        n_total_z = int((df_pre["zone"] == z).sum())
        rows.append({"zone": z, **_row_for(df[df["zone"] == z], n_total_z)})
    rows.append({"zone": "Overall", **_row_for(df, len(df_pre))})
    return pd.DataFrame(rows).set_index("zone")


def _virtual_incident_rts(drive_times: np.ndarray, w_ems: np.ndarray, w_fire: np.ndarray,
                          w_other: np.ndarray, t_ems: float, t_fire: float) -> np.ndarray:
    """Flat array of per-virtual-incident full RTs (drive + type-specific turnout)."""
    return np.concatenate([
        np.repeat(drive_times + t_ems, w_ems.astype(int)),
        np.repeat(drive_times + t_fire, w_fire.astype(int)),
        np.repeat(drive_times + t_fire, w_other.astype(int)),
    ])


def _coverage_pct(drive: np.ndarray, weights: np.ndarray, threshold: float) -> float:
    """Weighted fraction (as percent) of demand-nodes reached within `threshold` minutes drive."""
    total = float(weights.sum())
    if total <= 0:
        return float("nan")
    return float(np.dot((drive <= threshold).astype(float), weights) / total) * 100.0


def projected_rt_stats(results, adjusted_tt_matrix: np.ndarray, demand_zones: list,
                       type_weights: dict, config: dict) -> pd.DataFrame:
    """Per-(# of Stations, zone) projected full RT stats + per-type coverage %.

    Accepts either {k: result_dict} or a DataFrame with 'num_stations' + 'selected_indices'.
    Full RT = drive_time + turnout (turnout per incident type from config).
    Coverage uses the canonical thresholds from coverage_thresholds_min minus the
    appropriate per-type turnout.
    """
    if isinstance(results, pd.DataFrame):
        sel_by_k = {int(row["num_stations"]): list(row["selected_indices"])
                    for _, row in results.iterrows()}
    else:
        sel_by_k = {int(k): list(r["selected_indices"]) for k, r in results.items()}

    zones = list(config["zone_coverage_floors"].keys())
    t_ems = config.get("turnout_time_ems_min", 0.0)
    t_fire = config.get("turnout_time_fire_other_min", 0.0)
    ems_drive_t = config["ems_drive_time_threshold_min"] - t_ems
    fire_drive_t = config["fire_drive_time_threshold_min"] - t_fire
    other_drive_t = config["other_drive_time_threshold_min"] - t_fire
    dz = np.array(demand_zones)

    def _row(k, zone, drive_slice, w_ems, w_fire, w_other):
        virt = _virtual_incident_rts(drive_slice, w_ems, w_fire, w_other, t_ems, t_fire)
        if len(virt) == 0:
            return {"# of Stations": k, "zone": zone, "n_incidents": 0,
                    "mean_min": float("nan"), "p50_min": float("nan"),
                    "p75_min": float("nan"), "p90_min": float("nan"),
                    "ems_cov_pct": float("nan"), "fire_cov_pct": float("nan"),
                    "other_cov_pct": float("nan")}
        return {
            "# of Stations": k, "zone": zone, "n_incidents": int(len(virt)),
            "mean_min": float(virt.mean()),
            "p50_min": float(np.percentile(virt, 50)),
            "p75_min": float(np.percentile(virt, 75)),
            "p90_min": float(np.percentile(virt, 90)),
            "ems_cov_pct": _coverage_pct(drive_slice, w_ems, ems_drive_t),
            "fire_cov_pct": _coverage_pct(drive_slice, w_fire, fire_drive_t),
            "other_cov_pct": _coverage_pct(drive_slice, w_other, other_drive_t),
        }

    rows = []
    for k in sorted(sel_by_k.keys()):
        sel = sel_by_k[k]
        if not sel:
            continue
        drive = adjusted_tt_matrix[:, sel].min(axis=1)

        for z in zones:
            mask = dz == z
            rows.append(_row(k, z, drive[mask], type_weights["ems"][mask],
                             type_weights["fire"][mask], type_weights["other"][mask]))

        rows.append(_row(k, "Overall", drive, type_weights["ems"],
                         type_weights["fire"], type_weights["other"]))
    return pd.DataFrame(rows)


def historic_vs_projected_table(historic_df: pd.DataFrame,
                                projected_df: pd.DataFrame) -> pd.DataFrame:
    """Side-by-side per-(# of Stations, zone) historic vs projected stats with delta columns."""
    hist = historic_df.reset_index().rename(columns={
        "n_incidents": "n_hist", "n_total": "n_total_hist",
        "mean_min": "hist_mean",
        "p50_min": "hist_p50", "p75_min": "hist_p75", "p90_min": "hist_p90",
        "ems_cov_pct": "hist_ems_cov_pct",
        "fire_cov_pct": "hist_fire_cov_pct",
        "other_cov_pct": "hist_other_cov_pct",
    })
    proj = projected_df.rename(columns={
        "n_incidents": "n_virt", "mean_min": "proj_mean",
        "p50_min": "proj_p50", "p75_min": "proj_p75", "p90_min": "proj_p90",
        "ems_cov_pct": "proj_ems_cov_pct",
        "fire_cov_pct": "proj_fire_cov_pct",
        "other_cov_pct": "proj_other_cov_pct",
    })
    merged = proj.merge(hist, on="zone", how="left")
    merged["delta_mean"] = merged["proj_mean"] - merged["hist_mean"]
    merged["delta_p90"] = merged["proj_p90"] - merged["hist_p90"]
    cols = ["# of Stations", "zone",
            "n_hist", "n_total_hist", "hist_mean", "hist_p50", "hist_p75", "hist_p90",
            "n_virt", "proj_mean", "proj_p50", "proj_p75", "proj_p90",
            "delta_mean", "delta_p90",
            "hist_ems_cov_pct", "hist_fire_cov_pct", "hist_other_cov_pct",
            "proj_ems_cov_pct", "proj_fire_cov_pct", "proj_other_cov_pct"]
    return merged[cols]
