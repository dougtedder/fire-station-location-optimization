import numpy as np
import pulp
from .objectives import REGISTRY


def solve(
    travel_times_full: np.ndarray,
    incident_weights: np.ndarray,
    incident_types: np.ndarray,
    candidate_coords: list[tuple[float, float]],
    config: dict,
    locked_indices: list[int] | None = None,
    zone_labels: list[str | None] | None = None,
    type_weights: dict | None = None,
) -> dict:
    """Select optimal station locations using weighted multi-objective optimization.

    Solves a two-tier maximal-coverage / p-median hybrid via PuLP. Coverage tiers
    are driven by coverage_thresholds_min[0] (short) and coverage_thresholds_min[1]
    (long) from config. The objective is a weighted sum of normalized LP terms.

    Args:
        travel_times_full: (N, C) drive-time matrix in minutes.
        incident_weights: (N,) incident weights.
        incident_types: (N,) string array "ems"/"fire"/"other".
        candidate_coords: list of (lat, lon) for each candidate site.
        config: scenario config dict.
        locked_indices: candidate indices that must always be selected.

    Returns:
        dict with selected_indices, selected_coords, scores, objective_value, status.
    """
    N, C = travel_times_full.shape
    k = config["num_stations"]
    locked = locked_indices or []

    turnout_ems   = config.get("turnout_time_ems_min",   0.0)
    turnout_other = config.get("turnout_time_fire_other_min", 0.0)
    thresholds    = config["coverage_thresholds_min"]
    long_thresh   = thresholds[1] - turnout_ems    # broader zone (e.g. 8 − 1 = 7 min)
    short_thresh  = thresholds[0] - turnout_other  # tighter zone (e.g. 4 − 1.33 ≈ 2.67 min)

    prob = pulp.LpProblem("station_location", pulp.LpMinimize)
    x = [pulp.LpVariable(f"x_{c}", cat="Binary") for c in range(C)]

    for idx in locked:
        prob += x[idx] == 1
    prob += pulp.lpSum(x) == k

    weights = {o["name"]: o["weight"] for o in config["objectives"]}

    # Response time auxiliary variables — big-M linearization of min travel time per demand node.
    # t[i] = min drive-time to any selected station.
    # Constraint: t[i] >= TT[i,c] - M*(1-x[c])
    #   x[c]=1 (selected):  t[i] >= TT[i,c]        — binding lower bound
    #   x[c]=0 (not selected): t[i] >= TT[i,c]-M   — non-binding (M >= max TT by construction)
    # Minimizing t[i] in the objective then drives t[i] -> min over selected c of TT[i,c].
    # TT_RT caps inf values at M so the non-selected constraint is always trivially satisfied
    # (inf - M would create an infinite lower bound and make the LP infeasible).
    M = 120.0
    rt_weight = weights.get("avg_response_time", 0.0)
    TT_RT = np.where(np.isfinite(travel_times_full), travel_times_full, M)
    t = [pulp.LpVariable(f"t_{i}", lowBound=0) for i in range(N)]
    _RT_NEIGHBORS = max(k * 5, 20)
    for i in range(N):
        for c in np.argsort(TT_RT[i])[:_RT_NEIGHBORS]:
            prob += t[i] >= TT_RT[i, c] - M * (1 - x[c])
    # Divide by M to normalize rt_term to [0, 1] — without this, avg drive-time in minutes
    # (~5–10) dwarfs coverage fractions (~0.4–0.8) and the RT term dominates the objective.
    rt_term = pulp.lpSum(incident_weights[i] * t[i] for i in range(N)) / (float(incident_weights.sum()) * M)

    # Long-zone coverage term — all N demand nodes within long_thresh minutes.
    # OR semantics: cov=1 if ANY station within the threshold is selected.
    long_weight = weights.get("long_coverage", 0.0)
    if long_weight > 0:
        long_cov = {i: pulp.LpVariable(f"lcov_{i}", cat="Binary") for i in range(N)}
        for i in range(N):
            covering = [c for c in range(C) if travel_times_full[i, c] <= long_thresh]
            if covering:
                prob += long_cov[i] <= pulp.lpSum(x[c] for c in covering)
            else:
                prob += long_cov[i] == 0
        long_norm = float(incident_weights.sum())
        long_term = pulp.lpSum(incident_weights[i] * long_cov[i] for i in range(N)) / long_norm
    else:
        long_term, long_weight = 0, 0.0

    # Short-zone coverage term — all N demand nodes within short_thresh minutes.
    short_weight = weights.get("short_coverage", 0.0)
    if short_weight > 0:
        short_cov = {i: pulp.LpVariable(f"scov_{i}", cat="Binary") for i in range(N)}
        for i in range(N):
            covering = [c for c in range(C) if travel_times_full[i, c] <= short_thresh]
            if covering:
                prob += short_cov[i] <= pulp.lpSum(x[c] for c in covering)
            else:
                prob += short_cov[i] == 0
        short_norm = float(incident_weights.sum())
        short_term = pulp.lpSum(incident_weights[i] * short_cov[i] for i in range(N)) / short_norm
    else:
        short_term, short_weight = 0, 0.0

    # Cost is constant for fixed k — excluded from LP, computed post-hoc only

    # Combine: negate coverage terms (maximize → minimize negative)
    prob += rt_weight * rt_term - long_weight * long_term - short_weight * short_term

    # Zone coverage floor constraints — hard lower bounds per district.
    # Uses long_thresh as the coverage standard for zone floors.
    zone_floors = config.get("zone_coverage_floors", {})
    if zone_floors and zone_labels is not None:
        from collections import defaultdict
        zone_node_map: dict[str, list[int]] = defaultdict(list)
        for i, z in enumerate(zone_labels):
            if z is not None and z in zone_floors:
                zone_node_map[z].append(i)

        for zone, floor in zone_floors.items():
            indices = zone_node_map.get(zone, [])
            if not indices:
                continue
            zone_safe = zone.replace("-", "_").replace(" ", "_")
            zone_cov_vars = {}
            for i in indices:
                covering = [c for c in range(C) if travel_times_full[i, c] <= long_thresh]
                if covering:
                    v = pulp.LpVariable(f"zcov_{zone_safe}_{i}", cat="Binary")
                    # OR semantics: covered if ANY station within threshold is selected
                    prob += v <= pulp.lpSum(x[c] for c in covering)
                    zone_cov_vars[i] = v
            # Denominator is only reachable nodes — unreachable nodes can never be covered
            # regardless of station count, so including them would make floors impossible.
            reachable_weight = float(sum(incident_weights[i] for i in zone_cov_vars))
            if reachable_weight == 0:
                continue
            covered_sum = pulp.lpSum(
                incident_weights[i] * zone_cov_vars[i]
                for i in zone_cov_vars
            )
            prob += covered_sum >= floor * reachable_weight, f"zone_floor_{zone_safe}"

    prob.solve(pulp.PULP_CBC_CMD(msg=0))

    selected = [c for c in range(C) if pulp.value(x[c]) > 0.5]
    sel_times = travel_times_full[:, selected]

    scores = {
        obj["name"]: REGISTRY[obj["name"]](incident_weights, sel_times, config, incident_types, type_weights)
        for obj in config["objectives"]
    }

    return {
        "selected_indices": selected,
        "selected_coords": [candidate_coords[c] for c in selected],
        "scores": scores,
        "objective_value": pulp.value(prob.objective),
        "status": pulp.LpStatus[prob.status],
    }


