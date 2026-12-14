import math
from pathlib import Path

import geopandas as gpd
import numpy as np
import osmnx as ox
import networkx as nx
from joblib import Parallel, delayed


# Default demo location. Any real municipality queryable via OSM Nominatim works;
# this project ships with Gorham, Maine as a worked-through example because its
# road graph is well-covered in OpenStreetMap. Override via the `place` parameter.
DEFAULT_PLACE = "Gorham, Maine, USA"


def load_road_network(
    place: str = DEFAULT_PLACE,
    buffer_dist_m: float = 5000,
) -> nx.MultiDiGraph:
    """Load a driveable road network for `place`, optionally buffered by `buffer_dist_m` metres.

    With a non-zero buffer the graph extends into neighbouring towns, enabling Dijkstra
    to route via faster cross-boundary roads (e.g. Route 25, I-95) while station
    candidates and incidents remain constrained to the service area.
    """
    if buffer_dist_m > 0:
        gdf = ox.geocode_to_gdf(place)
        gdf_proj = gdf.to_crs(gdf.estimate_utm_crs())
        buffered = gdf_proj.geometry.iloc[0].buffer(buffer_dist_m)
        polygon = (
            gpd.GeoSeries([buffered], crs=gdf_proj.crs)
            .to_crs("EPSG:4326")
            .iloc[0]
        )
        G = ox.graph_from_polygon(polygon, network_type="drive")
    else:
        G = ox.graph_from_place(place, network_type="drive")
    G = ox.add_edge_speeds(G)
    G = ox.add_edge_travel_times(G)
    G = ox.truncate.largest_component(G, strongly=True)
    return G


def load_place_polygon(place: str = DEFAULT_PLACE):
    """Return the Shapely polygon (WGS-84) for the named administrative place."""
    return ox.geocode_to_gdf(place).geometry.iloc[0]


def nearest_node(G: nx.MultiDiGraph, lat: float, lon: float) -> int:
    return ox.distance.nearest_nodes(G, X=lon, Y=lat)


def _dijkstra_col(
    G: nx.MultiDiGraph,
    s_node: int,
    incident_nodes: list[int],
    N: int,
) -> np.ndarray:
    """Compute one column of the drive-time matrix (one station → all incidents)."""
    lengths = nx.single_source_dijkstra_path_length(G, s_node, weight="travel_time")
    col = np.full(N, np.inf)
    for i_idx, i_node in enumerate(incident_nodes):
        if i_node in lengths:
            col[i_idx] = lengths[i_node] / 60.0  # seconds → minutes
    return col


def drive_time_matrix(
    G: nx.MultiDiGraph,
    incident_coords: list[tuple[float, float]],
    station_coords: list[tuple[float, float]],
    n_jobs: int = -1,
) -> np.ndarray:
    """Compute drive-time matrix (minutes) from each incident to each station.

    Parallelizes across stations — each Dijkstra run is independent.

    Args:
        G: road network graph with travel_time edge weights.
        incident_coords: list of (lat, lon) for each incident.
        station_coords: list of (lat, lon) for each candidate station.
        n_jobs: number of parallel workers. -1 = use all CPU cores.

    Returns:
        (N, S) array where entry [i, s] is drive-time in minutes.
        Unreachable pairs are np.inf.
    """
    station_nodes = [nearest_node(G, lat, lon) for lat, lon in station_coords]
    incident_nodes = [nearest_node(G, lat, lon) for lat, lon in incident_coords]
    N = len(incident_nodes)

    cols = Parallel(n_jobs=n_jobs, prefer="processes", verbose=1)(
        delayed(_dijkstra_col)(G, s_node, incident_nodes, N)
        for s_node in station_nodes
    )
    return np.column_stack(cols)


def candidate_grid(
    G: nx.MultiDiGraph,
    spacing_m: float = 1000,
    place_polygon=None,
) -> list[tuple[float, float]]:
    """Generate a grid of candidate station locations snapped to the road network.

    When `place_polygon` is supplied the grid scan is bounded to that polygon's extent
    and any snapped node that falls outside the polygon is dropped. Use this to keep
    candidates inside the service area even when `G` covers a larger buffered area.
    """
    from shapely.geometry import Point

    nodes = ox.graph_to_gdfs(G, edges=False)

    if place_polygon is not None:
        bounds = place_polygon.bounds  # (minlon, minlat, maxlon, maxlat)
    else:
        bounds = nodes.total_bounds  # minx, miny, maxx, maxy (lon, lat)

    xs = np.arange(bounds[0], bounds[2], spacing_m / 111_320)
    ys = np.arange(bounds[1], bounds[3], spacing_m / 110_540)

    candidates = []
    for x in xs:
        for y in ys:
            node = nearest_node(G, lat=y, lon=x)
            node_data = G.nodes[node]
            coord = (node_data["y"], node_data["x"])
            if place_polygon is not None and not place_polygon.contains(
                Point(coord[1], coord[0])
            ):
                continue
            candidates.append(coord)

    return list(set(candidates))


