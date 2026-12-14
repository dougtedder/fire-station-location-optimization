import numpy as np
import pandas as pd
from .config import MODEL_INPUT_DIR, REPO_ROOT


def load_incidents(primary_jurisdiction_only: bool = True) -> pd.DataFrame:
    """Load and filter incident master to valid service-area coordinates."""
    if primary_jurisdiction_only:
        print("Location Filter: in-area only")
    df = pd.read_csv(MODEL_INPUT_DIR / "incident_master.csv", low_memory=False)
    df = df.dropna(subset=["dispatch_latitude", "dispatch_longitude"])
    
    if primary_jurisdiction_only:
        df = df[df['city_code']=="GOR"]
    
    df = df[
        df["dispatch_latitude"].between(43.5, 43.9) &
        df["dispatch_longitude"].between(-70.7, -70.3)
    ].copy()
    return df


def classify_incidents(df: pd.DataFrame) -> pd.DataFrame:
    """Add is_ems and is_fire bool columns.

    Uses call_type_category when present (preferred — exact NFIRS category match).
    Falls back to keyword matching against call type text for older master files.
    """
    df = df.copy()
    df["is_ems"]  = df["call_type_category"] == "Rescue & EMS"
    df["is_fire"] = df["call_type_category"] == "Fire"
    return df

def aggregate_demand_nodes(
    df: pd.DataFrame,
    n_clusters: int = 250,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[str | None], dict[str, np.ndarray]]:
    """Cluster incidents into weighted demand nodes to reduce LP size.

    Replaces thousands of individual incident points with representative
    nodes, each carrying a weight (incident count), a call-type label
    ("ems"/"fire"/"other"), the majority zone label, and per-type weights.

    Args:
        df: incident dataframe with dispatch_latitude, dispatch_longitude,
            is_ems, is_fire, and optionally zone.
        n_clusters: number of demand nodes.

    Returns:
        coords: (K, 2) array of (lat, lon) for each demand node.
        weights: (K,) incident count at each node.
        call_types: (K,) string array — "ems", "fire", or "other" per node.
        zone_labels: (K,) list of zone strings, or None per node.
        type_weights: dict with keys "ems", "fire", "other" — each a (K,)
            array of the per-type incident count at each node.
    """
    from sklearn.cluster import KMeans

    coords = df[["dispatch_latitude", "dispatch_longitude"]].values
    kmeans = KMeans(n_clusters=n_clusters, random_state=42, n_init="auto")
    labels = kmeans.fit_predict(coords)

    has_zone = "zone" in df.columns
    has_fire = "is_fire" in df.columns
    node_coords = []
    node_weights = []
    node_call_types: list[str] = []
    node_zones: list[str | None] = []
    node_ems_weights: list[float] = []
    node_fire_weights: list[float] = []
    node_other_weights: list[float] = []

    for cluster_id in range(n_clusters):
        mask = labels == cluster_id
        if mask.sum() == 0:
            continue
        cluster = df[mask]
        node_coords.append(kmeans.cluster_centers_[cluster_id])
        node_weights.append(float(mask.sum()))

        n_ems  = float(cluster["is_ems"].sum())
        n_fire = float(cluster["is_fire"].sum()) if has_fire else 0.0
        n_other = float(mask.sum()) - n_ems - n_fire
        node_ems_weights.append(n_ems)
        node_fire_weights.append(n_fire)
        node_other_weights.append(max(n_other, 0.0))

        if cluster["is_ems"].mean() >= 0.5:
            node_call_types.append("ems")
        elif has_fire and cluster["is_fire"].mean() >= 0.5:
            node_call_types.append("fire")
        else:
            node_call_types.append("other")

        if has_zone:
            mode = cluster["zone"].dropna().mode()
            node_zones.append(str(mode.iloc[0]) if len(mode) > 0 else None)
        else:
            node_zones.append(None)

    return (
        np.array(node_coords),
        np.array(node_weights),
        np.array(node_call_types, dtype=str),
        node_zones,
        {
            "ems":   np.array(node_ems_weights),
            "fire":  np.array(node_fire_weights),
            "other": np.array(node_other_weights),
        },
    )


def load_station_budgets() -> pd.DataFrame:
    path = REPO_ROOT / "RawInputData" / "station_budgets.xlsx"
    return pd.read_excel(path)


def load_development_proposals() -> pd.DataFrame:
    path = REPO_ROOT / "RawInputData" / "development_proposals.xlsx"
    return pd.read_excel(path)


def project_development_demand(
    development_df: pd.DataFrame,
    incidents_df: pd.DataFrame,
    service_area_population: int = 18_000,
) -> list[dict]:
    """Estimate incident demand from development proposals.

    Uses the existing incidents-per-capita rate from current service-area data
    to project demand at each new development location.

    Args:
        development_df: loaded development proposals spreadsheet.
        incidents_df: filtered incident master dataframe.
        service_area_population: current service-area population for rate calculation.

    Returns:
        List of dicts with lat, lon, projected_annual_incidents, weight.
    """
    incident_rate = len(incidents_df) / service_area_population

    results = []
    for _, row in development_df.iterrows():
        if pd.isna(row.get("latitude")) or pd.isna(row.get("longitude")):
            continue
        pop = row.get("expected_population", 0) or 0
        employees = row.get("expected_employees", 0) or 0
        # Residential demand: full incident rate; commercial/industrial: 20% rate
        projected = (pop * incident_rate) + (employees * incident_rate * 0.2)
        results.append({
            "name": row.get("development_name", "Unknown"),
            "lat": float(row["latitude"]),
            "lon": float(row["longitude"]),
            "projected_annual_incidents": round(projected, 1),
            "weight": max(projected, 0.1),
        })
    return results