def solve_unified(
    travel_times_full: np.ndarray,
    incident_weights: np.ndarray,
    incident_types: np.ndarray,
    candidate_coords: list[tuple[float, float]],
    config: dict,
    locked_indices: list[int] | None = None,
    zone_labels: list[str | None] | None = None,
    type_weights: dict | None = None,
) -> dict:
    """Select optimal stations using a single incident-weighted coverage term.

    Unlike solve(), which has separate short and long coverage LP terms, this
    function uses one unified coverage term over all N demand nodes evaluated
    against long_thresh. The combined LP weight equals the sum of long_coverage
    and short_coverage weights from config.

    This maximizes total incident-weighted long-zone coverage without requiring
    manual weight balancing between tiers. Post-hoc scores still report both
    coverage tiers and per-type breakdowns separately.
    """
    N, C = travel_times_full.shape
    k = config["num_stations"]
    locked = locked_indices or []

    turnout_ems = config.get("turnout_time_ems_min", 0.0)
    long_thresh = config["coverage_thresholds_min"][1] - turnout_ems

    prob = pulp.LpProblem("station_location_unified", pulp.LpMinimize)
    x = [pulp.LpVariable(f"x_{c}", cat="Binary") for c in range(C)]
    for idx in locked:
        prob += x[idx] == 1
    prob += pulp.lpSum(x) == k

    weights = {o["name"]: o["weight"] for o in config["objectives"]}

    # RT term — sparse big-M, identical logic to solve()
    M = 120.0
    rt_weight = weights.get("avg_response_time", 0.0)
    TT_RT = np.where(np.isfinite(travel_times_full), travel_times_full, M)
    t = [pulp.LpVariable(f"t_{i}", lowBound=0) for i in range(N)]
    _RT_NEIGHBORS = max(k * 5, 20)
    for i in range(N):
        for c in np.argsort(TT_RT[i])[:_RT_NEIGHBORS]:
            prob += t[i] >= TT_RT[i, c] - M * (1 - x[c])
    rt_term = pulp.lpSum(incident_weights[i] * t[i] for i in range(N)) / (float(incident_weights.sum()) * M)

    # Unified coverage term — all N demand nodes evaluated against long_thresh.
    # short_thresh coverage is captured post-hoc; unified LP focuses on the broader tier.
    cov_weight = weights.get("long_coverage", 0.0) + weights.get("short_coverage", 0.0)
    cov = {i: pulp.LpVariable(f"cov_{i}", cat="Binary") for i in range(N)}
    for i in range(N):
        covering = [c for c in range(C) if travel_times_full[i, c] <= long_thresh]
        if covering:
            prob += cov[i] <= pulp.lpSum(x[c] for c in covering)
        else:
            prob += cov[i] == 0
    cov_term = pulp.lpSum(incident_weights[i] * cov[i] for i in range(N)) / float(incident_weights.sum())

    prob += rt_weight * rt_term - cov_weight * cov_term

    # Zone coverage floor constraints — uses long_thresh as the coverage standard
    zone_floors = config.get("zone_coverage_floors", {})
    if zone_floors and zone_labels is not None:
        from collections import defaultdict
        zone_node_map: dict[str, list[int]] = defaultdict(list)
        for i, z in enumerate(zone_labels):
            if z is not None and z in zone_floors:
                zone_node_map[z].append(i)
        for zone, floor in zone_floors.items():
            indices = zone_node_map.get(zone, [])
            if not indices:
                continue
            zone_safe = zone.replace("-", "_").replace(" ", "_")
            zone_cov_vars = {}
            for i in indices:
                covering = [c for c in range(C) if travel_times_full[i, c] <= long_thresh]
                if covering:
                    v = pulp.LpVariable(f"zcov_{zone_safe}_{i}", cat="Binary")
                    prob += v <= pulp.lpSum(x[c] for c in covering)
                    zone_cov_vars[i] = v
            reachable_weight = float(sum(incident_weights[i] for i in zone_cov_vars))
            if reachable_weight == 0:
                continue
            covered_sum = pulp.lpSum(incident_weights[i] * zone_cov_vars[i] for i in zone_cov_vars)
            prob += covered_sum >= floor * reachable_weight, f"zone_floor_{zone_safe}"

    prob.solve(pulp.PULP_CBC_CMD(msg=0))

    selected = [c for c in range(C) if pulp.value(x[c]) > 0.5]
    sel_times = travel_times_full[:, selected]

    scores = {
        obj["name"]: REGISTRY[obj["name"]](incident_weights, sel_times, config, incident_types, type_weights)
        for obj in config["objectives"]
    }

    return {
        "selected_indices": selected,
        "selected_coords": [candidate_coords[c] for c in selected],
        "scores": scores,
        "objective_value": pulp.value(prob.objective),
        "status": pulp.LpStatus[prob.status],
    }