def _edge_buffer_isochrone(
    G: nx.MultiDiGraph,
    orig_node: int,
    cutoff_sec: float,
    lat_for_scale: float,
    buffer_m: float = 250.0,
    cap_style: str = "flat",
):
    """Isochrone as buffered union of reachable road edges.

    For each directed edge (u, v):
      - both endpoints reachable in time     → include the full edge
      - only `u` (from-node) reachable in time → include the portion of the edge
                                                  traversable in the remaining
                                                  time budget at u (clipped via
                                                  shapely.ops.substring)

    Then buffer every included LineString by buffer_m and union them. The
    resulting polygon follows the road network exactly, captures narrow
    corridors to their full Dijkstra reach, and contains no interior gaps.

    cap_style controls how rural finger tips render at the time-budget cutoff:
        "flat"   (default) — perpendicular stop exactly at the cutoff
        "round"            — semicircle bulb extending ~buffer_m past
        "square"           — flat but extends ~buffer_m past
    """
    from shapely.geometry import LineString
    from shapely.ops import substring, unary_union

    lengths = nx.single_source_dijkstra_path_length(
        G, orig_node, cutoff=cutoff_sec, weight="travel_time"
    )
    if not lengths:
        return None

    lat_buf = buffer_m / 111_320.0
    lon_buf = buffer_m / (111_320.0 * max(math.cos(math.radians(lat_for_scale)), 0.1))
    buf_deg = max(lat_buf, lon_buf)

    lines = []
    for u, v, data in G.edges(data=True):
        if u not in lengths:
            continue
        edge_time = data.get("travel_time", 0.0)
        if "geometry" in data:
            line = data["geometry"]
        else:
            line = LineString([
                (G.nodes[u]["x"], G.nodes[u]["y"]),
                (G.nodes[v]["x"], G.nodes[v]["y"]),
            ])
        if v in lengths:
            lines.append(line)
        elif edge_time > 0:
            remaining = cutoff_sec - lengths[u]
            if remaining > 0:
                frac = min(remaining / edge_time, 1.0)
                lines.append(substring(line, 0.0, frac, normalized=True))

    if not lines:
        return None
    return unary_union([ln.buffer(buf_deg, cap_style=cap_style) for ln in lines])


def _alpha_shape(
    points: list[tuple[float, float]],
    alpha: float = 200.0,
):
    """Concave hull of (x, y) points via Delaunay alpha-shape.

    Keeps only Delaunay triangles whose circumradius < 1/alpha, then unions
    them. Larger alpha = tighter hull (closer to road network); smaller alpha
    = looser (approaches convex hull). Default 200 ≈ 500 m circumradius
    threshold in degree coordinates at the service area's latitude.

    Falls back to convex hull when too few points remain after filtering.
    """
    from scipy.spatial import Delaunay
    from shapely.geometry import MultiPoint, Polygon
    from shapely.ops import unary_union

    pts = np.array(points)
    if len(pts) < 4:
        return MultiPoint(points).convex_hull

    tri = Delaunay(pts)
    tris = pts[tri.simplices]  # (T, 3, 2)

    a = np.linalg.norm(tris[:, 0] - tris[:, 1], axis=1)
    b = np.linalg.norm(tris[:, 1] - tris[:, 2], axis=1)
    c = np.linalg.norm(tris[:, 0] - tris[:, 2], axis=1)
    s = (a + b + c) / 2
    area = np.sqrt(np.maximum(s * (s - a) * (s - b) * (s - c), 0))
    with np.errstate(divide="ignore", invalid="ignore"):
        circum_r = np.where(area > 0, (a * b * c) / (4 * area), np.inf)

    keep = circum_r < (1.0 / alpha)
    polys = [Polygon(t) for t in tris[keep]]
    if not polys:
        return MultiPoint(points).convex_hull
    return unary_union(polys)


