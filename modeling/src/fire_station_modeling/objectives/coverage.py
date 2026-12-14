import numpy as np


def long_coverage(
    incidents: np.ndarray,
    travel_times: np.ndarray,
    config: dict,
    _incident_types: np.ndarray | None = None,
    _type_weights: dict | None = None,
) -> float:
    """Fraction of all incidents reachable within coverage_thresholds_min[1].

    LP objective — all demand nodes, regardless of incident type.
    Uses turnout_time_ems_min as the turnout deduction (the broader ALS standard).

    Returns:
        Weighted fraction in [0, 1] — higher is better.
    """
    thr = config["coverage_thresholds_min"][1]
    turnout = config.get("turnout_time_ems_min", 0.0)
    threshold = thr - turnout
    w = incidents
    if w.sum() == 0:
        return 0.0
    covered = travel_times.min(axis=1) <= threshold
    return float(np.dot(covered.astype(float), w) / w.sum())


def short_coverage(
    incidents: np.ndarray,
    travel_times: np.ndarray,
    config: dict,
    _incident_types: np.ndarray | None = None,
    _type_weights: dict | None = None,
) -> float:
    """Fraction of all incidents reachable within coverage_thresholds_min[0].

    LP objective — all demand nodes, regardless of incident type.
    Uses turnout_time_fire_other_min as the turnout deduction (the tighter fire standard).

    Returns:
        Weighted fraction in [0, 1] — higher is better.
    """
    thr = config["coverage_thresholds_min"][0]
    turnout = config.get("turnout_time_fire_other_min", 0.0)
    threshold = thr - turnout
    w = incidents
    if w.sum() == 0:
        return 0.0
    covered = travel_times.min(axis=1) <= threshold
    return float(np.dot(covered.astype(float), w) / w.sum())


def ems_coverage(
    incidents: np.ndarray,
    travel_times: np.ndarray,
    config: dict,
    incident_types: np.ndarray | None = None,
    type_weights: dict | None = None,
) -> float:
    """Fraction of EMS incidents reachable within coverage_thresholds_min[1].

    Reporting metric — evaluates EMS incidents against the long (broader) threshold.

    Args:
        incidents: (N,) incident weights.
        travel_times: (N, S) drive-time matrix in minutes.
        config: scenario config dict.
        incident_types: (N,) string array with values "ems"/"fire"/"other".
        type_weights: dict with keys "ems", "fire", "other" — per-node counts.

    Returns:
        Weighted fraction in [0, 1] — higher is better.
    """
    threshold = config["coverage_thresholds_min"][1] - config.get("turnout_time_ems_min", 0.0)
    if type_weights is not None:
        w = type_weights["ems"]
        if w.sum() == 0:
            return 0.0
        covered = travel_times.min(axis=1) <= threshold
        return float(np.dot(covered.astype(float), w) / w.sum())
    # fallback — original majority-label logic
    if incident_types is not None:
        mask = incident_types == "ems"
        if mask.sum() == 0:
            return 0.0
        t, w = travel_times[mask], incidents[mask]
    else:
        t, w = travel_times, incidents
    return float(np.average(t.min(axis=1) <= threshold, weights=w))


def fire_coverage(
    incidents: np.ndarray,
    travel_times: np.ndarray,
    config: dict,
    incident_types: np.ndarray | None = None,
    type_weights: dict | None = None,
) -> float:
    """Fraction of fire incidents reachable within coverage_thresholds_min[0].

    Reporting metric — evaluates NFIRS fire incidents against the short (tighter) threshold.

    Args:
        incidents: (N,) incident weights.
        travel_times: (N, S) drive-time matrix in minutes.
        config: scenario config dict.
        incident_types: (N,) string array with values "ems"/"fire"/"other".
        type_weights: dict with keys "ems", "fire", "other" — per-node counts.

    Returns:
        Weighted fraction in [0, 1] — higher is better.
    """
    threshold = config["coverage_thresholds_min"][0] - config.get("turnout_time_fire_other_min", 0.0)
    if type_weights is not None:
        w = type_weights["fire"]
        if w.sum() == 0:
            return 0.0
        covered = travel_times.min(axis=1) <= threshold
        return float(np.dot(covered.astype(float), w) / w.sum())
    # fallback — original fire+other logic
    if incident_types is not None:
        mask = incident_types != "ems"
        if mask.sum() == 0:
            return 0.0
        t, w = travel_times[mask], incidents[mask]
    else:
        t, w = travel_times, incidents
    return float(np.average(t.min(axis=1) <= threshold, weights=w))


def other_coverage(
    incidents: np.ndarray,
    travel_times: np.ndarray,
    config: dict,
    incident_types: np.ndarray | None = None,
    type_weights: dict | None = None,
) -> float:
    """Fraction of 'other' incidents reachable within coverage_thresholds_min[1].

    Reporting metric — evaluates non-EMS/non-fire incidents against the long threshold.

    Args:
        incidents: (N,) incident weights.
        travel_times: (N, S) drive-time matrix in minutes.
        config: scenario config dict.
        incident_types: (N,) string array with values "ems"/"fire"/"other".
        type_weights: dict with keys "ems", "fire", "other" — per-node counts.

    Returns:
        Weighted fraction in [0, 1] — higher is better.
    """
    threshold = config["coverage_thresholds_min"][1] - config.get("turnout_time_fire_other_min", 0.0)
    if type_weights is not None:
        w = type_weights["other"]
        if w.sum() == 0:
            return 0.0
        covered = travel_times.min(axis=1) <= threshold
        return float(np.dot(covered.astype(float), w) / w.sum())
    # fallback
    if incident_types is not None:
        mask = (incident_types != "ems") & (incident_types != "fire")
        if mask.sum() == 0:
            return 0.0
        t, w = travel_times[mask], incidents[mask]
    else:
        t, w = travel_times, incidents
    return float(np.average(t.min(axis=1) <= threshold, weights=w))
