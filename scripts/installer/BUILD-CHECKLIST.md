# Build & Handoff Checklist

This is the action list to take the project from "code changes landed" to "installer in the user's hands." Work through the steps top-to-bottom; each one is small. Skip nothing.

If something fails, fix it before moving on. The point of this checklist is that the user's first experience is boring.

---

## 0. Smoke-test the changes that just landed

These are quick local checks on what was just edited. No build steps yet.

- [ ] Open [deliverables/Index.html](../../deliverables/Index.html) in a browser. Click every link. Each one should resolve to a file that exists. Pay special attention to:
  - The `Reading-Guide.md` link in the top paragraph.
  - The two newly-added chart links: `candidates_vs_demand.png` and `k_sweep_unconstrained.png`.
  - The `../scripts/RefreshData.bat` link near the bottom.
- [ ] Open [deliverables/Reading-Guide.md](../../deliverables/Reading-Guide.md) in any markdown previewer. Confirm Section 3 shows ●/○ circles with 6/8-min thresholds (not L/S, not 5/9). Confirm Section 7 mentions `scripts\RerunModeling.bat` and the uninstall-to-restore safety net.
- [ ] Open [deliverables/User-Guide.md](../../deliverables/User-Guide.md). Read it cold as a user would. Note any phrasing that's confusing, any tool name that won't match what they see.

---

## 1. Verify the modeling re-run path

Confirm the .bat → `_rerun_modeling.py` → `python -m fire_station_modeling.cli run` chain produces the expected outputs end-to-end.

- [ ] From a fresh PowerShell window in the project root:
  ```powershell
  .\scripts\RerunModeling.bat
  ```
  Expect: "Using developer venv: .venv\Scripts\python.exe", then the CLI banner:
  ```
  ============================================================
  Fire Station Location Optimizer -- full modeling run
  ============================================================
  Loaded 15,318 incidents -> 1000 demand nodes
  Saved historic baseline: ...\historic_response_times.xlsx
  Candidates: 6 existing + 167 grid = 173 total
  Loaded cached matrix (1000, 173)
  Travel-time matrix: median raw 9.08 min -> adjusted 12.29 min (winter/weekday/morning_rush)
  Coverage locked Central sweep: recommended k=4 -> coverage_locked_central.xlsx
  Coverage unconstrained sweep: recommended k=5 -> coverage_unconstrained.xlsx
  Balanced locked Central sweep complete -> balanced_zone_response_times_locked_central.xlsx
  Balanced unconstrained sweep complete -> balanced_zone_response_times_unconstrained.xlsx
  Full modeling run complete.
  ```
  followed by the "Re-run complete" banner from the .bat. Takes ~5–10 min on a warm cache (matrix + osmnx).
