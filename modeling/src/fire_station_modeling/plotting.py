"""Matplotlib and folium rendering helpers for the station-optimisation notebook.

Every function returns its figure / map object; pass ``save_path`` to also write to
disk. Callers display the returned value in the notebook (``display(...)``) or
let Jupyter auto-display the cell's last expression.
"""

from __future__ import annotations

from pathlib import Path

import folium
import matplotlib.patches as mpatches  # noqa: F401  (kept for downstream callers)
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from folium.plugins import HeatMap, PolyLineTextPath

from .isochrones import station_isochrone


STATION_PALETTE = [
    "#e41a1c",  # red
    "#377eb8",  # blue
    "#4daf4a",  # green
    "#984ea3",  # purple
    "#ff7f00",  # orange
    "#a65628",  # brown
    "#f781bf",  # pink
    "#999999",  # gray
]

ZONE_COLORS = {
    "1 - District 1": "#1f77b4",
    "2 - District 2": "#ff7f0e",
    "3 - District 3": "#2ca02c",
    "4 - District 4": "#d62728",
    "5 - District 5": "#9467bd",
    "6 - District 6": "#8c564b",
}


def _maybe_save(fig, save_path):
    if save_path is not None:
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(save_path, dpi=150, bbox_inches="tight")


def zone_demand_summary(incidents: pd.DataFrame) -> pd.DataFrame:
    """Per-zone incident demand breakdown with EMS / Fire / Other shares."""
    summary = (
        incidents.assign(zone=incidents["zone"].fillna("Unknown"))
        .groupby("zone")
        .agg(total=("zone", "count"), ems=("is_ems", "sum"), fire=("is_fire", "sum"))
        .assign(other=lambda d: d["total"] - d["ems"] - d["fire"])
        .sort_values("total", ascending=False)
    )
    summary["ems_pct"] = summary["ems"] / summary["total"]
    summary["fire_pct"] = summary["fire"] / summary["total"]
    return summary


def demand_by_zone_chart(zone_summary: pd.DataFrame, save_path=None):
    """Stacked-bar + EMS-share charts side by side."""
    zones = zone_summary.index.tolist()
    bar_colors = [ZONE_COLORS.get(z, "#7f7f7f") for z in zones]

    fig, axes = plt.subplots(1, 2, figsize=(13, 5))

    bot_fire = zone_summary["ems"].values
    bot_other = zone_summary["ems"].values + zone_summary["fire"].values
    axes[0].bar(zones, zone_summary["ems"], color="#4e79a7", label="EMS")
    axes[0].bar(zones, zone_summary["fire"], bottom=bot_fire, color="#e15759", label="Fire")
    axes[0].bar(zones, zone_summary["other"], bottom=bot_other, color="#76b7b2", label="Other")
    axes[0].set_title("Incident demand by zone")
    axes[0].set_ylabel("Incident count")
    axes[0].tick_params(axis="x", rotation=30)
    axes[0].legend()

    axes[1].bar(zones, zone_summary["ems_pct"] * 100, color=bar_colors)
    axes[1].set_title("EMS share by zone")
    axes[1].set_ylabel("EMS incidents (%)")
    axes[1].set_ylim(0, 100)
    axes[1].tick_params(axis="x", rotation=30)
    for i, pct in enumerate(zone_summary["ems_pct"]):
        axes[1].text(i, pct * 100 + 1, f"{pct:.0%}", ha="center", fontsize=9)

    plt.suptitle("Demand distribution across the service area fire districts", fontsize=12)
    plt.tight_layout()
    _maybe_save(fig, save_path)
    return fig


