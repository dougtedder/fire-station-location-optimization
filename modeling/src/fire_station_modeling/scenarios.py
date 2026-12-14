import itertools
import numpy as np
import pandas as pd
from joblib import Parallel, delayed
from .optimizer import solve, solve_unified, solve_balanced, solve_response_time_variance


def _solve_one(k, travel_times_full, incident_weights, incident_types,
               candidate_coords, base_config, locked, zone_labels,
               type_weights=None, solver="coverage"):
    config = {**base_config, "num_stations": k}
    fn = solve_unified if solver == "unified" else solve
    return k, fn(travel_times_full, incident_weights, incident_types,
                 candidate_coords, config, locked, zone_labels, type_weights=type_weights)


def k_sweep(
    travel_times_full: np.ndarray,
    incident_weights: np.ndarray,
    incident_types: np.ndarray,
    candidate_coords: list[tuple[float, float]],
    base_config: dict,
    locked_indices: list[int] | None = None,
    k_range: range = range(1, 7),
    zone_labels: list[str | None] | None = None,
    type_weights: dict | None = None,
    solver: str = "coverage",
) -> pd.DataFrame:
    """Run optimizer for each k (number of stations) and collect results.

    Builds the full trade-off curve from k=1 (primary station only) to k=6 (all stations).

    Args:
        travel_times_full: (N, C) drive-time matrix.
        incident_weights: (N,) incident weights.
        incident_types: (N,) bool array — True = EMS.
        candidate_coords: list of (lat, lon) candidate locations.
        base_config: scenario config dict.
        locked_indices: candidate indices that must always be selected.
        k_range: values of k to evaluate.

    Returns:
        DataFrame with one row per k and objective scores.
    """
    locked = locked_indices or []
    valid_ks = [k for k in k_range if k >= len(locked)]
    n_jobs = base_config.get("n_jobs_k_sweep", 1)

    results = Parallel(n_jobs=n_jobs, prefer="processes", verbose=10)(
        delayed(_solve_one)(k, travel_times_full, incident_weights, incident_types,
                            candidate_coords, base_config, locked, zone_labels,
                            type_weights, solver)
        for k in valid_ks
    )

    records = []
    for k, result in sorted(results, key=lambda r: r[0]):
        row = {"num_stations": k, "status": result["status"]}
        row.update({f"score_{name}": val for name, val in result["scores"].items()})
        row["selected_coords"] = result["selected_coords"]
        row["selected_indices"] = result["selected_indices"]
        records.append(row)

    return pd.DataFrame(records)


def pareto_sweep(
    travel_times_full: np.ndarray,
    incident_weights: np.ndarray,
    incident_types: np.ndarray,
    candidate_coords: list[tuple[float, float]],
    base_config: dict,
    locked_indices: list[int] | None = None,
    steps: int = 4,
    zone_labels: list[str | None] | None = None,
    type_weights: dict | None = None,
) -> pd.DataFrame:
    """Sweep objective weights and collect Pareto-optimal results for a fixed k.

    Args:
        travel_times_full: (N, C) drive-time matrix.
        incident_weights: (N,) incident weights.
        incident_types: (N,) bool array — True = EMS.
        candidate_coords: list of (lat, lon) candidate locations.
        base_config: scenario config dict — num_stations is used as-is.
        locked_indices: candidate indices that must always be selected.
        steps: weight grid increments per objective (coarser = faster).

    Returns:
        DataFrame with one row per weight combination and objective scores.
    """
    obj_names = [o["name"] for o in base_config["objectives"]]
    increments = np.linspace(0, 1, steps + 1)
    combos = [
        c for c in itertools.product(increments, repeat=len(obj_names))
        if abs(sum(c) - 1.0) < 1e-9
    ]

    n_jobs = base_config.get("n_jobs_pareto", 1)

    def _run(weights):
        config = {
            **base_config,
            "objectives": [
                {**o, "weight": float(w)}
                for o, w in zip(base_config["objectives"], weights)
            ],
        }
        result = solve(travel_times_full, incident_weights, incident_types,
                       candidate_coords, config, locked_indices, zone_labels, type_weights=type_weights)
        row = {f"w_{name}": w for name, w in zip(obj_names, weights)}
        row.update({f"score_{name}": val for name, val in result["scores"].items()})
        row["objective_value"] = result["objective_value"]
        row["status"] = result["status"]
        row["selected_coords"] = str(result["selected_coords"])
        return row

    records = Parallel(n_jobs=n_jobs, prefer="processes")(
        delayed(_run)(weights) for weights in combos
    )
    return pd.DataFrame(records)


