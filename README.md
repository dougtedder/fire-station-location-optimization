# Fire Station Location Optimizer

Portfolio project demonstrating end-to-end facility-location optimization for fire-station placement decisions. Takes raw CAD/dispatch data, calibrates drive times against real-world response records, and solves for the station layout (number and locations) that best meets a department's response-time goals.

## Purpose

- **Data.** A re-runnable, config-driven ETL that processes whatever incident exports are in the input folder: five report types over six years, including headerless vendor files. It maps each source's columns to one canonical schema and joins records across files on incident number and secondary keys, producing a **19,520-incident master dataset**.
- **Model.** Station siting formulated as a mixed-integer program (PuLP) — a hybrid of maximal-coverage and p-median objectives with big-M linearization, locked-site constraints, and selectable goals (maximum coverage vs. balanced response time across districts). Drive-time matrices for **174 candidate sites** computed with Dijkstra on an OSMnx road graph, then calibrated against **7,073 historical calls** to reduce the actual-to-modeled median ratio from **1.26× to 0.93×**.
- **Result.** Swept 1–6 station layouts for each configured goal; the recommended **4-station layout raises town-wide EMS coverage to ~95%**. Delivered as a Streamlit app plus one-click refresh and re-run scripts so the department can update results with new data.


## Project goals

- Ingest multiple yearly source files with overlapping and source-specific fields.
- Standardize inconsistent column names into one canonical schema.
- Support source-specific parsing rules, including files with no headers.
- Keep transformation and imputation decisions centralized via config
- Make the workflow runnable both from Jupyter notebooks and from the command line.
- Spatial analytics: OSM road-graph loading via `osmnx`, parallel Dijkstra for candidate-to-demand travel-time matrices, incident clustering for demand aggregation.
- Operations research: LP formulations in `pulp` for p-center (minimax equity), set-covering (coverage maximization), and weighted multi-objective solves — with and without a locked "primary station" constraint.
- Calibration: fits an experience-modifier multiplier against observed dispatch-to-arrival times, segmented by season / day-type / time-of-day, so the model's projected times match reality.
- Deliverable UX: a Streamlit viewer app for scenario comparison, a packaged Windows installer (Inno Setup) with Start Menu shortcuts and a portable bundled Python, and generated maps/tables that open with no install.

## Results
 
 - Recommended an optimal layout based on diminishing response time gains
 - Provided interactive tool to evaluate number of stations against multiple goal types (maximum demand covered, balanced jurisdictional response time, fixed or not fixed stations)

### Sample Figures
![Evaluation of Drive-Time Model Against Historic Calls](docs/drive_time_kde_post.png)
![4 Station Coverage Maximization with Fixed Central Station](docs/Non-Interactive-Example-4Stations-FixedCentralStation.png)
![4 Station Balanced Coverage with No Fixed Central Station](docs/Non-Interactive-Example-4Stations-Balanced-Unconstrained.png)
![5 Station Balanced Coverage with Fixed Central Station](docs/Non-Interactive-Example-5Stations-Balanced-FixedCentralStation.png)


## Repo layout

```
.
├── RawInputData/              # Drop CAD/dispatch source files here (gitignored)
├── ModelInputData/            # Standardized incident_master.csv lands here (gitignored)
├── Results/
│   ├── figures/               # Generated maps (HTML) + charts (PNG)
│   └── tables/                # Generated xlsx workbooks
│
├── etl_pipeline/
│   └── src/fire_station_etl/  # Extraction + schema standardization package
├── modeling/
│   ├── src/fire_station_modeling/  # Coverage LP, p-center, experience modifier, scenarios
│   └── notebooks/             # station_optimization.ipynb driver
├── eda/
│   └── notebooks/             # Exploratory analysis of the master dataset
├── app/                       # Streamlit viewer app
├── scripts/
│   ├── setup_venv.ps1         # One-shot venv + kernel setup
│   ├── LaunchApp.bat          # Launches the Streamlit viewer
│   ├── RefreshData.bat        # Re-runs ETL on current RawInputData/
│   ├── RerunModeling.bat      # Re-runs the modeling pipeline end-to-end
│   └── installer/             # Inno Setup script for the Windows installer
├── deliverables/
│   ├── Index.html             # Landing page linking out to maps and tables
│   ├── Reading-Guide.md       # How to interpret the deliverable
│   └── User-Guide.md          # Installer-side user guide
├── pyproject.toml             # Root project (installs all three subpackages + deps)
└── .gitignore
```

## Quick start

Requires **Python 3.13** (pyproject pins `>=3.13,<3.14`).

```powershell
# From the repo root:
.\scripts\setup_venv.ps1
```

This creates `.venv`, installs all dependencies, registers the `fire-station-313` Jupyter kernel, and editable-installs both `fire_station_etl` and `fire_station_modeling` so notebooks can import them without `sys.path` tricks.

Then, to run the pipeline end-to-end on a provided CAD export:

```powershell
# 1. Drop one or more dispatch/CAD files into RawInputData/
# 2. Standardize to incident_master.csv:
python -m fire_station_etl.cli build-master

# 3. Run the modeling pipeline (produces maps + tables in Results/):
python -m fire_station_modeling.cli run

# 4. Explore interactively:
.\scripts\LaunchApp.bat
```

The first `run` takes 5–30 minutes depending on how much of the OSM road graph and travel-time matrix needs computing from scratch; subsequent runs reuse the on-disk `cache/`.

## Configuring for a different service area

Three things need to change to apply this to a municipality other than the shipped Gorham demo:

1. **`DEFAULT_PLACE`** in `modeling/src/fire_station_modeling/isochrones.py` — any OSM-queryable place string (e.g. `"Scarborough, Maine, USA"`).
2. **`EXISTING_STATIONS`** in `modeling/src/fire_station_modeling/config.py` — the real lat/lon of each existing station in the service area. Keys must match the `station` column in the CAD data.
3. **ETL config** in `etl_pipeline/src/fire_station_etl/config.py` — file patterns, column mappings, and canonical schema will likely need adjustment for a different CAD vendor's export format.

The rest of the pipeline is data-driven and should work without code changes.

## What ships in the installer

`scripts/installer/` builds `FireStationOptimizer-Setup-YYYY-MM-DD.exe` — a single-file Windows installer that drops a self-contained Python distribution, the Streamlit app, and the shipped maps/tables onto a machine with no prior Python install required. Build recipe: `scripts/installer/README.md`.

## Acknowledgments
Developed as a project for a local fire department with David Patterson, James Wooden, Georgette Otieno and Lillian Lema, who co-authored the report and presentation. All code for the project was written by Douglas Tedder.