def demand_by_zone_map(demand_coords, demand_weights, demand_zones,
                       existing_stations, save_path=None):
    """Folium map of demand nodes colored by zone."""
    center = list(existing_stations["D-2 - Station 2"]["coords"])
    m = folium.Map(location=center, zoom_start=12)

    max_w = float(np.asarray(demand_weights).max())
    for coord, weight, zone in zip(demand_coords, demand_weights, demand_zones):
        color = ZONE_COLORS.get(zone, "#7f7f7f") if zone else "#7f7f7f"
        folium.CircleMarker(
            location=[coord[0], coord[1]],
            radius=4 + 10 * (weight / max_w),
            color=color,
            fill=True,
            fill_color=color,
            fill_opacity=0.65,
            popup=f"{zone or 'Unknown'}: {weight:.0f} incidents",
        ).add_to(m)

    for station in existing_stations.values():
        folium.Marker(
            location=list(station["coords"]),
            popup=station["label"],
            icon=folium.Icon(color="gray", icon="home"),
        ).add_to(m)

    legend_html = (
        '<div style="position:fixed;bottom:30px;left:30px;z-index:1000;'
        'background:white;padding:10px 14px;border:1px solid #999;border-radius:6px;font-size:13px">'
        "<b>District</b><br>"
    )
    for zone, color in ZONE_COLORS.items():
        legend_html += (
            f'<span style="background:{color};display:inline-block;'
            f'width:12px;height:12px;margin-right:6px;border-radius:50%"></span>{zone}<br>'
        )
    legend_html += "<i style='font-size:11px'>Circle size ∝ incident count</i></div>"
    m.get_root().html.add_child(folium.Element(legend_html))

    if save_path is not None:
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        m.save(str(save_path))
    return m


def candidates_overview_chart(demand_coords, demand_weights, grid_coords,
                              existing_coords, existing_labels, all_candidates,
                              save_path=None):
    """Static matplotlib overview: demand nodes + grid candidates + existing stations."""
    grid_arr = np.asarray(grid_coords)
    demand_arr = np.asarray(demand_coords)
    weights_arr = np.asarray(demand_weights)
    max_w = float(weights_arr.max())

    fig, ax = plt.subplots(figsize=(11, 9))

    ax.scatter(
        demand_arr[:, 1], demand_arr[:, 0],
        s=30 + 300 * (weights_arr / max_w),
        c="#e8603c", alpha=0.35, linewidths=0, zorder=3,
        label="Demand (size ∝ incidents)",
    )
    ax.scatter(
        grid_arr[:, 1], grid_arr[:, 0],
        c="steelblue", marker="+", s=50, linewidths=0.8, alpha=0.6,
        label=f"Grid candidates ({len(grid_coords)})", zorder=2,
    )
    for label, coord in zip(existing_labels, existing_coords):
        ax.scatter(coord[1], coord[0], c="black", marker="*", s=280, zorder=5)
        ax.annotate(
            label, (coord[1], coord[0]),
            textcoords="offset points", xytext=(6, 4),
            fontsize=8, fontweight="bold",
            bbox=dict(boxstyle="round,pad=0.2", fc="white", alpha=0.7, lw=0),
        )

    ax.set_xlabel("Longitude")
    ax.set_ylabel("Latitude")
    ax.set_title(
        f"Candidate sites ({len(all_candidates)} total) vs incident demand\n"
        f"Circle size ∝ incident weight  |  ★ = existing station  |  + = grid candidate"
    )
    ax.legend(loc="upper left", fontsize=9, framealpha=0.9)
    plt.tight_layout()
    _maybe_save(fig, save_path)
    return fig


def candidates_overview_map(demand_coords, demand_weights, grid_coords,
                            existing_stations, save_path=None):
    """Folium overview map with demand bubbles, grid +'s, and existing stations."""
    center = list(existing_stations["D-2 - Station 2"]["coords"])
    m = folium.Map(location=center, zoom_start=12)

    demand_arr = np.asarray(demand_coords)
    weights_arr = np.asarray(demand_weights)
    max_w = float(weights_arr.max())

    for coord, weight in zip(demand_arr, weights_arr):
        frac = weight / max_w
        folium.CircleMarker(
            location=[coord[0], coord[1]],
            radius=4 + 14 * frac,
            color="#e8603c", fill=True, fill_color="#e8603c",
            fill_opacity=0.25 + 0.45 * frac, weight=0,
            popup=f"{weight:.0f} incidents",
            tooltip=f"{weight:.0f} incidents",
        ).add_to(m)

    for coord in grid_coords:
        folium.Marker(
            location=list(coord),
            icon=folium.DivIcon(
                html='<div style="font-size:14px;color:steelblue;line-height:1;font-weight:bold">+</div>',
                icon_size=(14, 14), icon_anchor=(7, 7),
            ),
            tooltip="Grid candidate",
        ).add_to(m)

    for station in existing_stations.values():
        folium.Marker(
            location=list(station["coords"]),
            popup=f"{station['label']} (existing)",
            tooltip=station["label"],
            icon=folium.Icon(color="black", icon="home"),
        ).add_to(m)

    legend_html = (
        '<div style="position:fixed;bottom:30px;left:30px;z-index:1000;'
        'background:white;padding:10px 14px;border:1px solid #999;border-radius:6px;font-size:13px">'
        '<b>Legend</b><br>'
        '<span style="background:#e8603c;display:inline-block;width:12px;height:12px;'
        'margin-right:6px;border-radius:50%;opacity:0.7"></span>Demand node (size/opacity ∝ incidents)<br>'
        '<span style="color:steelblue;font-size:16px;margin-right:6px;font-weight:bold">+</span>'
        'Grid candidate<br>'
        '<span style="font-size:16px;margin-right:6px">🏠</span>Existing station'
        '</div>'
    )
    m.get_root().html.add_child(folium.Element(legend_html))

    if save_path is not None:
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        m.save(str(save_path))
    return m


