# Installer Build — Dev Notes

This folder builds `FireStationOptimizer-Setup-YYYY-MM-DD.exe` — the single-file Windows installer shipped to the end user. The user-facing instructions live in `deliverables/User-Guide.md`; this README is the dev-side recipe for producing the .exe.

## One-time setup on the build machine

1. **Install Inno Setup 6** from <https://jrsoftware.org/isinfo.php>. Default install path is `C:\Program Files (x86)\Inno Setup 6\`. The compiler is `ISCC.exe`.

2. **Install Python 3.13 to a *private* directory** — not the system Python. Detailed walk-through:

   1. **Download the installer.** Open <https://www.python.org/downloads/windows/>. **Do NOT use the big "Latest Python 3 Release" button at the top** — it currently points at Python 3.14, which the project does not yet support (`pyproject.toml` pins `>=3.13,<3.14`). Instead, scroll down to **"Looking for a specific release?"**, find the most recent **3.13.x** row (e.g., 3.13.7), click **Download**, then on the release page grab **"Windows installer (64-bit)"** under *Files*. The file name will be `python-3.13.x-amd64.exe`.

      > **If you accidentally installed 3.14 first**: open Windows **Settings → Apps → Installed apps**, find `Python 3.14.x (64-bit)`, uninstall it, then `Remove-Item -Recurse -Force C:\PortableBuild\python_dist` to clean up the folder. Then return to step 1 and download a 3.13.x release.

      > **If you already have Python 3.13 installed** and re-running the installer shows a *Modify / Repair / Uninstall* dialog: cancel out — do NOT click any of those (they'd touch your existing install). Check your current patch with `py -3.13 --version`, then download a **different 3.13.x patch version** from python.org. The Windows Installer engine treats each patch version as a separate product, so the new installer will start fresh instead of offering maintenance. Any 3.13.x patch satisfies `pyproject.toml`.

   2. **Launch the installer** (double-click the .exe).

   3. **Welcome screen** — both bottom checkboxes stay **unticked**:
      - ☐ Use admin privileges when installing py.exe
      - ☐ Add python.exe to PATH

      Click **Customize installation** (NOT Install Now).

   4. **Optional Features** page — leave all five boxes at defaults:
      - ☑ Documentation
      - ☑ pip
      - ☑ tcl/tk and IDLE
      - ☑ Python test suite
      - ☑ py launcher (and ☐ "for all users" stays unticked)

      Click **Next**.

   5. **Advanced Options** page — this is the page that matters:
      - ☐ Install Python 3.13 for all users — leave **unticked**
      - ☐ Add Python to environment variables — leave **unticked**
      - ☑ **Precompile standard library** — **tick this** (default is unticked)
      - Other checkboxes (Associate files with Python, Create shortcuts, download symbols/debug binaries): leave at defaults

      At the bottom, **Customize install location** — replace the default path with:
      ```
      C:\PortableBuild\python_dist
      ```

      Click **Install**. No UAC prompt (per-user install).

   6. **Wait for installation** (1–2 minutes, plus a couple of minutes for "Precompile standard library").

   7. **Setup was successful** screen — click **Close**. Ignore the "Disable path length limit" link.

   8. **Verify** in a fresh PowerShell window:
      ```powershell
      C:\PortableBuild\python_dist\python.exe --version
      ```
      Expect `Python 3.13.x`.

   9. **Confirm isolation** — `Get-Command python` should NOT resolve to `C:\PortableBuild\python_dist\python.exe`. Our portable Python must remain off PATH.

   Result: a self-contained Python tree at `C:\PortableBuild\python_dist\` with no system entanglement.

   **If something went wrong** (accidentally ticked "Add to PATH", picked the wrong location, etc.): open Windows **Settings → Apps → Installed apps**, find the Python 3.13.x patch you just installed, uninstall it, and re-run the installer.

3. **Install all project deps into that python_dist**. Three pip installs, **all non-editable** (no `-e` flag):
   ```powershell
   cd C:\PortableBuild\python_dist
   .\python.exe -m pip install --upgrade pip
   .\python.exe -m pip install --no-build-isolation "<project root>"
   .\python.exe -m pip install --no-build-isolation <project root>\etl_pipeline
   .\python.exe -m pip install --no-build-isolation <project root>\modeling
   ```
   What each does:
   - **Root project** (`[dev]` extras): installs all third-party dependencies — `pandas`, `numpy`, `osmnx`, `pulp`, `streamlit`, etc. — plus `jupyter`/`nbconvert`/`ipykernel` for anyone who wants to run `station_optimization.ipynb` interactively from the installed copy. The root pyproject.toml declares `packages = []` (no first-party code), so this step alone doesn't install `fire_station_etl` or `fire_station_modeling`.
   - **`etl_pipeline/`**: copies the `fire_station_etl` package into `python_dist\Lib\site-packages\fire_station_etl\` (used by `RefreshData.bat`).
   - **`modeling/`**: copies the `fire_station_modeling` package into `python_dist\Lib\site-packages\fire_station_modeling\` (used by `RerunModeling.bat` via `python -m fire_station_modeling.cli run`).

   The `[dev]` extra is optional — drop it if you want a leaner installer. The two sub-package installs are **required**; without them the Start Menu shortcuts will fail at runtime.

   **CRITICAL — do NOT use `-e` (editable) for these installs.** Editable installs in `python_dist` leave `__editable__*.pth` files containing the build machine's absolute paths (e.g., `<project root>\modeling\src`). Those broken paths ship inside the installer and don't resolve on the user's machine, breaking `import fire_station_modeling` at runtime. `--no-build-isolation` is fine to keep — it tells pip to use the setuptools we explicitly installed instead of spinning up an isolated build env (the embeddable Python's site config makes isolation fragile). Editable mode is correct for the dev `.venv` only; `scripts/setup_venv.ps1` uses it there for live source iteration.

4. **(Optional) Register a `python3` ipykernel inside python_dist** — only needed if you want the notebook to be runnable from the installed copy. the user's `RerunModeling.bat` does not use Jupyter; it goes straight to the CLI.
   ```powershell
   .\python.exe -m ipykernel install --prefix=. --name=python3 --display-name="Fire Station Location Optimizer"
   ```
   This writes the kernelspec inside `python_dist\share\jupyter\kernels\python3\` so it travels with the installer.

5. **(Optional) Pre-warm the osmnx cache** so the user's first `RerunModeling` run works offline. From the project root:
   ```powershell
   C:\PortableBuild\python_dist\python.exe -m fire_station_modeling.cli run
   ```
   The osmnx HTTP cache lands in a `cache/` folder next to the CLI invocation directory. Verify it persists by re-running with the network disabled — if it still completes, the cache is portable.

## Each build

1. **Stage the project tree directly into `C:\PortableBuild\`** — the same parent that already holds `python_dist\` from step 2. This avoids copying python_dist a second time. The expected staging layout is:

   ```
   C:\PortableBuild\
     python_dist\          ← already in place from steps 2-4 above
     app\
     scripts\
       LaunchApp.bat
       RefreshData.bat
       RerunModeling.bat
       installer\          ← contains FireStationOptimizer.iss and this file
     etl_pipeline\
     modeling\             ← include station_optimization.ipynb, exclude Scratch.ipynb
     Results\
       figures\            ← shipped baseline maps + PNG charts
       tables\             ← shipped baseline xlsx workbooks
     ModelInputData\
       incident_master.csv ← shipped baseline (will not overwrite if user has refreshed)
     deliverables\
       User-Guide.pdf      ← exported from User-Guide.md
       Reading-Guide.pdf   ← exported from Reading-Guide.md
       Index.html
     pyproject.toml
   ```

   **Exclude from the copy**: `.venv/`, `.git/`, `__pycache__/`, `Results/FireStationOptimizer-Findings*/`, the standalone bundle zips, `modeling/notebooks/Scratch.ipynb`, all other `*.ipynb` scratch files, `RawInputData/` source data (let the user drop their own), and `python_dist/` itself (otherwise `robocopy /MIR` will delete it as an orphan).

   Recommended: `robocopy <project root> C:\PortableBuild /MIR /XD .venv .git .github .claude __pycache__ "Results\FireStationOptimizer-Findings" "modeling\notebooks\.ipynb_checkpoints" RawInputData python_dist /XF "*.zip" "Scratch.ipynb" "*.pyc" ".gitignore" ".gitattributes"` — see `scripts/installer/BUILD-CHECKLIST.md` step 6 for the exact PowerShell incantation.

2. **Export the user-facing markdown to PDF**. From the project root:
   ```powershell
   # If pandoc is installed:
   pandoc deliverables\User-Guide.md -o deliverables\User-Guide.pdf
   pandoc deliverables\Reading-Guide.md -o deliverables\Reading-Guide.pdf
   ```
   Or open the `.md` in Word / Google Docs and Save As PDF. Either way, the PDFs need to exist in the staging folder before running the installer.

3. **Run the build script**:
   ```powershell
   .\scripts\installer\build.ps1 -StagingRoot C:\PortableBuild
   ```
   Output: `scripts\installer\Output\FireStationOptimizer-Setup-YYYY-MM-DD.exe`. Expected size: 150-300 MB.

4. **Test on a clean Windows VM** (no system Python installed). See the verification section of the deployment plan.

## Iterating

If you change anything in `scripts/`, `app/`, `etl_pipeline/`, `modeling/`, or `deliverables/`, you need to re-stage and re-build. `python_dist\` only needs rebuilding when `pyproject.toml` dependencies change.

## Troubleshooting

- **"ISCC.exe not found"** — pass `-IsccPath` explicitly to `build.ps1`.
- **"Missing required staging path: ..."** — fix the staging tree to match the layout above. Don't try to fight the script.
- **Installer exits without writing the .exe** — read the ISCC output above the failure. The most common cause is a `[Files]` entry pointing at a file/dir that doesn't exist in the staging tree.
- **Installer is huge (>500 MB)** — something didn't get excluded. Check that `python_dist\` doesn't contain a leftover `.git/`, `__pycache__/`, or a duplicate copy of the project tree.
