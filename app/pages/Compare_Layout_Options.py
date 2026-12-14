"""Compare any (Objective, Constraint, k) combination — map + station list + zone RT."""
from pathlib import Path

import streamlit as st

from data_access import (
    LOGO_PATH, comparison_display_df, constraints, k_values_for, list_xlsx_sheets,
    load_map_html, load_sheet, map_path_for, objectives, xlsx_path_for,
)
from fire_station_modeling.config import DEFAULT_CONFIG

st.set_page_config(page_title="Compare Layout Options", page_icon=str(LOGO_PATH), layout="wide")
st.title("Compare Layout Options")
st.caption("Pick any combination of objective, constraint, and station count.")

with st.sidebar:
    st.header("Selection")
    objective = st.radio("Objective", objectives(), index=1)  # default Balanced
    constraint = st.radio("Constraint", constraints(), index=0)  # default Locked
    ks = k_values_for(objective, constraint)
    # Preserve the prior k selection across Objective/Constraint toggles when
    # the same k exists in the new list; otherwise fall back to the lowest.
    prev_k = st.session_state.get("compare_k")
    default_k_idx = ks.index(prev_k) if prev_k in ks else 0
    k = st.selectbox("Number of Stations", ks, index=default_k_idx)
    st.session_state["compare_k"] = k

st.subheader(f"{objective} — {constraint} — # of Stations: {k}")

# --- Map ---
mp = map_path_for(objective, constraint, k)
html = load_map_html(str(mp))
if html is None:
    st.warning(
        f"Map file not found: `{mp.name}`. This combination may not have been exported."
    )
else:
    st.components.v1.html(html, height=700, scrolling=False)

# --- Companion tables ---
xlsx = xlsx_path_for(objective, constraint)
if not Path(xlsx).exists():
    st.info("No xlsx tables for this combination.")
    st.stop()

sheets = list_xlsx_sheets(str(xlsx))

with st.expander("Station list (proposed locations)", expanded=True):
    if "Stations" in sheets:
        df = load_sheet(str(xlsx), "Stations")
        if "# of Stations" in df.columns:
            df_k = df[df["# of Stations"] == k]
            st.dataframe(df_k if not df_k.empty else df, use_container_width=True,
                         hide_index=True)
        else:
            st.dataframe(df, use_container_width=True, hide_index=True)
    else:
        st.write("(no Stations sheet in this workbook)")

with st.expander("Historic vs Projected response times", expanded=True):
    if "Historic vs Projected" in sheets:
        df = load_sheet(str(xlsx), "Historic vs Projected")
        if "# of Stations" in df.columns:
            df = df[df["# of Stations"] == k]
        display_styler = comparison_display_df(df, DEFAULT_CONFIG)
        st.dataframe(display_styler, use_container_width=True, hide_index=True)
    else:
        st.write("(no Historic vs Projected sheet in this workbook)")