def k_sweep_chart(sweep_df: pd.DataFrame, adjusted_tt_matrix: np.ndarray,
                  type_weights: dict, config: dict, baseline: dict | None = None,
                  title: str | None = None, save_path=None):
    """Dual-axis coverage + per-type response time chart across k values."""
    thresholds = config["coverage_thresholds_min"]
    short_t, long_t = thresholds[0], thresholds[1]
    turn_ems = config["turnout_time_ems_min"]
    turn_other = config["turnout_time_fire_other_min"]

    w_ems = type_weights["ems"]
    w_fire = type_weights["fire"]
    w_other = type_weights["other"]

    ems_rt, fire_rt, other_rt = [], [], []
    for _, row in sweep_df.iterrows():
        sel_idx = list(row["selected_indices"])
        st = adjusted_tt_matrix[:, sel_idx]
        min_tt = st.min(axis=1)
        ems_rt.append(float(np.dot(min_tt + turn_ems, w_ems) / max(w_ems.sum(), 1e-9)))
        fire_rt.append(float(np.dot(min_tt + turn_other, w_fire) / max(w_fire.sum(), 1e-9)))
        other_rt.append(float(np.dot(min_tt + turn_other, w_other) / max(w_other.sum(), 1e-9)))

    fig, ax1 = plt.subplots(figsize=(9, 7))
    ax2 = ax1.twinx()

    ax1.plot(sweep_df["num_stations"], sweep_df["score_long_coverage"] * 100,
             "b-o", label=f"Long-zone coverage ≤{long_t:.0f} min (%)")
    ax1.plot(sweep_df["num_stations"], sweep_df["score_short_coverage"] * 100,
             "r-s", label=f"Short-zone coverage ≤{short_t:.0f} min (%)")
    ax2.plot(sweep_df["num_stations"], sweep_df["score_avg_response_time"],
             "k--v", label="Overall avg response time (min)")
    ax2.plot(sweep_df["num_stations"], ems_rt, color="blue", linestyle=":",
             linewidth=1.5, label="EMS avg response time (min)")
    ax2.plot(sweep_df["num_stations"], fire_rt, color="red", linestyle=":",
             linewidth=1.5, label="Fire avg response time (min)")
    ax2.plot(sweep_df["num_stations"], other_rt, color="green", linestyle=":",
             linewidth=1.5, label="Other avg response time (min)")

    ax1.axvline(x=3, color="gray", linestyle=":", alpha=0.7, label="proposed baseline (k=3)")
    if baseline is not None:
        ax1.axhline(y=baseline["long_coverage"] * 100, color="blue", linestyle=":", alpha=0.3)
        ax1.axhline(y=baseline["short_coverage"] * 100, color="red", linestyle=":", alpha=0.3)

    rt_vals = sweep_df["score_avg_response_time"].replace([np.inf, -np.inf], np.nan).dropna()
    rt_max = (max(float(rt_vals.max()), 10.0) * 1.1) if len(rt_vals) else 11.0
    ax2.set_ylim(0, rt_max)

    ax1.set_xlabel("Number of stations (k)")
    ax1.set_ylabel("Coverage (%)")
    ax2.set_ylabel("Avg response time (min)")
    ax1.set_xticks(range(1, 7))
    ax1.set_ylim(0, 105)

    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    fig.legend(lines1 + lines2, labels1 + labels2, loc="lower center", ncol=4,
               fontsize=9, bbox_to_anchor=(0.5, 0.0), framealpha=0.9)

    plt.title(title or "Coverage and response time vs number of stations\n(dotted lines = baseline)")
    plt.tight_layout(rect=[0, 0.1, 1, 1])
    _maybe_save(fig, save_path)
    return fig


