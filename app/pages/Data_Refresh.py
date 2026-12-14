"""Data status + instructions for refreshing the ETL when new dispatch logs arrive."""
import datetime as dt
from pathlib import Path

import streamlit as st

from data_access import LOGO_PATH, MODEL_INPUT_DIR, PROJECT_ROOT, incident_master_mtime

st.set_page_config(page_title="Data Refresh", page_icon=str(LOGO_PATH), layout="wide")
st.title("Data Refresh")

st.subheader("Current status")
mtime = incident_master_mtime()
master_path = MODEL_INPUT_DIR / "incident_master.csv"
if mtime is None:
    st.error(f"`{master_path}` not found. Run the ETL to produce it.")
else:
    age = dt.datetime.now() - mtime
    days = age.total_seconds() / 86400
    st.metric("Incident master last refreshed",
              f"{mtime:%Y-%m-%d %H:%M}",
              delta=f"{days:.0f} days ago" if days >= 1 else "today",
              delta_color="off")
    st.write(f"File: `{master_path}`")
    try:
        size_mb = master_path.stat().st_size / 1024 / 1024
        st.write(f"Size: **{size_mb:.1f} MB**")
    except OSError:
        pass

st.divider()
st.subheader("How to refresh")

st.markdown(
    """
**The Streamlit app does not refresh the data itself** — it only reads the
existing incident master file. To regenerate it after new dispatch data arrives:

1. Place the new dispatch-log file in `RawInputData/`. (It should match the
   naming pattern of the existing files, e.g., `DispatchLogs-2027YTD.xlsx`.)
2. Close this browser tab (you can reopen it later).
3. Stop the Streamlit app (the terminal window showing it).
4. Open the project folder and double-click **`scripts/RefreshData.bat`**.
5. Wait for the script to finish (about 30 seconds). It will print
   "Saved: ModelInputData/incident_master.csv" when done.
6. Re-launch the app via **`scripts/LaunchApp.bat`**.

The "Last refreshed" date on this page will then show the new time. The map
files and tables on the other pages don't refresh — those are the frozen
modeling outputs from the original feasibility study.
"""
)

st.subheader("Files in `ModelInputData/`")
if MODEL_INPUT_DIR.exists():
    rows = []
    for p in sorted(MODEL_INPUT_DIR.iterdir()):
        if p.is_file():
            mt = dt.datetime.fromtimestamp(p.stat().st_mtime)
            size_mb = p.stat().st_size / 1024 / 1024
            rows.append({"file": p.name, "size_MB": f"{size_mb:.2f}",
                         "modified": mt.strftime("%Y-%m-%d %H:%M")})
    if rows:
        import pandas as pd
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.write("(empty folder)")
else:
    st.warning("`ModelInputData/` folder not found.")
