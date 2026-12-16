# XPSLab — Linux XPS Analysis Workstation

A CasaXPS-inspired X-ray Photoelectron Spectroscopy (XPS) analysis application for Linux.

## Run
```bash
xpslab                     # launches the local server and opens your browser
xpslab path/to/file.vms    # opens a file directly on startup
```
Or directly from the project folder:
```bash
python3 xpslab.py
```

## Supported Formats
- **VAMAS (`.vms`)**: ISO-14976 multi-block import & export (including `CASA region` / `CASA comp` state)
- **Thermo Scientific / VG Avantage (`.vgd`, `.vgp`)**: OLE2 Structured Storage container parsing (`olefile`)
- **VG ASCII (`.avg`)**: `$DATA` / `$XSTART` / `$XSTEP` blocks
- **PHI MultiPak (`.spe`)**: `SOFH`..`EOFH` header + binary payload
- **ASCII Spectra (`.txt`, `.xy`, `.csv`, `.tsv`, `.dat`, `.asc`, `.kal`, `.pxt`)**

## Features
- **Backgrounds:** Shirley, Smart Shirley, Linear, U 2 Tougaard, U 3 Tougaard
- **Lineshapes & Constrained Fitting:** `GL(m)`, `SGL(m)`, `Voigt`, `LA(a,b,m)`, `LF(a,b,w,m)`, `DS(a)` with spin-orbit doublet constraints (`ΔBE`, area ratio, FWHM linking) and `scipy.optimize.least_squares` error estimates
- **Quantification:** Atomic % and Weight % (`Area / (RSF * T * EAL)`) with Scofield Al/Mg Kα libraries (`2,450` element/orbital lines)
- **Processing & PCA:** Charge calibration, Savitzky–Golay smoothing, differentiation (`dI/dE`), and SVD/PCA denoising
- **Oxides & Compounds Database:** Searchable chemical-state database (`154` curated entries focused on oxides, hydroxides, carbonates, nitrides, carbides, sulfides, halides, and metals) with BE peak matching, plot reference markers, and one-click doublet insertion.