def proximity_analysis(
    optimal_coords: list[tuple[float, float]],
    existing_stations: dict,
    travel_times_opt_to_existing: np.ndarray,
    threshold_min: float,
) -> pd.DataFrame:
    """Identify existing stations within drive-time threshold of each optimal location.

    Args:
        optimal_coords: list of (lat, lon) for optimal station locations.
        existing_stations: EXISTING_STATIONS dict from config.
        travel_times_opt_to_existing: (O, E) matrix — drive-time from each optimal
            location to each existing station.
        threshold_min: drive-time threshold to call a station "close enough".

    Returns:
        DataFrame with one row per optimal location, listing nearby existing stations.
    """
    existing_labels = [v["label"] for v in existing_stations.values()]
    records = []
    for o_idx, coord in enumerate(optimal_coords):
        nearby = [
            existing_labels[e_idx]
            for e_idx in range(len(existing_labels))
            if travel_times_opt_to_existing[o_idx, e_idx] <= threshold_min
        ]
        records.append({
            "optimal_lat": coord[0],
            "optimal_lon": coord[1],
            "nearby_existing_stations": ", ".join(nearby) if nearby else "none",
            "recommendation": "keep existing" if nearby else "new site needed",
        })
    return pd.DataFrame(records)


def balanced_sweep(
    travel_times_full: np.ndarray,
    incident_weights: np.ndarray,
    incident_types: np.ndarray,
    candidate_coords: list[tuple[float, float]],
    base_config: dict,
    locked_indices: list[int] | None = None,
    k_values=(3, 4, 5, 6),
    zone_labels: list[str | None] | None = None,
    type_weights: dict | None = None,
    node_weights: np.ndarray | None = None,
    dispersion_mode: str = "coverage",
    min_pair_distance_km: float = 0.0,
    n_jobs: int | None = None,
) -> dict:
    """Parallel `solve_balanced` over k_values; returns {k: result}."""
    locked = locked_indices or []
    ks = list(k_values)
    workers = n_jobs if n_jobs is not None else len(ks)

    results = Parallel(n_jobs=workers, prefer="processes", verbose=1)(
        delayed(solve_balanced)(
            travel_times_full, incident_weights, incident_types,
            candidate_coords, k, locked, base_config, type_weights,
            zone_labels, node_weights, dispersion_mode, min_pair_distance_km,
        )
        for k in ks
    )
    return dict(zip(ks, results))


def variance_sweep(
    travel_times_full: np.ndarray,
    candidate_coords: list[tuple[float, float]],
    locked_indices: list[int] | None = None,
    k_values=(3, 4, 5, 6),
    config: dict | None = None,
    incident_weights: np.ndarray | None = None,
    incident_types: np.ndarray | None = None,
    type_weights: dict | None = None,
    min_pair_distance_km: float = 0.0,
    n_starts: int = 10,
    max_iter: int = 100,
    random_state: int = 42,
    n_jobs: int | None = None,
) -> dict:
    """Parallel `solve_response_time_variance` over k_values; returns {k: result}.

    Each k uses random_state + k so different k's get independent random starts
    while remaining deterministic given the base seed.
    """
    locked = locked_indices or []
    ks = list(k_values)
    workers = n_jobs if n_jobs is not None else len(ks)

    results = Parallel(n_jobs=workers, prefer="processes", verbose=1)(
        delayed(solve_response_time_variance)(
            travel_times_full, candidate_coords, k, locked, config,
            incident_weights, incident_types, type_weights,
            min_pair_distance_km, n_starts, max_iter, random_state + k,
        )
        for k in ks
    )
    return dict(zip(ks, results))