def solve_balanced(
    travel_times_full: np.ndarray,
    incident_weights: np.ndarray,
    incident_types: np.ndarray,
    candidate_coords: list[tuple[float, float]],
    k: int,
    locked_indices: list[int] | None = None,
    config: dict | None = None,
    type_weights: dict | None = None,
    zone_labels: list[str | None] | None = None,
    node_weights: np.ndarray | None = None,
    dispersion_mode: str = "coverage",   # "coverage", "mean", or "minimax"
    min_pair_distance_km: float = 0.0,   # 0 disables the spread constraint
) -> dict:
    """Select k stations to equalise drive times across the service area (p-center / minimax).

    Uses binary search on z (the minimax drive time) rather than a single large
    MIP. Each binary-search step asks: "can k stations cover every reachable
    demand node within z minutes?" — a pure feasibility LP with only C binary
    x[c] variables (no y[i,c] assignment vars). CBC solves each step in <1 s.

    After ~15 iterations the optimal z* is known to within 0.5 min. A final
    tiebreaker LP (same C binary + N continuous t[i] vars) then minimises
    weighted average drive time among solutions with z ≤ z*_opt + 0.5 min,
    ensuring the returned layout is as balanced as possible without sacrificing
    the minimax objective.

    Demand nodes whose best possible drive time exceeds UNREACHABLE_MIN (15 min)
    are excluded from the coverage requirement — they cannot be helped by any k
    stations and would otherwise anchor z at an unreachable floor. They still
    appear in post-hoc scores so reporting is honest.
    """
    from .objectives import long_coverage, short_coverage, ems_coverage, fire_coverage, other_coverage, avg_response_time

    N, C = travel_times_full.shape
    locked = locked_indices or []
    cfg = config or {}

    TT_CAP = 200.0
    TT = np.where(np.isfinite(travel_times_full), travel_times_full, TT_CAP)

    UNREACHABLE_MIN = 15.0
    best_per_node = TT.min(axis=1)
    reachable = np.where(best_per_node <= UNREACHABLE_MIN)[0]

    # Pre-sort candidates by drive time per node for O(log C) covering-set lookup
    _sorted_idx = np.argsort(TT, axis=1)   # (N, C) indices sorted by TT ascending
    _sorted_tt  = np.sort(TT,  axis=1)     # (N, C) TT values in sorted order

    # Hard geometric constraint: forbid pairs of selected stations within
    # min_pair_distance_km of each other. Applied to both Phase 1 and Phase 2.
    disallowed_pairs: list[tuple[int, int]] = []
    if min_pair_distance_km > 0:
        cand_arr = np.asarray(candidate_coords, dtype=float)
        locked_set = set(locked)
        for i in range(C):
            for j in range(i + 1, C):
                dlat = cand_arr[i, 0] - cand_arr[j, 0]
                dlon = (cand_arr[i, 1] - cand_arr[j, 1]) * np.cos(
                    np.radians((cand_arr[i, 0] + cand_arr[j, 0]) / 2)
                )
                dist_km = np.sqrt(dlat * dlat + dlon * dlon) * 111.0
                if dist_km < min_pair_distance_km:
                    if i in locked_set and j in locked_set:
                        continue
                    disallowed_pairs.append((i, j))

    def _coverage_lp(z_thresh: float) -> tuple[bool, list[int]]:
        """Feasibility LP: can k stations cover all reachable nodes within z_thresh?"""
        prob = pulp.LpProblem("cover", pulp.LpMinimize)
        x = [pulp.LpVariable(f"x_{c}", cat="Binary") for c in range(C)]
        for idx in locked:
            prob += x[idx] == 1
        prob += pulp.lpSum(x) == k
        for c1, c2 in disallowed_pairs:
            prob += x[c1] + x[c2] <= 1
        prob += 0  # constant objective — pure feasibility

        for i in reachable:
            cutoff = int(np.searchsorted(_sorted_tt[i], z_thresh, side="right"))
            if cutoff == 0:
                return False, []  # no candidate within z_thresh for this node
            covering = _sorted_idx[i, :cutoff].tolist()
            prob += pulp.lpSum(x[c] for c in covering) >= 1

        solver = pulp.PULP_CBC_CMD(msg=0, timeLimit=30, gapRel=0.01)
        prob.solve(solver)
        if prob.status == 1:
            return True, [c for c in range(C) if (pulp.value(x[c]) or 0) > 0.5]
        return False, []

    # Verify the upper bound is feasible before starting the search
    z_lo = float(best_per_node[reachable].min()) if len(reachable) else 0.0
    z_hi = float(UNREACHABLE_MIN)
    feasible, best_selected = _coverage_lp(z_hi)
    if not feasible or not best_selected:
        print(f"[solve_balanced k={k}] z={z_hi} infeasible — returning empty result.")
        _nan = {
            "avg_response_time": float("nan"), "max_response_time": float("inf"),
            "std_response_time": float("nan"), "long_coverage": 0.0,
            "short_coverage": 0.0, "ems_coverage": 0.0, "fire_coverage": 0.0, "other_coverage": 0.0,
        }
        return {"selected_indices": [], "selected_coords": [], "scores": _nan,
                "objective_value": float("inf"), "status": "Infeasible"}

    # Binary search — converge to within 0.25 min of optimal z so the tiebreaker
    # in phase 2 cannot inherit much "z drift" slack.
    TOLERANCE = 0.25
    for _ in range(20):
        if z_hi - z_lo < TOLERANCE:
            break
        z_mid = (z_lo + z_hi) / 2
        feasible, sel = _coverage_lp(z_mid)
        if feasible and sel:
            z_hi = z_mid
            best_selected = sel
        else:
            z_lo = z_mid

    # Phase 2: lexicographic tiebreaker among layouts with z ≤ z_hi.
    #   2a) Minimise an area-weighted L1 dispersion across zones (see modes below).
    #   2b) Subject to dispersion ≤ d* + ε, minimise a zone-incident-weighted
    #       secondary objective — "protect the busier zone first" tiebreaker.
    #
    # Mode dispatch:
    #   "coverage" — binary cov[i,T] = "i within T min of any selected". Per-zone
    #                area-weighted coverage rate. Balance rates at two thresholds.
    #                No max-vs-min big-M ambiguity. Industry-standard metric.
    #   "mean"     — sparse y[i,c] assignment vars. t_tb[i] = TT to assigned (true
    #                min over selected). Balance area-weighted zone-mean drive times.
    NW = node_weights if node_weights is not None else np.ones(N, dtype=float)

    # Per-zone node grouping shared by both modes
    from collections import defaultdict
    _zn: dict[str, list[int]] = defaultdict(list)
    if zone_labels is not None:
        for i in reachable:
            z = zone_labels[i]
            if z is not None:
                _zn[z].append(i)
    active = [
        z for z, nodes in _zn.items()
        if float(sum(NW[i] for i in nodes)) > 0
    ]
    zone_incident_totals: dict = {
        z: float(sum(incident_weights[i] for i in _zn[z])) for z in active
    }

    # Variance mode: greedy 1-swap local search on the actual per-zone weighted
    # mean drive times. Skips the LP entirely because the relaxed assignment LP
    # produced phantom-variance values that didn't match the real layout's stats.
    if dispersion_mode == "variance":
        def _variance_of(sel: list[int]) -> float:
            if not sel:
                return float("inf")
            sel_times = travel_times_full[:, sel]
            with np.errstate(invalid="ignore"):
                min_t = np.where(
                    np.isfinite(sel_times), sel_times, np.inf
                ).min(axis=1)
            if not active:
                return 0.0
            zone_means = []
            for z in active:
                nodes = _zn[z]
                wts = incident_weights[nodes]
                tts = min_t[nodes]
                zone_means.append(float(np.average(tts, weights=wts)))
            za = np.asarray(zone_means)
            return float(np.sum((za - za.mean()) ** 2))

        def _feasible(sel_set: set) -> bool:
            sel = list(sel_set)
            sel_times = travel_times_full[:, sel]
            with np.errstate(invalid="ignore"):
                min_t = np.where(
                    np.isfinite(sel_times), sel_times, np.inf
                ).min(axis=1)
            if (min_t[reachable] > z_hi + 1e-6).any():
                return False
            for c1, c2 in disallowed_pairs:
                if c1 in sel_set and c2 in sel_set:
                    return False
            return True

        current = set(best_selected)
        ls_history: list[dict] = []
        if active and _feasible(current):
            best_var = _variance_of(list(current))
            locked_set = set(locked)
            for _it in range(100):
                best_swap_var = best_var
                best_swap = None
                for s in list(current):
                    if s in locked_set:
                        continue
                    for c in range(C):
                        if c in current or c in locked_set:
                            continue
                        candidate = (current - {s}) | {c}
                        if not _feasible(candidate):
                            continue
                        v = _variance_of(list(candidate))
                        if v < best_swap_var - 1e-9:
                            best_swap_var = v
                            best_swap = (s, c)
                if best_swap is None:
                    break
                s_out, c_in = best_swap
                current = (current - {s_out}) | {c_in}
                best_var = best_swap_var
                ls_history.append({
                    "iter": _it,
                    "swap_out": int(s_out),
                    "swap_in": int(c_in),
                    "variance": best_var,
                })
        else:
            best_var = _variance_of(list(current))

        selected = sorted(current)
        sel_times = travel_times_full[:, selected]
        _min_per_node = sel_times.min(axis=1)
        _finite = _min_per_node[np.isfinite(_min_per_node)]
        scores = {
            "avg_response_time": avg_response_time(
                incident_weights, sel_times, cfg, incident_types, type_weights
            ),
            "max_response_time": float(_finite.max()) if len(_finite) else float("inf"),
            "std_response_time": float(_finite.std()) if len(_finite) else float("nan"),
            "long_coverage":  long_coverage(incident_weights, sel_times, cfg, incident_types, type_weights),
            "short_coverage": short_coverage(incident_weights, sel_times, cfg, incident_types, type_weights),
            "ems_coverage":   ems_coverage(incident_weights, sel_times, cfg, incident_types, type_weights),
            "fire_coverage":  fire_coverage(incident_weights, sel_times, cfg, incident_types, type_weights),
            "other_coverage": other_coverage(incident_weights, sel_times, cfg, incident_types, type_weights),
        }
        diagnostics = {
            "dispersion_mode": "variance",
            "ls_iterations": len(ls_history),
            "ls_final_variance": best_var,
            "irls_iterations": len(ls_history),  # back-compat for notebook print
            "irls_final_sum_sq": best_var,        # back-compat for notebook print
            "n_active_zones": len(active),
            "n_selected_initial": len(best_selected),
            "n_fractional_x": 0,
            "used_phase1_fallback": False,
            "variance_strategy": "python_local_search",
        }
        if active:
            zone_means_dict = {
                z: float(np.average(_min_per_node[_zn[z]], weights=incident_weights[_zn[z]]))
                for z in active
            }
            diagnostics["zone_means"] = zone_means_dict
            _zm_arr = np.asarray(list(zone_means_dict.values()))
            _global_mean = float(_zm_arr.mean())
            diagnostics["irls_final_deviations"] = {
                z: float(zone_means_dict[z] - _global_mean) for z in zone_means_dict
            }
        return {
            "selected_indices": selected,
            "selected_coords":  [candidate_coords[c] for c in selected],
            "scores":           scores,
            "objective_value":  z_hi,
            "status":           "Optimal",
            "diagnostics":      diagnostics,
        }

    prob_tb = pulp.LpProblem("pcenter_tb", pulp.LpMinimize)
    x_tb = [pulp.LpVariable(f"x_{c}", cat="Binary") for c in range(C)]

    for idx in locked:
        prob_tb += x_tb[idx] == 1
    prob_tb += pulp.lpSum(x_tb) == k
    for c1, c2 in disallowed_pairs:
        prob_tb += x_tb[c1] + x_tb[c2] <= 1

    # Coverage feasibility (Phase 1's z_hi). Shared by both modes.
    for i in reachable:
        cutoff = int(np.searchsorted(_sorted_tt[i], z_hi, side="right"))
        covering = _sorted_idx[i, :cutoff].tolist()
        if covering:
            prob_tb += pulp.lpSum(x_tb[c] for c in covering) >= 1

    # Thresholds from config (post-turnout — same as solve())
    turnout_ems_cfg   = cfg.get("turnout_time_ems_min", 0.0)
    turnout_other_cfg = cfg.get("turnout_time_fire_other_min", 0.0)
    thresh_cfg = cfg.get("coverage_thresholds_min", [4.0, 8.0])
    long_thresh_cfg  = thresh_cfg[1] - turnout_ems_cfg
    short_thresh_cfg = thresh_cfg[0] - turnout_other_cfg

    dev_sum = None
    phase_2b_obj = None
    mode_diag: dict = {}        # mode-specific diagnostic payload
    mean_exprs: dict = {}       # used by "mean" mode
    cov: dict = {}              # used by "coverage" and "minimax" modes
    zone_rate: dict = {}        # used by "coverage" and "minimax" modes
    thresholds: list = []       # used by "coverage" and "minimax" modes
    M_gap: dict = {}            # used by "minimax" mode
    mean_exprs_mm: dict = {}    # used by "minimax_means" mode
    M_zone = None               # used by "minimax_means" mode

    def _zsafe(s: str) -> str:
        return s.replace("-", "_").replace(" ", "_")


    print(active)
    if dispersion_mode == "coverage" and active:
        thresholds = [short_thresh_cfg, long_thresh_cfg]
        cov = {}
        for T_idx, T in enumerate(thresholds):
            for i in reachable:
                v = pulp.LpVariable(f"cov_{i}_T{T_idx}", cat="Binary")
                cov[(i, T_idx)] = v
                covering = [c for c in range(C) if travel_times_full[i, c] <= T]
                if covering:
                    prob_tb += v <= pulp.lpSum(x_tb[c] for c in covering)
                    # Exact OR semantics: cov[i,T] = 1 whenever any covering c is selected.
                    # Without this lower bound, L1 dispersion minimises trivially by holding
                    # all cov vars at 0, falsifying the per-zone rates the LP optimises against.
                    for c in covering:
                        prob_tb += v >= x_tb[c]
                else:
                    prob_tb += v == 0

        zone_rate: dict = {}
        global_rate: dict = {}
        W_total = float(sum(NW[i] for i in reachable))
        for T_idx in range(len(thresholds)):
            global_rate[T_idx] = (
                pulp.lpSum(float(NW[i]) * cov[(i, T_idx)] for i in reachable) / W_total
            )
            for z in active:
                W_z = float(sum(NW[i] for i in _zn[z]))
                zone_rate[(z, T_idx)] = (
                    pulp.lpSum(float(NW[i]) * cov[(i, T_idx)] for i in _zn[z]) / W_z
                )

        dev_cov = {}
        for z in active:
            for T_idx in range(len(thresholds)):
                v = pulp.LpVariable(f"devcov_{_zsafe(z)}_T{T_idx}", lowBound=0)
                prob_tb += v >= zone_rate[(z, T_idx)] - global_rate[T_idx]
                prob_tb += v >= global_rate[T_idx] - zone_rate[(z, T_idx)]
                dev_cov[(z, T_idx)] = v
        dev_sum = pulp.lpSum(dev_cov.values())

        # Phase 2b: prefer covering high-incident zones at the long threshold
        T_long = len(thresholds) - 1
        phase_2b_obj = pulp.lpSum(
            zone_incident_totals[z] * (1 - zone_rate[(z, T_long)]) for z in active
        )
        mode_diag["coverage_thresholds_used"] = list(thresholds)

    elif dispersion_mode == "mean" and active:
        # Sparse assignment vars for nodes with at least one candidate within z_hi.
        # Closest-assignment is enforced via a small tertiary objective term
        # (assignment_cost below) rather than O(K²) explicit constraints, which
        # was making CBC's MIP-cut engine hang for hours on big k values.
        t_tb = [pulp.LpVariable(f"t_{i}", lowBound=0) for i in range(N)]
        y: dict = {}
        for i in reachable:
            nearby = [c for c in range(C) if travel_times_full[i, c] <= z_hi]
            if not nearby:
                nearby = [int(np.argmin(travel_times_full[i]))]
            for c in nearby:
                y[(i, c)] = pulp.LpVariable(f"y_{i}_{c}", lowBound=0, upBound=1)
            prob_tb += pulp.lpSum(y[(i, c)] for c in nearby) == 1
            for c in nearby:
                prob_tb += y[(i, c)] <= x_tb[c]
            prob_tb += t_tb[i] == pulp.lpSum(
                float(travel_times_full[i, c]) * y[(i, c)] for c in nearby
            )

        W_total = float(sum(NW[i] for i in reachable))
        global_mean_expr = (
            pulp.lpSum(float(NW[i]) * t_tb[i] for i in reachable) / W_total
        )
        dev = {}
        for z in active:
            W_z = float(sum(NW[i] for i in _zn[z]))
            mean_z_expr = (
                pulp.lpSum(float(NW[i]) * t_tb[i] for i in _zn[z]) / W_z
            )
            mean_exprs[z] = mean_z_expr
            v = pulp.LpVariable(f"dev_{_zsafe(z)}", lowBound=0)
            prob_tb += v >= mean_z_expr - global_mean_expr
            prob_tb += v >= global_mean_expr - mean_z_expr
            dev[z] = v
        dev_sum = pulp.lpSum(dev[z] for z in active)

        # Tertiary tie-breaker: tiny weight on total assignment cost, so the LP
        # naturally pulls y to the closest selected when the dispersion + zone-
        # weighted-mean objectives leave room.
        assignment_cost = pulp.lpSum(
            float(travel_times_full[i, c]) * y[(i, c)] for (i, c) in y
        )
        EPSILON_ASSIGN = 1e-4
        phase_2b_obj = (
            pulp.lpSum(zone_incident_totals[z] * mean_exprs[z] for z in active)
            + EPSILON_ASSIGN * assignment_cost
        )

    elif dispersion_mode == "minimax" and active:
        # Minimax over zones: minimise the worst zone's uncovered fraction at each
        # threshold, instead of L1 dispersion (which trivially equalises with all
        # zones equally bad). Pushes the LP to lift the worst zone first.
        thresholds = [short_thresh_cfg, long_thresh_cfg]
        for T_idx, T in enumerate(thresholds):
            for i in reachable:
                v = pulp.LpVariable(f"cov_{i}_T{T_idx}", cat="Binary")
                cov[(i, T_idx)] = v
                covering = [c for c in range(C) if travel_times_full[i, c] <= T]
                if covering:
                    prob_tb += v <= pulp.lpSum(x_tb[c] for c in covering)
                    # Exact OR semantics: cov[i,T] = 1 whenever any covering c is selected.
                    # Without this lower bound, L1 dispersion minimises trivially by holding
                    # all cov vars at 0, falsifying the per-zone rates the LP optimises against.
                    for c in covering:
                        prob_tb += v >= x_tb[c]
                else:
                    prob_tb += v == 0

        for T_idx in range(len(thresholds)):
            for z in active:
                W_z = float(sum(NW[i] for i in _zn[z]))
                zone_rate[(z, T_idx)] = (
                    pulp.lpSum(float(NW[i]) * cov[(i, T_idx)] for i in _zn[z]) / W_z
                )

        # Worst-gap aux var per threshold — bounds the worst zone's uncovered fraction.
        for T_idx in range(len(thresholds)):
            M_gap[T_idx] = pulp.LpVariable(f"M_gap_T{T_idx}", lowBound=0, upBound=1)
            for z in active:
                prob_tb += M_gap[T_idx] >= 1 - zone_rate[(z, T_idx)]

        dev_sum = pulp.lpSum(M_gap[T_idx] for T_idx in range(len(thresholds)))

        T_long = len(thresholds) - 1
        phase_2b_obj = pulp.lpSum(
            zone_incident_totals[z] * (1 - zone_rate[(z, T_long)]) for z in active
        )
        mode_diag["coverage_thresholds_used"] = list(thresholds)
        mode_diag["minimax_strategy"] = "worst_zone_uncovered_fraction"

    elif dispersion_mode == "minimax_means" and active:
        # Minimax over zones using *incident-weighted* zone-mean drive times.
        # Different from "minimax" mode (which minimaxes coverage gaps).
        # Matches the "worst district shouldn't be too bad" objective.
        t_tb = [pulp.LpVariable(f"t_{i}", lowBound=0) for i in range(N)]
        y: dict = {}
        for i in reachable:
            nearby = [c for c in range(C) if travel_times_full[i, c] <= z_hi]
            if not nearby:
                nearby = [int(np.argmin(travel_times_full[i]))]
            for c in nearby:
                y[(i, c)] = pulp.LpVariable(f"y_{i}_{c}", lowBound=0, upBound=1)
            prob_tb += pulp.lpSum(y[(i, c)] for c in nearby) == 1
            for c in nearby:
                prob_tb += y[(i, c)] <= x_tb[c]
            prob_tb += t_tb[i] == pulp.lpSum(
                float(travel_times_full[i, c]) * y[(i, c)] for c in nearby
            )

        for z in active:
            Wz = float(sum(incident_weights[i] for i in _zn[z]))
            mean_exprs_mm[z] = (
                pulp.lpSum(float(incident_weights[i]) * t_tb[i] for i in _zn[z]) / Wz
            )

        M_zone = pulp.LpVariable("M_zone_mean", lowBound=0)
        for z in active:
            prob_tb += M_zone >= mean_exprs_mm[z]

        assignment_cost_mm = pulp.lpSum(
            float(travel_times_full[i, c]) * y[(i, c)] for (i, c) in y
        )

        dev_sum = M_zone
        phase_2b_obj = (
            pulp.lpSum(float(incident_weights[i]) * t_tb[i] for i in range(N))
            / max(float(incident_weights.sum()), 1.0)
            + 1e-4 * assignment_cost_mm
        )
        mode_diag["minimax_means_strategy"] = "worst_incident_weighted_zone_mean"

    _tb_time_limit = 180 if dispersion_mode in ("mean", "minimax_means") else 120
    solver_tb = pulp.PULP_CBC_CMD(msg=0, timeLimit=_tb_time_limit, gapRel=0.02)

    # Phase 2a — minimise dispersion (or trivial fallback if no zones / unknown mode)
    if dev_sum is not None:
        prob_tb.setObjective(dev_sum)
    else:
        prob_tb.setObjective(0)
    prob_tb.solve(solver_tb)

    diagnostics: dict = {
        "dispersion_mode": dispersion_mode,
        "phase_2a_status": pulp.LpStatus.get(prob_tb.status, "?"),
        "phase_2a_dispersion": (pulp.value(dev_sum) or 0.0) if dev_sum is not None else None,
        "phase_2b_ran": False,
        "phase_2b_dispersion": None,
        "phase_2b_obj": None,
        "phase_2b_status": None,
        "dispersion_slack": 0.01,
        "n_active_zones": len(active),
        **mode_diag,
    }

    # Phase 2b — zone-incident-weighted secondary, subject to near-optimal dispersion.
    if (
        dispersion_mode != "variance"
        and dev_sum is not None
        and phase_2b_obj is not None
        and prob_tb.status == 1
    ):
        d_star = pulp.value(dev_sum) or 0.0
        DISPERSION_SLACK = 0.01
        prob_tb += dev_sum <= d_star + DISPERSION_SLACK, "dispersion_bound"
        prob_tb.setObjective(phase_2b_obj)
        prob_tb.solve(solver_tb)
        diagnostics["phase_2b_ran"] = True
        diagnostics["phase_2b_dispersion"] = pulp.value(dev_sum) or 0.0
        diagnostics["phase_2b_obj"] = pulp.value(prob_tb.objective)
        diagnostics["phase_2b_status"] = pulp.LpStatus.get(prob_tb.status, "?")

    # Capture per-zone diagnostic values after the final solve
    if dispersion_mode == "mean" and mean_exprs:
        diagnostics["zone_means"] = {
            z: float(pulp.value(mean_exprs[z]) or 0.0) for z in mean_exprs
        }
    elif dispersion_mode in ("coverage", "minimax") and active:
        diagnostics["coverage_rates_by_zone_T"] = {
            f"{z}|T{T_idx}": float(pulp.value(zone_rate[(z, T_idx)]) or 0.0)
            for z in active for T_idx in range(len(thresholds))
        }
        if dispersion_mode == "minimax":
            diagnostics["worst_gap_by_T"] = {
                f"T{T_idx}": float(pulp.value(M_gap[T_idx]) or 0.0)
                for T_idx in range(len(thresholds))
            }
    elif dispersion_mode == "minimax_means" and mean_exprs_mm:
        diagnostics["zone_means"] = {
            z: float(pulp.value(mean_exprs_mm[z]) or 0.0) for z in mean_exprs_mm
        }
        diagnostics["worst_zone_mean"] = (
            float(pulp.value(M_zone) or 0.0) if M_zone is not None else None
        )

    selected_initial = [c for c in range(C) if (pulp.value(x_tb[c]) or 0) > 0.5]
    n_fractional = sum(
        1 for c in range(C)
        if 0.01 < (pulp.value(x_tb[c]) or 0) < 0.99
    )
    used_phase1_fallback = (len(selected_initial) != k or n_fractional > 0)
    if used_phase1_fallback:
        print(
            f"[solve_balanced k={k} mode={dispersion_mode}] "
            f"LP returned {len(selected_initial)} integer-selected + {n_fractional} fractional x. "
            f"Falling back to Phase-1 best_selected ({len(best_selected)} stations)."
        )
        selected = best_selected
    else:
        selected = selected_initial
    diagnostics["n_selected_initial"] = len(selected_initial)
    diagnostics["n_fractional_x"] = n_fractional
    diagnostics["used_phase1_fallback"] = used_phase1_fallback

    if not selected:
        print(f"[solve_balanced k={k}] No solution from either phase; returning empty result.")
        _nan = {
            "avg_response_time": float("nan"), "max_response_time": float("inf"),
            "std_response_time": float("nan"), "long_coverage": 0.0,
            "short_coverage": 0.0, "ems_coverage": 0.0, "fire_coverage": 0.0, "other_coverage": 0.0,
        }
        return {"selected_indices": [], "selected_coords": [], "scores": _nan,
                "objective_value": float("inf"), "status": "Infeasible"}

    sel_times = travel_times_full[:, selected]
    _min_per_node = sel_times.min(axis=1)
    _finite = _min_per_node[np.isfinite(_min_per_node)]

    scores = {
        "avg_response_time": avg_response_time(incident_weights, sel_times, cfg, incident_types, type_weights),
        "max_response_time": float(_finite.max()) if len(_finite) else float("inf"),
        "std_response_time": float(_finite.std()) if len(_finite) else float("nan"),
        "long_coverage":     long_coverage(incident_weights, sel_times, cfg, incident_types, type_weights),
        "short_coverage":    short_coverage(incident_weights, sel_times, cfg, incident_types, type_weights),
        "ems_coverage":      ems_coverage(incident_weights, sel_times, cfg, incident_types, type_weights),
        "fire_coverage":     fire_coverage(incident_weights, sel_times, cfg, incident_types, type_weights),
        "other_coverage":    other_coverage(incident_weights, sel_times, cfg, incident_types, type_weights),
    }

    return {
        "selected_indices": selected,
        "selected_coords":  [candidate_coords[c] for c in selected],
        "scores":           scores,
        "objective_value":  z_hi,   # optimal minimax z* (to within 0.5 min)
        "status":           "Optimal",
        "diagnostics":      diagnostics,
    }


