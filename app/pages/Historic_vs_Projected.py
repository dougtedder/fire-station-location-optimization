"""Historic dispatch-to-arrival times alongside projected times under proposed layouts."""
from pathlib import Path

import pandas as pd
import streamlit as st

from data_access import (
    LOGO_PATH, TABLES_DIR, comparison_display_df, constraints, k_values_for, list_xlsx_sheets,
    load_sheet, objectives, xlsx_path_for,
)
from fire_station_modeling.config import DEFAULT_CONFIG

st.set_page_config(page_title="Historic vs Projected", page_icon=str(LOGO_PATH), layout="wide")
st.title("Historic vs Projected Response Times")
st.caption("Actual recorded response times vs what the proposed layouts would deliver.")

# --- Historic baseline ---
st.subheader("Historic baseline (all districts)")
hist_path = TABLES_DIR / "historic_response_times.xlsx"
if hist_path.exists():
    st.dataframe(load_sheet(str(hist_path), "Historic"), use_container_width=True)
    st.caption(
        "Dispatch-to-arrival time in minutes, from `first_unit_travel_time_min + "
        "turnout_time_sec/60` in `incident_master.csv`. Districts with mutual-aid "
        "zones or missing arrival timestamps are excluded."
    )
else:
    st.warning(f"Historic baseline file not found: {hist_path.name}")

st.divider()

# --- Per-run comparison ---
st.subheader("Comparison by proposed layout")

with st.sidebar:
    st.header("Selection")
    objective = st.radio("Objective", objectives(), index=1)  # default Balanced
    constraint = st.radio("Constraint", constraints(), index=0)  # default Locked
    ks = k_values_for(objective, constraint)
    options = ["All"] + [str(x) for x in ks]
    # Preserve the prior k_sel across Objective/Constraint toggles when the
    # same option still exists; otherwise fall back to the lowest k (not "All").
    # "All" remains valid across every combination so it always persists.
    prev_k_sel = st.session_state.get("historic_k_sel", "All")
    if prev_k_sel in options:
        default_idx = options.index(prev_k_sel)
    else:
        default_idx = 1 if ks else 0  # first specific-k option, or "All" if ks is empty
    k_sel = st.selectbox("Number of Stations", options, index=default_idx)
    st.session_state["historic_k_sel"] = k_sel

xlsx = xlsx_path_for(objective, constraint)
if not Path(xlsx).exists():
    st.warning(f"xlsx not found: {Path(xlsx).name}")
    st.stop()

sheets = list_xlsx_sheets(str(xlsx))
if "Historic vs Projected" not in sheets:
    st.warning(f"`Historic vs Projected` sheet not present in {Path(xlsx).name}.")
else:
    df = load_sheet(str(xlsx), "Historic vs Projected")
    if "# of Stations" in df.columns:
        if k_sel == "All":
            df = df[df["# of Stations"].isin(ks)]
        else:
            df = df[df["# of Stations"] == int(k_sel)]
    st.dataframe(comparison_display_df(df, DEFAULT_CONFIG), use_container_width=True, hide_index=True)
    st.caption(
        "`delta_mean` = projected mean − historic mean (negative means the "
        "proposed layout is faster than today). `delta_p90` is the same for the "
        "90th percentile — a key fairness metric for the worst-served calls."
    )

    # Bar chart per district for a single station count
    if "zone" in df.columns and "hist_mean" in df.columns and "proj_mean" in df.columns:
        all_df = load_sheet(str(xlsx), "Historic vs Projected")
        if "# of Stations" in all_df.columns:
            focus_k = int(k_sel) if k_sel != "All" else min(ks)
            chart_df = all_df[(all_df["# of Stations"] == focus_k) & (all_df["zone"] != "Overall")][
                ["zone", "hist_mean", "proj_mean"]
            ]
            if not chart_df.empty:
                if k_sel == "All":
                    st.info(f"Bar chart shows # of Stations: {focus_k}. Pick a specific count above to switch.")
                chart_df = chart_df.set_index("zone")
                chart_df.columns = ["Historic mean", "Projected mean"]
                st.bar_chart(chart_df, stack=False)
