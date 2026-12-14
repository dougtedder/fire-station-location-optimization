"""Fire Station Location Optimizer — viewer entry page.

Run from project root:
    streamlit run app/App.py
"""
from pathlib import Path

import pandas as pd
import streamlit as st

from data_access import (
    LOGO_PATH, constraints, incident_master_mtime, k_values_for, objectives,
)

st.set_page_config(
    page_title="Fire Station Location Optimizer",
    page_icon=str(LOGO_PATH),
    layout="wide",
)

col_logo, col_title = st.columns([1, 5])
with col_logo:
    if LOGO_PATH.exists():
        st.image(str(LOGO_PATH), width=160)
with col_title:
    st.title("Fire Station Location Optimizer")
    st.caption("Read-only viewer for the modeling outputs.")

st.markdown(
    """
This is a viewer for the station-placement feasibility study. Use the sidebar
to navigate between pages:

- **Compare Layout Options** — pick any objective, constraint, and number of
  stations to see the corresponding map, station list, and per-district response times.
- **Historic vs Projected** — actual recorded response times alongside what the
  proposed layouts would deliver.
- **Methodology** — how the model works: OpenStreetMap drive times, the
  experience modifier, and the optimizer.
- **Data Refresh** — when the incident data was last updated and how to refresh it.

All numbers come from the existing files in `Results/` — the app does not
re-run the optimizer or the ETL.
"""
)

st.divider()

col1, col2 = st.columns([2, 1])
with col1:
    st.subheader("Available run combinations")
    grid = pd.DataFrame(
        {c: [", ".join(str(k) for k in k_values_for(o, c)) for o in objectives()]
         for c in constraints()},
        index=objectives(),
    )
    grid.index.name = "Objective \\ Constraint"
    st.dataframe(grid, use_container_width=True)
    st.caption(
        "Each cell shows the station counts available for that combination. "
        "**Balanced Response Time** picks station locations that keep the "
        "worst-served district close to the best-served. **Coverage** "
        "maximizes the fraction of incidents reachable within target thresholds."
    )

with col2:
    st.subheader("Data status")
    mtime = incident_master_mtime()
    if mtime is None:
        st.warning("`ModelInputData/incident_master.csv` not found.")
    else:
        st.success(f"Incident data last refreshed: **{mtime:%Y-%m-%d %H:%M}**")
    st.markdown(
        "If new dispatch data has arrived since then, run "
        "`scripts\\RefreshData.bat` to regenerate the incident master file."
    )