- [ ] After it finishes, check `Results\figures\` and `Results\tables\` — every file's modified time should be within the last few minutes.
- [ ] Launch the app (`scripts\LaunchApp.bat`) and click through Compare Layout Options for a couple of k values. The maps should render normally. Numbers in Historic vs Projected should look reasonable.
- [ ] **If anything looks broken**, fix it in `modeling/src/fire_station_modeling/pipeline.py` (or the relevant module) *before* moving on. The notebook is a thin driver over the CLI now — it doesn't hold any modeling logic.

---

## 2. Verify the updated .bat files still work in dev mode

The .bat files were rewritten to prefer `python_dist\` and fall back to `.venv\`. Confirm the fallback path didn't regress.

- [ ] `scripts\LaunchApp.bat` — already tested in step 1. Re-run it cold once more, confirm it picks `.venv` and the app comes up.
- [ ] `scripts\RefreshData.bat` — run it. The ETL should complete in ~30 seconds and write a date-stamped backup CSV. Confirm `ModelInputData\incident_master.csv` mtime updated.

---

## 3. Commit the source changes

Get the latest source into git before building anything. The installer build artifacts (the .exe, the staging folder) stay out of git.

- [ ] `git status` — review the changed files. Notebook should be clean (nbstripout will handle it if not).
- [ ] Commit + push to `master`.

---

## 4. Install Inno Setup 6 on the build machine

One-time. If you've already done this, skip.

- [ ] Download Inno Setup 6 from <https://jrsoftware.org/isinfo.php>.
- [ ] Install with defaults. Default install path: `C:\Program Files (x86)\Inno Setup 6\`.
- [ ] Confirm: `& "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" /?` prints help.

---

## 5. Build the portable Python distribution

This is the bulky step. See [scripts/installer/README.md](README.md) for the full recipe; the short version:

- [ ] Run the Python 3.13 installer with "Customize installation."
  - Install location: `C:\PortableBuild\python_dist\`
  - **Uncheck** "Add Python to PATH."
  - **Uncheck** "Install for all users."
  - Disable the py launcher.
- [ ] Install project deps into that python_dist. **Three explicit installs, all non-editable** (no `-e` flag):
  ```powershell
  cd C:\PortableBuild\python_dist
  .\python.exe -m pip install --upgrade pip
  .\python.exe -m pip install --no-build-isolation "<project root>"
  .\python.exe -m pip install --no-build-isolation <project root>\etl_pipeline
  .\python.exe -m pip install --no-build-isolation <project root>\modeling
  ```
  Expect a few minutes; the first install pulls geopandas, osmnx, streamlit, jupyter, pulp, and everything else. The next two copy `fire_station_etl` and `fire_station_modeling` into `python_dist\Lib\site-packages\` as actual files.

  **Do NOT use `-e` (editable) here.** Editable installs leave `__editable__*.pth` files containing the build-machine's absolute path to the source, and those broken paths get shipped to the user's install where they don't resolve. Editable is correct for the dev `.venv` only.
- [ ] Smoke-test the bundled Python by running the CLI against it (this also pre-warms the osmnx cache):
  ```powershell
  cd <project root>
  C:\PortableBuild\python_dist\python.exe -m fire_station_modeling.cli run
  ```
  Expect a successful run (~5–30 min depending on cache). The CLI prints its own progress banner — same one you saw in step 1.

---

## 6. Stage the project tree

The installer reads from a staging folder, not from the live repo. Stage **into the same parent that already holds `python_dist\`** (`C:\PortableBuild\`) so the portable Python doesn't need to be copied separately.

- [ ] Copy the project into `C:\PortableBuild\`, excluding noisy directories *and* `python_dist` itself (so `/MIR` doesn't delete the Python tree you just built):
  ```powershell
  $src = "<project root>"
  $dst = "C:\PortableBuild"
  robocopy $src $dst /MIR `
      /XD .venv .git .github .claude __pycache__ "Results\FireStationOptimizer-Findings" `
          "modeling\notebooks\.ipynb_checkpoints" "RawInputData" python_dist `
      /XF "*.zip" "Scratch.ipynb" "*.pyc" ".gitignore" ".gitattributes"
  ```
  (`/MIR` mirrors the tree; the `/XD` and `/XF` flags drop excluded items. Note `python_dist` in the `/XD` list — without it, `/MIR` would treat the python_dist folder as "orphaned in the destination" and delete it.)
- [ ] Verify the staging tree by spot-checking required paths:
  ```powershell
  $req = "python_dist\python.exe","app\App.py","scripts\LaunchApp.bat",
         "scripts\RerunModeling.bat","modeling\notebooks\station_optimization.ipynb",
         "Results\figures\k_sweep.png","Results\tables\coverage_locked_central.xlsx",
         "ModelInputData\incident_master.csv","pyproject.toml"
  $req | ForEach-Object { Test-Path "$dst\$_" } # all True
  ```

---

## 7. Export the user-facing markdown to PDF