def station_map(result, label_suffix, existing_stations, raw_incident_coords,
                config, G=None, modifier=None, clip_polygon=None, save_path=None):
    """Folium map of selected stations with HeatMap + isochrone boundaries."""
    cov_thresholds = config["coverage_thresholds_min"]
    long_cutoff = cov_thresholds[1] - config["turnout_time_ems_min"]
    short_cutoff = cov_thresholds[0] - config["turnout_time_fire_other_min"]

    center = list(existing_stations["D-2 - Station 2"]["coords"])
    m = folium.Map(location=center, zoom_start=12)

    def _add_boundary(poly, color, symbol, size):
        if poly is None:
            return
        # Default text-on-path puts the glyph's baseline on the line, so the visual
        # center sits ~0.35*font-size above the path. Shift baseline down by that
        # to center the glyph ON the line.
        offset = round(size * 0.30)
        rings = (
            [poly.exterior] if poly.geom_type == "Polygon"
            else [g.exterior for g in poly.geoms]
        )
        for ring in rings:
            coords = [(y, x) for x, y in ring.coords]
            line = folium.PolyLine(coords, color=color, weight=1.5, opacity=0.9).add_to(m)
            PolyLineTextPath(
                line, f"  {symbol}  ",
                repeat=True, offset=offset,
                attributes={
                    "fill": color,
                    "font-weight": "bold",
                    "font-size": str(size),
                },
            ).add_to(m)

    HeatMap(
        [[lat, lon] for lat, lon in raw_incident_coords],
        radius=8, blur=12, min_opacity=0.3,
    ).add_to(m)

    if G is not None:
        print(f"Computing isochrones for {len(result['selected_coords'])} stations …")
        for s_idx, coord in enumerate(result["selected_coords"]):
            lat, lon = coord
            color = STATION_PALETTE[s_idx % len(STATION_PALETTE)]
            match = next(
                (s["label"] for s in existing_stations.values() if s["coords"] == coord),
                f"New site {s_idx + 1}",
            )

            poly_long = station_isochrone(G, lat, lon, long_cutoff,
                                          modifier=modifier, clip_polygon=clip_polygon)
            if poly_long is not None:
                folium.GeoJson(
                    {"type": "Feature", "geometry": poly_long.__geo_interface__, "properties": {}},
                    style_function=lambda _, c=color: {
                        "fillColor": c, "color": c,
                        "weight": 0, "fillOpacity": 0.10, "opacity": 0,
                    },
                    tooltip=f"{match} — ≤{cov_thresholds[1]:.0f} min",
                ).add_to(m)
                _add_boundary(poly_long, color, "○", 20)

            poly_short = station_isochrone(G, lat, lon, short_cutoff,
                                           modifier=modifier, clip_polygon=clip_polygon)
            if poly_short is not None:
                folium.GeoJson(
                    {"type": "Feature", "geometry": poly_short.__geo_interface__, "properties": {}},
                    style_function=lambda _, c=color: {
                        "fillColor": c, "color": c,
                        "weight": 0, "fillOpacity": 0.05, "opacity": 0,
                    },
                    tooltip=f"{match} — ≤{cov_thresholds[0]:.0f} min",
                ).add_to(m)
                _add_boundary(poly_short, color, "●", 10)

    for station in existing_stations.values():
        folium.CircleMarker(
            location=list(station["coords"]),
            radius=8, color="gray", fill=True, fill_opacity=0.4, weight=1.5,
            popup=f"{station['label']} (existing)",
            tooltip=station["label"],
        ).add_to(m)

    for s_idx, coord in enumerate(result["selected_coords"]):
        match = next(
            (s["label"] for s in existing_stations.values() if s["coords"] == coord),
            "New site",
        )
        kept = match != "New site"
        color = STATION_PALETTE[s_idx % len(STATION_PALETTE)]
        icon_char = "⌂" if kept else "★"
        folium.Marker(
            location=list(coord),
            popup=f"{match} — {label_suffix}",
            tooltip=match,
            icon=folium.DivIcon(
                html=(
                    f'<div style="background:{color};color:white;border:2px solid white;'
                    f'border-radius:50%;width:28px;height:28px;line-height:26px;'
                    f'text-align:center;font-size:15px;'
                    f'box-shadow:0 2px 6px rgba(0,0,0,0.55);">'
                    f"{icon_char}</div>"
                ),
                icon_size=(28, 28), icon_anchor=(14, 14),
            ),
        ).add_to(m)

    legend_html = (
        '<div style="position:fixed;bottom:30px;left:30px;z-index:1000;'
        'background:white;padding:10px 14px;border:1px solid #999;border-radius:6px;font-size:13px">'
        f"<b>{label_suffix}</b><br>"
        '<span style="font-size:14px;margin-right:6px">⌂</span>Existing station kept<br>'
        '<span style="font-size:14px;margin-right:6px">★</span>New site needed<br>'
        '<span style="color:gray;font-size:11px">○ gray = all existing stations</span><br>'
        '<hr style="margin:6px 0"><b>Coverage boundaries:</b><br>'
    )
    for s_idx, coord in enumerate(result["selected_coords"]):
        color = STATION_PALETTE[s_idx % len(STATION_PALETTE)]
        match = next(
            (s["label"] for s in existing_stations.values() if s["coords"] == coord),
            f"New site {s_idx + 1}",
        )
        legend_html += (
            f'<span style="background:{color};display:inline-block;width:18px;height:3px;'
            f'margin-right:4px;vertical-align:middle"></span>'
            f'<b style="color:{color}">{match}</b> '
            f'<span style="font-size:10px">'
            f'<b style="color:{color}">○</b>=≤{cov_thresholds[1]:.0f} min  '
            f'<b style="color:{color}">●</b>=≤{cov_thresholds[0]:.0f} min</span><br>'
        )
    legend_html += "</div>"
    m.get_root().html.add_child(folium.Element(legend_html))

    if save_path is not None:
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        m.save(str(save_path))
    return m