def solve_response_time_variance(
    travel_times_full: np.ndarray,
    candidate_coords: list[tuple[float, float]],
    k: int,
    locked_indices: list[int] | None = None,
    config: dict | None = None,
    incident_weights: np.ndarray | None = None,
    incident_types: np.ndarray | None = None,
    type_weights: dict | None = None,
    min_pair_distance_km: float = 0.0,
    n_starts: int = 10,
    max_iter: int = 100,
    random_state: int = 42,
) -> dict:
    """Select k stations to minimise the unweighted, node-level std dev of response times.

    Objective: minimise std dev of per-node response times
        t_i = min over selected c of TT[i, c]   (reachable nodes)
        t_i = best_ever[i] = min over all c     (unreachable nodes — frozen)

    All N nodes contribute equally to the std dev; incident counts are NOT used in the
    objective. Tiebreaker (lexicographic): among layouts with std dev within EPS of the
    best, prefer the one with the lowest unweighted mean of t.

    Strategy: multi-start greedy 1-swap local search. No MILP — variance is quadratic in
    a variable mean over a variable min-of-assignment, so we run a heuristic and accept
    local optima. Fully deterministic given `random_state`.

    Note on unreachable nodes: their contribution to t is a constant across layouts, but
    it still shifts the global mean and therefore changes the deviations of reachable
    nodes. The search mildly prefers layouts whose reachable times sit closer to the
    unreachable cohort's level. See diagnostics["unreachable_count"] for visibility.

    Args:
        travel_times_full: (N, C) drive-time matrix in minutes; +inf allowed.
        candidate_coords: list of (lat, lon) per candidate.
        k: number of stations to select.
        locked_indices: candidates that must be selected (e.g. existing stations).
        config: scenario config dict — used only for post-hoc score thresholds.
        incident_weights: (N,) incident weights — used only for post-hoc scoring.
            If None, post-hoc scores use uniform weights.
        incident_types: (N,) call-type array — used only for post-hoc scoring.
        type_weights: per-type weight dict — used only for post-hoc scoring.
        min_pair_distance_km: forbid pairs of selected stations within this distance.
            0 disables. Pairs of locked stations are exempt (matches solve_balanced).
        n_starts: number of random restarts.
        max_iter: maximum 1-swap iterations per start.
        random_state: seed for the multi-start RNG.

    Returns:
        Dict with selected_indices, selected_coords, scores (same eight keys as
        solve_balanced), objective_value (final unweighted std dev), status,
        and diagnostics (per-start traces).
    """
    from .objectives import (
        long_coverage, short_coverage, ems_coverage, fire_coverage, other_coverage,
        avg_response_time,
    )

    N, C = travel_times_full.shape
    locked = locked_indices or []
    locked_set = set(locked)
    cfg = config or {}

    def _infeasible_result(reason: str, per_start: list | None = None) -> dict:
        print(f"[solve_response_time_variance k={k}] infeasible: {reason}")
        nan_scores = {
            "avg_response_time": float("nan"), "max_response_time": float("inf"),
            "std_response_time": float("nan"), "long_coverage": 0.0,
            "short_coverage": 0.0, "ems_coverage": 0.0,
            "fire_coverage": 0.0, "other_coverage": 0.0,
        }
        return {
            "selected_indices": [], "selected_coords": [],
            "scores": nan_scores, "objective_value": float("inf"),
            "status": "Infeasible",
            "diagnostics": {"reason": reason, "per_start": per_start or []},
        }

    if k <= 0 or N == 0 or C < k:
        return _infeasible_result(f"k={k}, N={N}, C={C}")
    if len(locked) > k:
        return _infeasible_result(f"len(locked)={len(locked)} > k={k}")

    TT_CAP = 200.0
    TT = np.where(np.isfinite(travel_times_full), travel_times_full, TT_CAP)
    best_ever = TT.min(axis=1)
    UNREACHABLE_MIN = 15.0
    unreachable_mask = best_ever > UNREACHABLE_MIN
    frozen_t = best_ever

    # Disallowed pairs — same flat-haversine approximation as solve_balanced.
    disallowed_neighbors: dict[int, set[int]] = {}
    if min_pair_distance_km > 0:
        cand_arr = np.asarray(candidate_coords, dtype=float)
        for i in range(C):
            for j in range(i + 1, C):
                dlat = cand_arr[i, 0] - cand_arr[j, 0]
                dlon = (cand_arr[i, 1] - cand_arr[j, 1]) * np.cos(
                    np.radians((cand_arr[i, 0] + cand_arr[j, 0]) / 2)
                )
                dist_km = np.sqrt(dlat * dlat + dlon * dlon) * 111.0
                if dist_km < min_pair_distance_km:
                    if i in locked_set and j in locked_set:
                        continue
                    disallowed_neighbors.setdefault(i, set()).add(j)
                    disallowed_neighbors.setdefault(j, set()).add(i)

    def _has_disallowed_pair(sel_set: set) -> bool:
        for c in sel_set:
            nbrs = disallowed_neighbors.get(c)
            if nbrs and (nbrs & sel_set):
                return True
        return False

    def _metrics(sel_sorted: list[int]) -> tuple[float, float]:
        sel_times = TT[:, sel_sorted]
        min_t = sel_times.min(axis=1)
        t = np.where(unreachable_mask, frozen_t, min_t)
        return float(t.mean()), float(t.std())

    non_locked_all = [c for c in range(C) if c not in locked_set]
    needed = k - len(locked)

    def _random_layout(rng: np.random.RandomState, max_retries: int = 200) -> list[int] | None:
        if needed == 0:
            sel = sorted(locked)
            return sel if not _has_disallowed_pair(set(sel)) else None
        if len(non_locked_all) < needed:
            return None
        for _ in range(max_retries):
            pick = rng.choice(len(non_locked_all), size=needed, replace=False)
            sel_set = set(locked) | {non_locked_all[i] for i in pick}
            if not _has_disallowed_pair(sel_set):
                return sorted(sel_set)
        return None

    EPS = 1e-9

    def _lex_better(s_new: float, m_new: float, s_old: float, m_old: float) -> bool:
        if s_new < s_old - EPS:
            return True
        if abs(s_new - s_old) <= EPS and m_new < m_old - EPS:
            return True
        return False

    def _inner_search(init_layout: list[int]) -> tuple[list[int], float, float, list[dict]]:
        sel_set = set(init_layout)
        mean_t, std_t = _metrics(sorted(sel_set))
        history = [{"iter": 0, "std": std_t, "mean": mean_t}]

        for it in range(max_iter):
            best_swap = None
            best_std, best_mean = std_t, mean_t
            swappable = [s for s in sel_set if s not in locked_set]
            candidates_in = [c for c in range(C) if c not in sel_set]

            for s in swappable:
                for c in candidates_in:
                    new_sel = (sel_set - {s}) | {c}
                    if _has_disallowed_pair(new_sel):
                        continue
                    m_new, s_new = _metrics(sorted(new_sel))
                    if _lex_better(s_new, m_new, best_std, best_mean):
                        best_swap = (s, c)
                        best_std, best_mean = s_new, m_new

            if best_swap is None:
                break
            s_out, c_in = best_swap
            sel_set = (sel_set - {s_out}) | {c_in}
            std_t, mean_t = best_std, best_mean
            history.append({
                "iter": it + 1, "std": std_t, "mean": mean_t,
                "swap_out": int(s_out), "swap_in": int(c_in),
            })

        return sorted(sel_set), std_t, mean_t, history

    rng = np.random.RandomState(random_state)
    best: dict | None = None
    per_start_diag: list[dict] = []

    for s_idx in range(n_starts):
        init = _random_layout(rng)
        if init is None:
            per_start_diag.append({"start": s_idx, "status": "infeasible_init"})
            continue
        sel, std_t, mean_t, hist = _inner_search(init)
        per_start_diag.append({
            "start": s_idx, "init": init, "final_sel": sel,
            "std": std_t, "mean": mean_t, "iters": len(hist) - 1,
        })
        if best is None or _lex_better(std_t, mean_t, best["std"], best["mean"]):
            best = {"std": std_t, "mean": mean_t, "sel": sel,
                    "history": hist, "start": s_idx}

    if best is None:
        return _infeasible_result(
            "no feasible starting layout found — try lowering min_pair_distance_km",
            per_start_diag,
        )

    selected = best["sel"]
    sel_times = travel_times_full[:, selected]
    _min_per_node = sel_times.min(axis=1)
    _finite = _min_per_node[np.isfinite(_min_per_node)]

    w_for_scoring = incident_weights if incident_weights is not None else np.ones(N, dtype=float)

    scores = {
        "avg_response_time": avg_response_time(w_for_scoring, sel_times, cfg,
                                               incident_types, type_weights),
        "max_response_time": float(_finite.max()) if len(_finite) else float("inf"),
        "std_response_time": float(_finite.std()) if len(_finite) else float("nan"),
        "long_coverage":  long_coverage(w_for_scoring, sel_times, cfg,
                                        incident_types, type_weights),
        "short_coverage": short_coverage(w_for_scoring, sel_times, cfg,
                                         incident_types, type_weights),
        "ems_coverage":   ems_coverage(w_for_scoring, sel_times, cfg,
                                       incident_types, type_weights),
        "fire_coverage":  fire_coverage(w_for_scoring, sel_times, cfg,
                                        incident_types, type_weights),
        "other_coverage": other_coverage(w_for_scoring, sel_times, cfg,
                                         incident_types, type_weights),
    }

    diagnostics = {
        "n_starts":           n_starts,
        "n_starts_feasible":  sum(1 for d in per_start_diag if "final_sel" in d),
        "best_start_idx":     best["start"],
        "best_std":           best["std"],
        "best_mean":          best["mean"],
        "best_history":       best["history"],
        "per_start":          per_start_diag,
        "unreachable_count":  int(unreachable_mask.sum()),
        "unreachable_mean":   (float(frozen_t[unreachable_mask].mean())
                               if unreachable_mask.any() else 0.0),
        "random_state":       random_state,
        "max_iter":           max_iter,
        "n_disallowed_pairs": sum(len(v) for v in disallowed_neighbors.values()) // 2,
    }

    return {
        "selected_indices": selected,
        "selected_coords":  [candidate_coords[c] for c in selected],
        "scores":           scores,
        "objective_value":  best["std"],
        "status":           "Optimal",
        "diagnostics":      diagnostics,
    }
