"""Stepwise modeling-pipeline orchestration.

Composes the ``fire_station_modeling`` library into named phases that the CLI
chains via :func:`run_full_analysis` and the ``station_optimization``
notebook calls section-by-section.

Pipeline functions:
- Take/return plain Python objects + dataclasses defined in this module.
- Do not call ``display(...)`` or other Jupyter-only constructs.
- Print one-line progress markers to stdout (so CLI re-runs aren't silent),
  but leave rich tabular output to the notebook.
- Write outputs via the existing library functions' ``save_path`` parameters.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from . import plotting, reporting, validation
from .config import DEFAULT_CONFIG, EXISTING_STATIONS, RESULTS_DIR
from .data_loader import (
    aggregate_demand_nodes,
    classify_incidents,
    load_incidents,
)
from .experience_modifier import (
    apply_modifier,
    build_modifier_table,
    build_validation_df,
    lookup_modifier,
)
from .geometry import compute_voronoi_areas
from .isochrones import (
    candidate_grid,
    load_or_compute_drive_time_matrix,
    load_place_polygon,
    load_road_network,
)
from .objectives import (
    avg_response_time,
    ems_coverage,
    fire_coverage,
    long_coverage,
    other_coverage,
    short_coverage,
)
from .optimizer import solve
from .scenarios import k_sweep, variance_sweep


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class PipelineInputs:
    """Demand-node-level inputs derived from raw dispatch incidents."""
    incidents: pd.DataFrame
    raw_incident_coords: list
    raw_incident_weights: np.ndarray
    demand_coords: list
    demand_weights: np.ndarray
    demand_types: np.ndarray
    demand_zones: list
    type_weights: dict


@dataclass
class CandidateSet:
    """Candidate sites + supporting geometry."""
    G: Any
    polygon: Any
    existing_coords: list
    existing_labels: list
    existing_indices: list
    grid_coords: list
    all_candidates: list
    locked_indices: list
    demand_node_areas: np.ndarray


@dataclass
class CalibratedMatrix:
    """Drive-time matrix calibrated by the experience modifier."""
    raw_tt: np.ndarray
    adjusted_tt: np.ndarray
    mod_table: pd.DataFrame
    scenario: tuple
    modifier: dict


@dataclass
class CoverageSweep:
    """Output of ``run_locked_sweep`` / ``run_unconstrained_sweep``."""
    sweep_df: pd.DataFrame
    stations_df: pd.DataFrame
    zone_rt_df: pd.DataFrame
    proj_stats: pd.DataFrame
    comparison_df: pd.DataFrame
    recommended_k: int
    rec_info: dict
    xlsx_path: Path
    csv_path: Path
    map_paths: list = field(default_factory=list)
    selected_results: dict = field(default_factory=dict)


@dataclass
class BalancedSweep:
    """Output of ``run_balanced_locked_sweep`` / ``run_balanced_unconstrained_sweep``."""
    results: dict
    summary_df: pd.DataFrame
    stations_df: pd.DataFrame
    zone_rt_df: pd.DataFrame
    proj_stats: pd.DataFrame
    comparison_df: pd.DataFrame
    xlsx_path: Path
    map_paths: list = field(default_factory=list)


# Default modifier scenario used when the caller doesn't override.
DEFAULT_SCENARIO = ("winter", "weekday", "morning_rush")

# Default sweep ranges.
COVERAGE_LOCKED_KS = (1, 3, 4, 5, 6)
COVERAGE_UNCONSTRAINED_KS = (3, 4)
BALANCED_KS = (3, 4, 5, 6)
DEFAULT_SOLVER = "unified"

# Variance-sweep tuning (matches notebook).
VARIANCE_MIN_PAIR_KM = 3
VARIANCE_N_STARTS = 20
VARIANCE_MAX_ITER = 100


# ---------------------------------------------------------------------------
# Phase 1 — load + classify incidents
# ---------------------------------------------------------------------------

def load_inputs(config: dict = DEFAULT_CONFIG) -> PipelineInputs:
    """Load incidents, classify, and aggregate to demand nodes."""
    incidents = load_incidents(True)
    incidents = classify_incidents(incidents)

    raw_incident_coords = list(
        zip(incidents["dispatch_latitude"], incidents["dispatch_longitude"])
    )
    raw_incident_weights = np.ones(len(raw_incident_coords))

    demand_coords, demand_weights, demand_types, demand_zones, type_weights = (
        aggregate_demand_nodes(incidents, n_clusters=config["n_demand_clusters"])
    )
    demand_coords = [tuple(c) for c in demand_coords]

    print(
        f"Loaded {len(incidents):,} incidents -> "
        f"{len(demand_coords)} demand nodes"
    )
    return PipelineInputs(
        incidents=incidents,
        raw_incident_coords=raw_incident_coords,
        raw_incident_weights=raw_incident_weights,
        demand_coords=demand_coords,
        demand_weights=demand_weights,
        demand_types=demand_types,
        demand_zones=demand_zones,
        type_weights=type_weights,
    )


# ---------------------------------------------------------------------------
# Phase 2 — historic baseline + zone summary
# ---------------------------------------------------------------------------

def compute_historic_stats(
    inputs: PipelineInputs,
    config: dict = DEFAULT_CONFIG,
    *,
    save: bool = True,
) -> pd.DataFrame:
    """Per-district historic dispatch-to-arrival statistics + optional xlsx."""
    historic_stats = reporting.historic_rt_stats(inputs.incidents, config)
    if save:
        path = RESULTS_DIR / "tables" / "historic_response_times.xlsx"
        path.parent.mkdir(parents=True, exist_ok=True)
        historic_stats.to_excel(path, sheet_name="Historic")
        print(f"Saved historic baseline: {path}")
    return historic_stats


def compute_zone_summary(
    inputs: PipelineInputs,
    *,
    save: bool = True,
) -> dict:
    """Zone-level demand summary table + bar chart + map.

    Returns a dict with ``summary_df``, ``chart_fig``, ``map`` (folium).
    """
    summary_df = plotting.zone_demand_summary(inputs.incidents)
    chart_save = (
        RESULTS_DIR / "figures" / "demand_by_zone.png" if save else None
    )
    chart_fig = plotting.demand_by_zone_chart(summary_df, save_path=chart_save)
    map_save = (
        RESULTS_DIR / "figures" / "demand_by_zone_map.html" if save else None
    )
    zones_map = plotting.demand_by_zone_map(
        inputs.demand_coords, inputs.demand_weights, inputs.demand_zones,
        EXISTING_STATIONS, save_path=map_save,
    )
    return {"summary_df": summary_df, "chart_fig": chart_fig, "map": zones_map}


# ---------------------------------------------------------------------------
# Phase 3 — candidate sites + Voronoi areas
# ---------------------------------------------------------------------------

def build_candidates(
    inputs: PipelineInputs,
    config: dict = DEFAULT_CONFIG,
    *,
    save_overview: bool = True,
) -> CandidateSet:
    """Build candidate-site grid, drop near-existing duplicates, compute Voronoi areas."""
    G = load_road_network(buffer_dist_m=5000)
    polygon = load_place_polygon()

    station_keys = list(EXISTING_STATIONS.keys())
    existing_coords = [EXISTING_STATIONS[k]["coords"] for k in station_keys]
    existing_labels = [EXISTING_STATIONS[k]["label"] for k in station_keys]
    existing_indices = list(range(len(existing_coords)))

    grid_coords = candidate_grid(
        G,
        spacing_m=config["candidate_grid_spacing_m"],
        place_polygon=polygon,
    )

    def _is_duplicate(coord, existing, tol=0.001):
        return any(
            abs(coord[0] - e[0]) < tol and abs(coord[1] - e[1]) < tol
            for e in existing
        )

    grid_coords = [c for c in grid_coords if not _is_duplicate(c, existing_coords)]
    all_candidates = existing_coords + grid_coords

    locked_indices = [
        station_keys.index(k) for k in config["locked_station_keys"]
    ]

    demand_node_areas = compute_voronoi_areas(inputs.demand_coords, polygon)

    print(
        f"Candidates: {len(existing_coords)} existing + "
        f"{len(grid_coords)} grid = {len(all_candidates)} total"
    )

    if save_overview:
        plotting.candidates_overview_chart(
            inputs.demand_coords, inputs.demand_weights,
            grid_coords, existing_coords, existing_labels, all_candidates,
            save_path=RESULTS_DIR / "figures" / "candidates_vs_demand.png",
        )
        plotting.candidates_overview_map(
            inputs.demand_coords, inputs.demand_weights,
            grid_coords, EXISTING_STATIONS,
            save_path=RESULTS_DIR / "figures" / "candidates_vs_demand_map.html",
        )

    return CandidateSet(
        G=G,
        polygon=polygon,
        existing_coords=existing_coords,
        existing_labels=existing_labels,
        existing_indices=existing_indices,
        grid_coords=grid_coords,
        all_candidates=all_candidates,
        locked_indices=locked_indices,
        demand_node_areas=demand_node_areas,
    )


# ---------------------------------------------------------------------------
# Phase 4 — drive-time matrix + experience modifier
# ---------------------------------------------------------------------------

def build_travel_time_matrix(
    inputs: PipelineInputs,
    candidates: CandidateSet,
    config: dict = DEFAULT_CONFIG,
    *,
    use_cache: bool = True,
    scenario: tuple = DEFAULT_SCENARIO,
) -> CalibratedMatrix:
    """Compute (or load cached) drive-time matrix + apply experience modifier.

    The cached matrix lives in ``Results/`` as ``travel_time_matrix.npy``
    and ``candidate_coords.npy``. When the cache is valid the candidate list
    is replaced with the cached one (for byte-exact reuse downstream).
    """
    tt_matrix, effective_candidates = load_or_compute_drive_time_matrix(
        candidates.G, inputs.demand_coords, candidates.all_candidates,
        cache_dir=RESULTS_DIR,
        n_jobs=config["n_jobs_matrix"],
        force_recompute=not use_cache,
    )
    candidates.all_candidates = effective_candidates

    mod_table = build_modifier_table(
        incidents=inputs.incidents,
        tt_matrix=tt_matrix,
        demand_coords=inputs.demand_coords,
        candidate_coords=candidates.all_candidates,
        existing_stations=EXISTING_STATIONS,
        config=config,
    )

    mod_path = RESULTS_DIR / "experience_modifiers.xlsx"
    mod_table.round(3).to_excel(mod_path)
    mod_table.to_pickle(RESULTS_DIR / "mod_table.pkl")

    season, day_type, time_bucket = scenario
    modifier = lookup_modifier(mod_table, season, day_type, time_bucket)
    adjusted_tt = apply_modifier(
        tt_matrix, modifier, zone_labels=inputs.demand_zones, config=config,
    )

    print(
        f"Travel-time matrix: median raw {np.median(tt_matrix):.2f} min -> "
        f"adjusted {np.median(adjusted_tt):.2f} min "
        f"({season}/{day_type}/{time_bucket})"
    )
    return CalibratedMatrix(
        raw_tt=tt_matrix,
        adjusted_tt=adjusted_tt,
        mod_table=mod_table,
        scenario=scenario,
        modifier=modifier,
    )


# ---------------------------------------------------------------------------
# Phase 5 — validation (pre/post calibration)
# ---------------------------------------------------------------------------

def compute_validation(
    inputs: PipelineInputs,
    candidates: CandidateSet,
    matrix: CalibratedMatrix,
    config: dict = DEFAULT_CONFIG,
    *,
    save: bool = True,
) -> dict:
    """Pre/post calibration validation tables + figures."""
    val_df = build_validation_df(
        incidents=inputs.incidents,
        tt_matrix=matrix.raw_tt,
        demand_coords=inputs.demand_coords,
        candidate_coords=candidates.all_candidates,
        existing_stations=EXISTING_STATIONS,
        config=config,
    )

    val_df_adj = validation.apply_calibration(val_df, matrix.mod_table)

    if save:
        figs_dir = RESULTS_DIR / "figures"
        validation.precalibration_chart(
            val_df, matrix.mod_table,
            save_path=figs_dir / "drive_time_validation.png",
        )
        plt.close("all")
        validation.postcalibration_chart(
            val_df_adj,
            save_path=figs_dir / "drive_time_validation_post.png",
        )
        plt.close("all")
        validation.precalibration_kde(
            val_df, save_path=figs_dir / "drive_time_kde_pre.png",
        )
        plt.close("all")
        validation.postcalibration_kde(
            val_df_adj, save_path=figs_dir / "drive_time_kde_post.png",
        )
        plt.close("all")

    return {"val_df": val_df, "val_df_adj": val_df_adj}


# ---------------------------------------------------------------------------
# Phase 6 — baseline score for the existing 6 stations
# ---------------------------------------------------------------------------

def compute_baseline(
    inputs: PipelineInputs,
    candidates: CandidateSet,
    matrix: CalibratedMatrix,
    config: dict = DEFAULT_CONFIG,
) -> dict:
    """Coverage / response-time scores when all 6 existing stations are selected."""
    baseline_times = matrix.adjusted_tt[:, candidates.existing_indices]
    return {
        "long_coverage": long_coverage(
            inputs.demand_weights, baseline_times, config,
        ),
        "short_coverage": short_coverage(
            inputs.demand_weights, baseline_times, config,
        ),
        "ems_coverage": ems_coverage(
            inputs.demand_weights, baseline_times, config,
            inputs.demand_types, inputs.type_weights,
        ),
        "fire_coverage": fire_coverage(
            inputs.demand_weights, baseline_times, config,
            inputs.demand_types, inputs.type_weights,
        ),
        "other_coverage": other_coverage(
            inputs.demand_weights, baseline_times, config,
            inputs.demand_types, inputs.type_weights,
        ),
        "avg_response_time": avg_response_time(
            inputs.demand_weights, baseline_times, config,
        ),
    }


# ---------------------------------------------------------------------------
# Phase 7 — coverage k-sweeps (locked + unconstrained)
# ---------------------------------------------------------------------------

def _run_coverage_sweep(
    *,
    label: str,
    inputs: PipelineInputs,
    candidates: CandidateSet,
    matrix: CalibratedMatrix,
    historic_stats: pd.DataFrame,
    locked_indices: list,
    k_range: range,
    xlsx_ks: tuple,
    xlsx_name: str,
    csv_name: str,
    config: dict,
    map_prefix: str,
    map_ks: tuple | None,
    sweep_chart_path: Path | None,
    sweep_chart_title: str,
    baseline: dict | None,
) -> CoverageSweep:
    sweep_df = k_sweep(
        travel_times_full=matrix.adjusted_tt,
        incident_weights=inputs.demand_weights,
        incident_types=inputs.demand_types,
        candidate_coords=candidates.all_candidates,
        base_config=config,
        locked_indices=locked_indices,
        k_range=k_range,
        zone_labels=inputs.demand_zones,
        type_weights=inputs.type_weights,
        solver=DEFAULT_SOLVER,
    )

    csv_path = RESULTS_DIR / csv_name
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    sweep_df.to_csv(csv_path, index=False)

    stations_df = reporting.station_locations_table(sweep_df, EXISTING_STATIONS)
    zone_rt_df = reporting.per_zone_response_time_stats(
        sweep_df, matrix.adjusted_tt, inputs.demand_weights,
        inputs.demand_zones, inputs.type_weights, config,
    )
    proj_stats = reporting.projected_rt_stats(
        sweep_df, matrix.adjusted_tt, inputs.demand_zones,
        inputs.type_weights, config,
    )
    comparison_df = reporting.historic_vs_projected_table(historic_stats, proj_stats)

    xlsx_path = RESULTS_DIR / "tables" / xlsx_name
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    reporting.export_zone_tables_xlsx(
        zone_rt_df, list(xlsx_ks), xlsx_path,
        stations_df=stations_df, comparison_df=comparison_df,
    )

    rec_info = reporting.select_recommended_k(sweep_df, config)
    recommended_k = rec_info["recommended_k"]

    if sweep_chart_path is not None:
        plotting.k_sweep_chart(
            sweep_df, matrix.adjusted_tt, inputs.type_weights, config,
            baseline=baseline, title=sweep_chart_title,
            save_path=sweep_chart_path,
        )
        plt.close("all")

    selected_results: dict = {}
    map_paths: list[Path] = []
    if map_ks is not None:
        # Always solve k=3 and k=recommended (dedup if same)
        ks_to_solve = sorted({3, recommended_k})
        for k in ks_to_solve:
            cfg = {**config, "num_stations": k}
            result = solve(
                matrix.adjusted_tt, inputs.demand_weights, inputs.demand_types,
                candidates.all_candidates, cfg, locked_indices,
                zone_labels=inputs.demand_zones, type_weights=inputs.type_weights,
            )
            selected_results[k] = result
            title = (
                f"{k} stations ({label})"
            )
            map_path = (
                RESULTS_DIR / "figures" / f"{map_prefix}_{k}_stations.html"
            )
            plotting.station_map(
                result, title, EXISTING_STATIONS, inputs.raw_incident_coords,
                config, G=candidates.G, modifier=matrix.modifier,
                clip_polygon=candidates.polygon, save_path=map_path,
            )
            map_paths.append(map_path)

    print(
        f"Coverage {label} sweep: recommended k={recommended_k} -> {xlsx_path.name}"
    )

    return CoverageSweep(
        sweep_df=sweep_df,
        stations_df=stations_df,
        zone_rt_df=zone_rt_df,
        proj_stats=proj_stats,
        comparison_df=comparison_df,
        recommended_k=recommended_k,
        rec_info=rec_info,
        xlsx_path=xlsx_path,
        csv_path=csv_path,
        map_paths=map_paths,
        selected_results=selected_results,
    )


def run_locked_sweep(
    inputs: PipelineInputs,
    candidates: CandidateSet,
    matrix: CalibratedMatrix,
    historic_stats: pd.DataFrame,
    *,
    baseline: dict | None = None,
    config: dict = DEFAULT_CONFIG,
) -> CoverageSweep:
    """Coverage k-sweep with primary station locked, k=1..6."""
    return _run_coverage_sweep(
        label="locked Central",
        inputs=inputs, candidates=candidates, matrix=matrix,
        historic_stats=historic_stats,
        locked_indices=candidates.locked_indices,
        k_range=range(1, 7),
        xlsx_ks=COVERAGE_LOCKED_KS,
        xlsx_name="coverage_locked_central.xlsx",
        csv_name="k_sweep.csv",
        config=config,
        map_prefix="coverage_locked_central",
        map_ks=(3,),  # k=3 + recommended_k auto-added
        sweep_chart_path=RESULTS_DIR / "figures" / "k_sweep.png",
        sweep_chart_title=(
            "Coverage and response time vs number of stations\n"
            "(dotted lines = 6-station baseline)"
        ),
        baseline=baseline,
    )


def run_unconstrained_sweep(
    inputs: PipelineInputs,
    candidates: CandidateSet,
    matrix: CalibratedMatrix,
    historic_stats: pd.DataFrame,
    *,
    config: dict = DEFAULT_CONFIG,
) -> CoverageSweep:
    """Coverage k-sweep with no station pre-selected, k=1..6."""
    return _run_coverage_sweep(
        label="unconstrained",
        inputs=inputs, candidates=candidates, matrix=matrix,
        historic_stats=historic_stats,
        locked_indices=[],
        k_range=range(1, 7),
        xlsx_ks=COVERAGE_UNCONSTRAINED_KS,
        xlsx_name="coverage_unconstrained.xlsx",
        csv_name="k_sweep_unconstrained.csv",
        config=config,
        map_prefix="coverage_unconstrained",
        map_ks=(3,),
        sweep_chart_path=RESULTS_DIR / "figures" / "k_sweep_unconstrained.png",
        sweep_chart_title=(
            "Unconstrained — coverage and response time vs k\n"
            "(no station pre-selected)"
        ),
        baseline=None,
    )


# ---------------------------------------------------------------------------
# Phase 8 — balanced (variance) sweeps (locked + unconstrained)
# ---------------------------------------------------------------------------

def _run_balanced_sweep(
    *,
    label: str,
    inputs: PipelineInputs,
    candidates: CandidateSet,
    matrix: CalibratedMatrix,
    historic_stats: pd.DataFrame,
    locked_indices: list,
    k_values: tuple,
    xlsx_name: str,
    config: dict,
    map_prefix: str,
) -> BalancedSweep:
    results = variance_sweep(
        matrix.adjusted_tt, candidates.all_candidates,
        locked_indices=locked_indices, k_values=k_values, config=config,
        incident_weights=inputs.demand_weights,
        incident_types=inputs.demand_types, type_weights=inputs.type_weights,
        min_pair_distance_km=VARIANCE_MIN_PAIR_KM,
        n_starts=VARIANCE_N_STARTS, max_iter=VARIANCE_MAX_ITER,
    )

    summary_df = reporting.balanced_summary(
        results, matrix.adjusted_tt, inputs.demand_weights,
    )
    stations_df = reporting.station_locations_table(results, EXISTING_STATIONS)
    zone_rt_df = reporting.per_zone_response_time_stats(
        results, matrix.adjusted_tt, inputs.demand_weights,
        inputs.demand_zones, inputs.type_weights, config,
    )
    proj_stats = reporting.projected_rt_stats(
        results, matrix.adjusted_tt, inputs.demand_zones,
        inputs.type_weights, config,
    )
    comparison_df = reporting.historic_vs_projected_table(historic_stats, proj_stats)

    xlsx_path = RESULTS_DIR / "tables" / xlsx_name
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)
    reporting.export_zone_tables_xlsx(
        zone_rt_df, list(k_values), xlsx_path,
        stations_df=stations_df, comparison_df=comparison_df,
    )

    map_paths: list[Path] = []
    for k, result in results.items():
        title = f"{k} stations balanced ({label})"
        map_path = (
            RESULTS_DIR / "figures" / f"{map_prefix}_{k}_stations.html"
        )
        plotting.station_map(
            result, title, EXISTING_STATIONS, inputs.raw_incident_coords,
            config, G=candidates.G, modifier=matrix.modifier,
            clip_polygon=candidates.polygon, save_path=map_path,
        )
        map_paths.append(map_path)

    print(f"Balanced {label} sweep complete -> {xlsx_path.name}")

    return BalancedSweep(
        results=results,
        summary_df=summary_df,
        stations_df=stations_df,
        zone_rt_df=zone_rt_df,
        proj_stats=proj_stats,
        comparison_df=comparison_df,
        xlsx_path=xlsx_path,
        map_paths=map_paths,
    )


def run_balanced_locked_sweep(
    inputs: PipelineInputs,
    candidates: CandidateSet,
    matrix: CalibratedMatrix,
    historic_stats: pd.DataFrame,
    *,
    config: dict = DEFAULT_CONFIG,
) -> BalancedSweep:
    """Balanced (variance-minimizing) sweep with Central locked, k=3..6."""
    return _run_balanced_sweep(
        label="locked Central",
        inputs=inputs, candidates=candidates, matrix=matrix,
        historic_stats=historic_stats,
        locked_indices=candidates.locked_indices,
        k_values=BALANCED_KS,
        xlsx_name="balanced_zone_response_times_locked_central.xlsx",
        config=config,
        map_prefix="balanced_zone_response_times_locked_central",
    )


def run_balanced_unconstrained_sweep(
    inputs: PipelineInputs,
    candidates: CandidateSet,
    matrix: CalibratedMatrix,
    historic_stats: pd.DataFrame,
    *,
    config: dict = DEFAULT_CONFIG,
) -> BalancedSweep:
    """Balanced sweep with no station pre-selected, k=3..6."""
    return _run_balanced_sweep(
        label="unconstrained",
        inputs=inputs, candidates=candidates, matrix=matrix,
        historic_stats=historic_stats,
        locked_indices=[],
        k_values=BALANCED_KS,
        xlsx_name="balanced_zone_response_times_unconstrained.xlsx",
        config=config,
        map_prefix="balanced_zone_response_times_unconstrained",
    )


# ---------------------------------------------------------------------------
# Phase 9 — one-shot orchestrator (used by CLI)
# ---------------------------------------------------------------------------

def run_full_analysis(
    config: dict = DEFAULT_CONFIG,
    *,
    use_cache: bool = True,
) -> dict:
    """Run every phase end-to-end and write all the shipped outputs.

    Returns a dict with the major intermediate artifacts (inputs, candidates,
    calibrated matrix, sweep results) for callers that want them; the CLI
    discards the return value.
    """
    print("=" * 60)
    print("Fire Station Location Optimizer -- full modeling run")
    print("=" * 60)

    inputs = load_inputs(config)
    historic_stats = compute_historic_stats(inputs, config)
    compute_zone_summary(inputs)
    candidates = build_candidates(inputs, config)
    matrix = build_travel_time_matrix(
        inputs, candidates, config, use_cache=use_cache,
    )
    compute_validation(inputs, candidates, matrix, config)
    baseline = compute_baseline(inputs, candidates, matrix, config)

    locked = run_locked_sweep(
        inputs, candidates, matrix, historic_stats,
        baseline=baseline, config=config,
    )
    unc = run_unconstrained_sweep(
        inputs, candidates, matrix, historic_stats, config=config,
    )
    bal_locked = run_balanced_locked_sweep(
        inputs, candidates, matrix, historic_stats, config=config,
    )
    bal_unc = run_balanced_unconstrained_sweep(
        inputs, candidates, matrix, historic_stats, config=config,
    )

    print("=" * 60)
    print("Full modeling run complete.")
    print("=" * 60)
    return {
        "inputs": inputs,
        "candidates": candidates,
        "matrix": matrix,
        "historic_stats": historic_stats,
        "baseline": baseline,
        "coverage_locked": locked,
        "coverage_unconstrained": unc,
        "balanced_locked": bal_locked,
        "balanced_unconstrained": bal_unc,
    }