def pareto_chart(pareto_df: pd.DataFrame, recommended_k: int, rt_weight: float,
                 config: dict, save_path=None):
    """Two-panel Pareto frontier: long-vs-short coverage + long-vs-RT."""
    thresholds = config["coverage_thresholds_min"]
    short_t, long_t = thresholds[0], thresholds[1]

    fig, axes = plt.subplots(1, 2, figsize=(13, 5))

    sc = axes[0].scatter(
        pareto_df["score_short_coverage"] * 100,
        pareto_df["score_long_coverage"] * 100,
        c=pareto_df["w_long_coverage"], cmap="viridis", s=80, zorder=3,
    )
    plt.colorbar(sc, ax=axes[0], label="Long-zone coverage weight")
    axes[0].set_xlabel(f"Short-zone coverage ≤{short_t:.0f} min (%)")
    axes[0].set_ylabel(f"Long-zone coverage ≤{long_t:.0f} min (%)")
    axes[0].set_title("Long-zone vs Short-zone coverage tradeoff")
    axes[0].grid(True, alpha=0.3)

    sc2 = axes[1].scatter(
        pareto_df["score_avg_response_time"],
        pareto_df["score_long_coverage"] * 100,
        c=pareto_df["w_long_coverage"], cmap="viridis", s=80, zorder=3,
    )
    plt.colorbar(sc2, ax=axes[1], label="Long-zone coverage weight")
    axes[1].set_xlabel("Avg response time (min)")
    axes[1].set_ylabel(f"Long-zone coverage ≤{long_t:.0f} min (%)")
    axes[1].set_title("Long-zone coverage vs response time")
    axes[1].grid(True, alpha=0.3)

    plt.suptitle(
        f"Pareto frontier — k={recommended_k} stations  "
        f"(response time weight fixed at {rt_weight})",
        fontsize=11,
    )
    plt.tight_layout()
    _maybe_save(fig, save_path)
    return fig
