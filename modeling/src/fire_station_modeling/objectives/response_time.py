import numpy as np


def avg_response_time(
    incidents: np.ndarray,
    travel_times: np.ndarray,
    config: dict,
    incident_types: np.ndarray | None = None,
    type_weights: dict | None = None,
) -> float:
    """Weighted mean total response time (turnout + drive) per incident.

    Args:
        incidents: (N,) incident weights.
        travel_times: (N, S) drive-time matrix in minutes.
        config: scenario config dict — provides turnout_time_*_min constants.
        incident_types: (N,) string array "ems"/"fire"/"other"; used to assign
                        the correct per-type turnout time to each demand node.

    Returns:
        Weighted mean response time in minutes — lower is better.
    """
    nearest = travel_times.min(axis=1)

    turnout_ems   = config.get("turnout_time_ems_min",   0.0)
    turnout_other = config.get("turnout_time_fire_other_min", 0.0)
    if incident_types is not None:
        per_node_turnout = np.where(incident_types == "ems", turnout_ems, turnout_other)
    else:
        per_node_turnout = turnout_ems  # conservative fallback

    return float(np.average(nearest + per_node_turnout, weights=incidents))
