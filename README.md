# XPS Plot — XPS Analysis Workstation

A CasaXPS-inspired X-ray Photoelectron Spectroscopy (XPS) analysis application with full Light/Dark themes, interactive peak handles, C 1s charge calibration, multi-format import/export, and a curated oxide/compound chemical-state database.

## Run Locally
From the project folder:
```bash
pip install -r requirements.txt
python3 xpslab.py                    # starts the local server and opens your browser
python3 xpslab.py path/to/file.vms   # opens a file directly on startup
```
Optional: install an `xpslab` command (a symlink to this checkout, default `~/.local/bin`):
```bash
scripts/install-launcher.sh          # or: scripts/install-launcher.sh /some/other/bin
xpslab                               # then run from anywhere
xpslab path/to/file.vms
```
**Open by path** (the *Open Path* button, and `xpslab file.vms`) only works when the server listens on `127.0.0.1`/`localhost`.
It is disabled on public hosts (Render, Hugging Face, `--host 0.0.0.0`) and only reads XPS data extensions; use *Open Files* or drag-and-drop there.
Set `XPSLAB_MO3D_VMS=/path/to/Mo3d.vms` to use a real Mo 3d file for the `mo_oxide` demo (otherwise a synthetic spectrum is used).

## Deploy Online (Free from GitHub)
XPS Plot supports **zero-backend GitHub Pages** (in-browser WebAssembly Python via Pyodide) as well as native Python/Docker cloud hosts:

- **GitHub Pages (zero external host):**
  1. In your GitHub repo (`samimh97/xpsplot`), go to **Settings → Pages**.
  2. Set **Source** to **Deploy from a branch**, select **`main`** and **`/ (root)`**, and click **Save**.
  3. Open `https://samimh97.github.io/xpsplot/` — the first load automatically initializes `numpy`, `scipy`, and `olefile` in your browser via Pyodide (~10s).
- **Render (Blueprint / Python Web Service):**
  1. Connect your `xpsplot` GitHub repository at [dashboard.render.com](https://dashboard.render.com).
  2. Render detects `render.yaml` (`pip install -r requirements.txt` and `python3 xpslab.py --host 0.0.0.0 --no-browser`) and gives you a public `https://*.onrender.com` URL.
- **Hugging Face Spaces (Docker):**
  1. Create a new **Docker** Space at [huggingface.co/new-space](https://huggingface.co/new-space).
  2. Push this repo (includes `Dockerfile`, which listens on port `7860`).

## Supported Formats
- **VAMAS (`.vms`)**: ISO-14976 multi-block import & export (`NORM`, `MAP`, `SDPSV`, `CASA region` & `CASA comp` state)
- **Thermo Scientific / VG Avantage (`.vgd`, `.vgp`)**: OLE2 Structured Storage container parsing (`olefile`)
- **VG ASCII (`.avg`)**: `$DATA` / `$XSTART` / `$XSTEP` blocks
- **PHI MultiPak (`.spe`)**: `SOFH`..`EOFH` header + binary payload
- **ASCII Spectra (`.txt`, `.xy`, `.csv`, `.tsv`, `.dat`, `.asc`, `.kal`, `.pxt`)**

## Features
- **C 1s Calibration:** One-click `Calibrate C 1s → 284.8` peak detection + cumulative shift reset across all loaded spectra
- **Backgrounds:** Shirley, Smart Shirley, Linear, U 2 Tougaard, U 3 Tougaard
- **Interactive Peak Fitting & Constraints:** `GL(m)`, `SGL(m)`, `Voigt`, `LA(a,b,m)`, `LF(a,b,w,m)`, `DS(a)` with draggable plot apex/FWHM handles, Min/Max bounds, `Fix` flags, and linked Position/FWHM/Area constraints (`scipy.optimize.least_squares`)
- **Quantification & Processing:** Atomic % / Weight % (`Area / (RSF * T * EAL)`) with `2,450` Scofield Al/Mg Kα lines, Savitzky–Golay smoothing, differentiation, SVD/PCA denoising
- **Oxides & Compounds Database:** `154` curated chemical-state entries searchable by compound, element, category, and BE peak match
- **Full Exports:** Data CSV (Spectrum + Background + FitEnvelope + Residual + Components, no vacant cells), dedicated Fit Parameters CSV (`Export Params`), VAMAS `.vms`, SVG, and PNG.
- **Publication Figures (`Figure…`):** journal column widths (ACS, RSC, Elsevier, Nature, Wiley, APS/AIP or custom), vector SVG, PNG at 300/600/1200 dpi (resolution stored in the file) and PDF via the print dialog; journal style (Arial/Helvetica/Times, sizes in pt, inward minor + mirrored ticks, no grid, reversed BE axis, colour-blind-safe or greyscale palette); multi-panel grids with (a)/(b)/(c) letters or stacked offset spectra; peak labels with name and BE, a legend (inside any corner or outside right, optional frame) listing data, envelope, background and components with BE and area %, editable labels with `^{sup}` / `_{sub}` markup (e.g. `Ti^{4+} 2p_{3/2}`) for legend entries, peak labels, panel titles and axis titles, and a residual strip above or below the fit. Settings are remembered between sessions.
