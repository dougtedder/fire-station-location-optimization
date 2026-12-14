# Reading Guide
## Fire Station Location Optimizer Findings

This short guide walks through what each piece of the bundle shows and how to read it. It's intended for the user, town leadership, and council reviewers.

---

## 1. The four "run types"

The study evaluates two optimizer objectives, each in two constraint variants:

- **Coverage (locked)** — *"Holding the primary station, where else should stations be to cover the most calls within target response times?"* Threshold-based; counts incidents reachable in ≤6 min (short) and ≤8 min (long) total response time.
- **Coverage (unconstrained)** — Same question, but without requiring the primary station to stay. Shows what an ideal layout would look like if we ignored the cost of moving.
- **Balanced Response Time (locked)** — *"Holding the primary station, where should new stations go so the worst-served district is as close as possible to the best-served?"* Prioritizes fairness across districts while still driving the average down.
- **Balanced Response Time (unconstrained)** — Same, without the primary station lock.

The **locked** variants are the practically relevant ones — moving the primary station isn't on the table. The unconstrained variants are sanity-check baselines.

---

## 2. What "# of Stations" means

This is the count of stations in a proposed layout. The study evaluates 3, 4, 5, and 6 stations (with Coverage runs also showing 1 station for context). Larger station counts always cover more — but each additional station has a cost. The `k_sweep.png` chart in the **Charts/** folder shows how coverage and average response time improve as stations are added; the inflection point is where adding another station starts to pay off less.

---

## 3. How to read a station map

Open any file in **Maps/** in a browser. You'll see:

- **House icon (⌂)** — an existing fire station.
- **Star icon (★)** — a proposed new station location.
- **Incident heatmap** — recent call density.
- **Coverage rings** — for each selected station, two isochrone bands:
  - Hollow circles (`○ ○ ○`) along an outer ring = the ≤8-minute **long** coverage boundary.
  - Filled circles (`● ● ●`) along an inner ring = the ≤6-minute **short** coverage boundary.
- **Hover** on any ring shows the threshold in minutes.

The station-color of a ring matches the station that produces it, so overlapping coverage is easy to spot.

---

## 4. How to read the `Historic vs Projected` sheet

Each multi-sheet xlsx workbook in **Tables/** contains a sheet named **Historic vs Projected**. Its columns:

| Column | Meaning |
|---|---|
| `# of Stations` | Number of stations in this layout |
| `zone` | District (1–6) or "Overall" |
| `n_hist` | Count of actual historic incidents in that district |
| `hist_mean`, `hist_p50`, `hist_p75`, `hist_p90` | Statistics on **actual recorded** dispatch-to-arrival times (minutes) |
| `n_virt` | Count of virtual incidents at the demand-node level — used for weighting projected stats |
| `proj_mean`, `proj_p50`, `proj_p75`, `proj_p90` | Same statistics, but **projected** under the proposed layout |
| `delta_mean` | `proj_mean − hist_mean`. **Negative is good** — the proposed layout is faster than today. |
| `delta_p90` | Same as delta_mean but for the 90th percentile — a fairness metric for the worst-served calls. |

For the user: scan the `delta_mean` column for any zone where it's positive — that district would see slower average response under the proposed layout, and the recommendation should address that explicitly.

---

## 5. How to read the `Stations` sheet

Lists which existing stations the layout reuses and where any **new** sites would go.

- A cell with a name like `the primary station` means the layout picks the existing station.
- A cell with coordinates like `XX.XXXXXX, YY.YYYYYY` means a new site, identified by lat/lon.
- The proximity threshold for "reuse" is 1 km — any selected coordinate within 1 km of an existing station is labeled with that station's name rather than as a new site.

---

## 6. The recommended layout

Open `Maps/balanced_zone_response_times_locked_central_4_stations.html` first. The four selected sites under the Balanced Response Time (locked) objective with 4 stations are:

- The primary station (mandatory in the locked run)
- Two new sites or reused existing-station locations selected to minimize average response time across the town
- One additional site selected to bring up the worst-served district

The `Historic vs Projected` sheet in `balanced_zone_response_times_locked_central.xlsx` shows the per-district impact: which districts see a meaningful improvement, which stay roughly the same, and which (if any) would see a slight regression. Read this together with the map.

---

## 7. Refreshing the underlying data

The findings here reflect dispatch data current through the end of the last reporting period. If new incident data has arrived since, run `scripts\RefreshData.bat` in the `scripts/` folder of this install. That will update `incident_master.csv` and the historic side of the Streamlit app. To also regenerate the proposed station layouts so they reflect the latest data, run `scripts\RerunModeling.bat` (optional; 5–30 min). If anything goes wrong, uninstalling and reinstalling restores the original shipped baseline.

---

## Methodology

The model takes the road network of the service area (from OpenStreetMap) and computes, for any candidate station location, the minimum drive time to a 1-km grid of demand points covering the town. Because raw road-network drive times systematically under-predict real responses, the model applies an "experience modifier" — a multiplier fit from historical dispatch-to-arrival data, segmented by season, day type, and time of day, with a small additional premium for town-centre zones. The result is a drive-time matrix that closely matches observed reality (see `drive_time_validation_post.png`).

Given this matrix and a target number of stations `k`, the optimizer (a linear programming solver) chooses the `k` locations that best meet the run-type's objective. Adding a fixed 120 s turnout time (uniform across all call types) gives the full dispatch-to-arrival projected response time, which is what's compared against historic.
