"""Geometric utilities used by the modeling pipeline."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
from scipy.spatial import Voronoi
from shapely.geometry import Point, Polygon


def compute_voronoi_areas(coords_latlon, clip_polygon: Polygon) -> np.ndarray:
    """Per-node Voronoi cell area in km², clipped to ``clip_polygon``.

    Used by the balanced-variance objective to weight demand nodes by the
    geographic area they represent — rural nodes (sparse incidents → large
    cells) carry more weight than downtown nodes (dense incidents → tiny
    cells), so the LP optimizes geographic balance rather than incident-density
    balance.

    Parameters
    ----------
    coords_latlon
        Iterable of ``(lat, lon)`` pairs (one per demand node).
    clip_polygon
        Shapely polygon in EPSG:4326 to clip Voronoi cells against (typically
        the service area boundary).

    Returns
    -------
    np.ndarray of cell areas in km², in the same order as ``coords_latlon``.
    """
    pts_xy = np.array([(lon, lat) for lat, lon in coords_latlon])
    vor = Voronoi(pts_xy)
    minx, miny, maxx, maxy = clip_polygon.bounds
    bbox = Polygon([(minx - 1, miny - 1), (maxx + 1, miny - 1),
                    (maxx + 1, maxy + 1), (minx - 1, maxy + 1)])
    cells = []
    for pt_idx in range(len(pts_xy)):
        region = vor.regions[vor.point_region[pt_idx]]
        if not region or -1 in region:
            cell = Point(pts_xy[pt_idx]).buffer(0.01).intersection(clip_polygon)
        else:
            poly = Polygon([vor.vertices[v] for v in region]).intersection(bbox)
            cell = poly.intersection(clip_polygon)
        cells.append(cell)
    gs = gpd.GeoSeries(cells, crs="EPSG:4326")
    gs_utm = gs.to_crs(gs.estimate_utm_crs())
    return gs_utm.area.to_numpy() / 1e6  # m² → km²
