import numpy as np


def cost(
    incidents: np.ndarray,
    travel_times: np.ndarray,
    config: dict,
    incident_types: np.ndarray | None = None,
    type_weights: dict | None = None,
) -> float:
    """Total number of stations in the solution — lower is better.

    Using station count as a cost proxy keeps the model parameter-free.
    The financial NPV model in cost_model.py provides the dollar-value analysis.

    Args:
        incidents: unused, kept for consistent interface.
        travel_times: (N, S) — S is the number of selected stations.
        config: unused, kept for consistent interface.
        incident_types: unused, kept for consistent interface.

    Returns:
        Number of selected stations as a float.
    """
    return float(travel_times.shape[1])