def station_isochrone(
    G: nx.MultiDiGraph,
    lat: float,
    lon: float,
    cutoff_min: float,
    modifier: dict | None = None,
    method: str = "edge_buffer",
    alpha: float = 200.0,
    buffer_m: float = 250.0,
    cap_style: str = "flat",
    clip_polygon=None,
):
    """Return a shapely Polygon of the area reachable within cutoff_min minutes.

    Args:
        G:          osmnx road network with 'travel_time' edge weights (seconds).
        lat, lon:   station location.
        cutoff_min: time budget in minutes — interpreted in *adjusted* minutes
                    when `modifier` is given; otherwise raw OSM minutes.
        modifier:   optional dict from experience_modifier.lookup_modifier().
                    When provided, the raw-OSM Dijkstra cutoff is divided by
                    global_modifier so the polygon matches the adjusted budget
                    the LP optimizes against.
        method:     "edge_buffer" — buffered union of reachable road edges with
                                    partial-edge clipping at the boundary.
                                    Follows the network exactly; no interior
                                    gaps, no corridor truncation (default).
                    "alpha"       — concave hull via Delaunay triangulation;
                                    clean straight edges but truncates narrow
                                    corridors and can leak interior gaps.
                    "convex_hull" — convex hull of reachable nodes; cleanest
                                    look, materially overstates coverage.
                    "buffer"      — buffered union of reachable nodes (points,
                                    not edges); rounded-blob appearance.
        alpha:      tightness for method="alpha". Larger = tighter polygon.
                    200 ≈ 500 m circumradius threshold in degree coords.
        buffer_m:   buffer radius in metres, used by "edge_buffer" and "buffer".
        cap_style:  end-cap style for method="edge_buffer" rural finger tips.
                    "flat" (default) — perpendicular stop at the cutoff,
                    "round"          — semicircle bulb past the cutoff,
                    "square"         — flat, extends ~buffer_m past cutoff.
        clip_polygon: optional Shapely polygon to intersect the result with.
                    Use this to clip an isochrone to an administrative boundary
                    (e.g. the service area) for display, while still letting Dijkstra
                    route through neighbouring towns. Returns None when the
                    intersection is empty.

    Coordinates are (lon, lat) per GeoJSON convention.
    """
    from shapely.geometry import MultiPoint
    from shapely.ops import unary_union

    orig_node = nearest_node(G, lat, lon)
    effective_min = cutoff_min / modifier["global_modifier"] if modifier else cutoff_min
    cutoff_sec = effective_min * 60.0

    if method == "edge_buffer":
        poly = _edge_buffer_isochrone(G, orig_node, cutoff_sec, lat,
                                      buffer_m=buffer_m, cap_style=cap_style)
    else:
        reachable = nx.single_source_dijkstra_path_length(
            G, orig_node, cutoff=cutoff_sec, weight="travel_time"
        )
        if len(reachable) < 3:
            return None

        node_coords = [(G.nodes[n]["x"], G.nodes[n]["y"]) for n in reachable]

        if method == "alpha":
            poly = _alpha_shape(node_coords, alpha=alpha)
        elif method == "convex_hull":
            poly = MultiPoint(node_coords).convex_hull
        else:  # method == "buffer"
            from shapely.geometry import Point
            lat_buf = buffer_m / 111_320.0
            lon_buf = buffer_m / (111_320.0 * max(math.cos(math.radians(lat)), 0.1))
            buf_deg = max(lat_buf, lon_buf)
            poly = unary_union([Point(x, y).buffer(buf_deg) for x, y in node_coords])

    if poly is not None and clip_polygon is not None:
        poly = poly.intersection(clip_polygon)
        if poly.is_empty:
            return None
    return poly


def load_or_compute_drive_time_matrix(
    G,
    demand_coords,
    candidate_coords,
    *,
    cache_dir: Path,
    n_jobs: int = -1,
    force_recompute: bool = False,
    verbose: bool = True,
):
    """Load a cached drive-time matrix if valid, otherwise compute + cache one.

    The cache is stored as two ``.npy`` files in ``cache_dir``:

    - ``travel_time_matrix.npy`` — the matrix itself (rows = demand nodes,
      cols = candidate sites).
    - ``candidate_coords.npy`` — the ``(lat, lon)`` array that produced it.

    Cache is considered valid when the cached candidate count matches
    ``len(candidate_coords)`` AND the cached matrix has the same number of
    rows as ``len(demand_coords)``. When valid, the cached candidate list is
    returned (for byte-exact reuse downstream); when invalid or missing, a
    fresh matrix is computed via :func:`drive_time_matrix` and both files are
    overwritten.

    Returns
    -------
    (matrix, effective_candidates)
        ``effective_candidates`` is the list that the matrix's columns
        correspond to. When the cache is reused, that's the previously-cached
        coordinates; otherwise it's the passed-in ``candidate_coords`` list.
    """
    cache_dir = Path(cache_dir)
    matrix_path = cache_dir / "travel_time_matrix.npy"
    cands_path = cache_dir / "candidate_coords.npy"

    if not force_recompute and matrix_path.exists() and cands_path.exists():
        cached_matrix = np.load(matrix_path)
        cached_candidates = [tuple(c) for c in np.load(cands_path)]
        n_demand_nodes = len(demand_coords)

        if len(cached_candidates) != len(candidate_coords):
            if verbose:
                print("Candidate list changed -- recomputing matrix")
        elif cached_matrix.shape[0] != n_demand_nodes:
            if verbose:
                print(
                    f"Demand node count changed "
                    f"({cached_matrix.shape[0]} cached vs {n_demand_nodes} current) "
                    f"— recomputing matrix"
                )
        else:
            if verbose:
                print(f"Loaded cached matrix {cached_matrix.shape}")
            return cached_matrix, cached_candidates

    matrix = drive_time_matrix(G, demand_coords, candidate_coords, n_jobs=n_jobs)
    cache_dir.mkdir(parents=True, exist_ok=True)
    np.save(matrix_path, matrix)
    np.save(cands_path, np.array(candidate_coords))
    if verbose:
        print(f"Computed and cached matrix {matrix.shape}")
    return matrix, list(candidate_coords)
