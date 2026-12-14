# Fire Station Location Optimizer — User Guide

This guide is for anyone using the app after handoff. It covers everything from installing the app to refreshing the data and regenerating the proposed station layouts.

---

## What this is

A self-contained Windows application that lets you explore the station-placement feasibility study interactively. It bundles:

- The **viewer app** (a local web dashboard with maps, tables, and methodology).
- The **shipped findings** — pre-built maps and tables from the original study.
- Tools to **refresh the underlying data** when new dispatch logs arrive.
- An **optional** tool to re-run the modeling pipeline so the proposed layouts reflect the latest data.

No Python install, no command-line skills, and no internet connection are required to view the shipped findings.

---

## 1. First-time install

1. Double-click `FireStationOptimizer-Setup.exe`.
2. Click **Next** through the wizard. The default install location (`C:\Program Files\FireStationOptimizer\`) is fine. If you install to a different folder instead, the layout is the same — `python_dist\`, `app\`, `scripts\`, and the rest all land directly under whatever folder you choose.
3. When the wizard finishes, three shortcuts will appear in your Start Menu under the **Fire Station Location Optimizer** group:
   - **Fire Station Location Optimizer** — opens the viewer in your web browser.
   - **Refresh Incident Data** — re-runs the ETL on whatever data is in `RawInputData\`.
   - **Re-run Modeling** *(optional)* — regenerates the proposed station layouts from the current data.

That's it. The app is ready to use.

---

## 2. Daily use — viewing the findings

Click **Start Menu → Fire Station Location Optimizer**. A terminal window opens (leave it alone — closing it stops the app) and your default browser opens to `http://localhost:8501`.

The viewer has four pages, accessible from the left sidebar:

- **Home** — overview and which run combinations are available.
- **Compare Layout Options** — pick an Objective (Coverage / Balanced Response Time), a Constraint (Locked Primary Station / Unconstrained), and a number of stations. See the map, the station list, and per-district response times.
- **Historic vs Projected** — actual recorded response times alongside what each proposed layout would deliver.
- **Methodology** — plain-language explanation of how the model works.
- **Data Refresh** — when the underlying incident data was last updated.

The **recommended layout** for the original study is **Balanced Response Time (Locked Primary Station), 4 stations**. Open Compare Layout Options with those settings to see it.

When you're done, close the browser tab and close the terminal window to stop the app.

### How to read a station map

- **House icon (⌂)** — an existing fire station.
- **Star icon (★)** — a proposed new station location.
- **Heatmap** — recent incident density.
- **Coverage rings** — for each selected station, two isochrone bands:
  - Filled circles `● ● ●` along an inner ring = ≤6-minute short coverage boundary.
  - Hollow circles `○ ○ ○` along an outer ring = ≤8-minute long coverage boundary.

---

## 3. Refreshing the incident data

When new dispatch data arrives:

1. **Drop the new dispatch log** into `<install-dir>\RawInputData\`. The file name should match the existing pattern (e.g., `DispatchLogs-2027YTD.xlsx`). Keep the older files in place — the pipeline reads all of them.

2. **Click Start Menu → Fire Station Location Optimizer → Refresh Incident Data**. A terminal opens and runs for ~30 seconds. When it finishes you'll see:
   - `Saved: ModelInputData\incident_master.csv`
   - `Backup saved: ModelInputData\incident_master_YYYY-MM-DD.csv`

3. **Re-launch the app** to see the new "last refreshed" date on the Data Refresh page.

**Important:** Refreshing data updates the *historic* side of the app (the recorded response times). It does **not** update the proposed station layouts. To do that, see the next section.

### If something goes wrong

- **"ETL failed"** — the script printed an error message above the failure line. The most common cause is a new dispatch file whose column layout doesn't match the prior files (renamed columns, missing required column). Save the error message and the new file, and contact the study author.
- **No "last refreshed" date change in the app** — make sure you fully closed and re-launched the app. The browser tab alone doesn't pick up new data.

---

## 4. Re-running the modeling *(optional)*

The proposed station layouts shipped with the app are the original study's recommendations. If you want them to reflect a refreshed dataset, you can re-run the modeling.

**This is optional.** The shipped output is the original feasibility study; you don't need to re-run unless you've added significant new dispatch data and want updated recommendations.

### How to run it

1. Run the data refresh first (Section 3 above) so the model sees the latest data.
2. **Click Start Menu → Fire Station Location Optimizer → Re-run Modeling**.
3. A terminal opens and shows progress as the model runs. **This takes 5–30 minutes** depending on whether the road-network cache is warm. Don't close the window. The first run on a new computer may be on the longer side.
4. When it finishes, the maps in `Results\figures\` and the tables in `Results\tables\` will all be regenerated.
5. Re-launch the app (or refresh your browser if it's already open) to see the updated content.

### If something goes wrong

If the re-run errors out, or you don't like the updated outputs, **uninstall the app via Add/Remove Programs and reinstall it**. That restores everything to the original shipped baseline. Your incident data in `RawInputData\` is preserved across uninstalls.

---

## 5. Troubleshooting

- **The app doesn't open in the browser.** Sometimes a previous run leaves a stuck process. Close any open terminal windows from earlier launches and try the shortcut again. If that doesn't help, restart your computer.
- **You see an error in the terminal.** Take a screenshot or copy the text. The last few lines usually identify the problem. Send to the study author.
- **You need to start over.** Uninstall via Windows **Settings → Apps → Installed apps → Fire Station Location Optimizer → Uninstall**, then re-run the installer. This restores the original shipped maps, tables, and data.
- **You want to keep some refreshed data across a reinstall.** The installer leaves `RawInputData\` and `ModelInputData\` alone on uninstall by default. If you've added files there, they stay put.

---

## Where things live on disk

After installation, the install folder looks like this (default: `C:\Program Files\FireStationOptimizer\`):

```
FireStationOptimizer\
  app\                  ← viewer app
  python_dist\          ← bundled Python — leave alone
  modeling\             ← modeling package + notebook (developer convenience; Re-run Modeling uses the CLI)
  etl_pipeline\         ← ETL package (used by Refresh Incident Data)
  scripts\              ← the .bat files the shortcuts call
  RawInputData\         ← drop new dispatch logs here
  ModelInputData\       ← incident_master.csv lives here
  Results\
    figures\            ← HTML maps + PNG charts
    tables\             ← xlsx workbooks
  deliverables\
    User-Guide.md       ← this document
    Reading-Guide.md    ← findings walkthrough
    Index.html          ← static findings landing page
```

---

## Glossary

- **Coverage objective** — picks station locations that maximize the incident-weighted fraction of demand reachable within 6 minutes (short) and 8 minutes (long) total response time.
- **Balanced Response Time objective** — picks station locations that minimize the spread of per-district response times. Favors fair coverage across rural districts even at some cost to the average.
- **Locked Primary Station constraint** — forces the optimizer to include the primary station in its selection. Reflects the practical reality that the primary station is a fixed asset.
- **Unconstrained constraint** — no required station. A "starting from scratch" baseline.
- **k** — the number of stations in a proposed layout. Larger k always covers more but with diminishing returns.
- **Historic** — actual recorded dispatch-to-arrival times from past incidents.
- **Projected** — modeled response times under a proposed layout.