The installer ships PDFs (the user won't open .md). Use the VS Code **Markdown PDF** extension:

- [ ] Install the extension: open VS Code → Extensions panel → search `yzane.markdown-pdf` → Install.
- [ ] Open `deliverables\User-Guide.md` in VS Code → right-click in the editor → **Markdown PDF: Export (pdf)**. The .pdf lands next to the .md.
- [ ] Repeat for `deliverables\Reading-Guide.md`.
- [ ] Copy both PDFs into the staging folder's `deliverables\`:
  ```powershell
  Copy-Item <project root>\deliverables\*.pdf `
            C:\PortableBuild\deliverables\ -Force
  ```

---

## 8. Build the installer .exe

- [ ] From the project root:
  ```powershell
  .\scripts\installer\build.ps1 -StagingRoot C:\PortableBuild
  ```
- [ ] Expect output: `scripts\installer\Output\FireStationOptimizer-Setup-YYYY-MM-DD.exe`, somewhere in 150–300 MB.
- [ ] If ISCC errors out: read the message. Most failures are a missing path in the staging tree — fix and re-run.

---

## 9. Test the installer

Install to a custom location on the dev machine — this exercises the relocatable-install requirement (the user's path may differ from the default) and is the fastest way to verify end-to-end behavior. Then walk through the verification flow.

- [ ] Run the .exe. On the "Select Destination Location" page, change the path from the default to `C:\FSO-Test\`. Click through the rest of the wizard with defaults.

### Verification flow
- [ ] Start Menu → **Fire Station Location Optimizer** → browser opens to the dashboard.
- [ ] Click through all four pages (Home, Compare Layout Options, Historic vs Projected, Methodology, Data Refresh). Every map renders, every table populates.
- [ ] Close the app (close terminal + browser tab).
- [ ] Drop one of the existing dispatch logs from `RawInputData/` into `C:\FSO-Test\RawInputData\`.
- [ ] Start Menu → **Refresh Incident Data**. Wait ~30 sec. Confirm "Refresh complete." Confirm `C:\FSO-Test\ModelInputData\incident_master.csv` mtime updated.
- [ ] Re-launch the app. Data Refresh page shows the new timestamp.
- [ ] Start Menu → **Re-run Modeling (Optional)**. Wait 5–30 min. Confirm "Re-run complete." Confirm `C:\FSO-Test\Results\figures\` and `Results\tables\` mtimes updated.
- [ ] Re-launch the app. Maps and tables reflect the regeneration.
- [ ] **Sanity uninstall**: Settings → Apps → Fire Station Location Optimizer → Uninstall. Confirm Start Menu shortcuts gone. Confirm `C:\FSO-Test\` still exists and contains only `RawInputData\` + `ModelInputData\` (preserved on purpose).

---

## 10. Ship to End User

- [ ] Transfer `FireStationOptimizer-Setup-YYYY-MM-DD.exe` to the user — USB stick, shared drive, OneDrive link, whatever's easiest.
- [ ] Send a short note pointing to the User Guide PDF (which the installer auto-opens on first install) and noting the optional Re-run Modeling step.
- [ ] Keep a copy of the .exe somewhere safe for re-issue.

---

## Gotchas to watch for

- **nbstripout pre-commit hook** strips notebook outputs on commit. If you re-ran the notebook locally, `git status` will show the notebook as modified — that's normal, just commit alongside.
- **The installer overwrites `python_dist\` on uninstall** (intentional — see `[UninstallDelete]` in the .iss). Don't put user-modified files there.
- **`ModelInputData\incident_master.csv` ships with `onlyifdoesntexist`** so a reinstall after a refresh doesn't clobber the user's refreshed data. Verify this behaves the way you expect during the uninstall sanity check.
- **Inno Setup needs admin to install to `Program Files`**. the user will see a UAC prompt on first install — that's expected, not a bug.
- **The .exe is unsigned**. SmartScreen will warn the user on first run. They click "More info" → "Run anyway." If you want to eliminate that, code-signing is a separate purchase (~$200/yr, not worth it for a one-shot deployment).
