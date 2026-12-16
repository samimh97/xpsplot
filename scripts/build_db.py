#!/usr/bin/env python3
"""Build data/elements.json and data/compounds.json for XPSLab."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

SCOFIELD_LIB = Path(
    "/home/samim97/Downloads/Casa2323PR1-0-20261216T194621Z-1-001/Casa2323PR1-0/casaXPS_scofield.lib"
)
DOUBLET_LIB = Path(
    "/home/samim97/Downloads/Casa2323PR1-0-20261216T194621Z-1-001/Casa2323PR1-0/CasaXPS.LBD/doublet_definition.lib"
)

ATOMIC_MASSES = {
    "H": 1.008, "He": 4.0026, "Li": 6.94, "Be": 9.0122, "B": 10.81, "C": 12.011,
    "N": 14.007, "O": 15.999, "F": 18.998, "Ne": 20.180, "Na": 22.990, "Mg": 24.305,
    "Al": 26.982, "Si": 28.085, "P": 30.974, "S": 32.06, "Cl": 35.45, "Ar": 39.948,
    "K": 39.098, "Ca": 40.078, "Sc": 44.956, "Ti": 47.867, "V": 50.942, "Cr": 51.996,
    "Mn": 54.938, "Fe": 55.845, "Co": 58.933, "Ni": 58.693, "Cu": 63.546, "Zn": 65.38,
    "Ga": 69.723, "Ge": 72.630, "As": 74.922, "Se": 78.971, "Br": 79.904, "Kr": 83.798,
    "Rb": 85.468, "Sr": 87.62, "Y": 88.906, "Zr": 91.224, "Nb": 92.906, "Mo": 95.95,
    "Tc": 98.0, "Ru": 101.07, "Rh": 102.91, "Pd": 106.42, "Ag": 107.87, "Cd": 112.41,
    "In": 114.82, "Sn": 118.71, "Sb": 121.76, "Te": 127.60, "I": 126.90, "Xe": 131.29,
    "Cs": 132.91, "Ba": 137.33, "La": 138.91, "Ce": 140.12, "Pr": 140.91, "Nd": 144.24,
    "Pm": 145.0, "Sm": 150.36, "Eu": 151.96, "Gd": 157.25, "Tb": 158.93, "Dy": 162.50,
    "Ho": 164.93, "Er": 167.26, "Tm": 168.93, "Yb": 173.05, "Lu": 174.97, "Hf": 178.49,
    "Ta": 180.95, "W": 183.84, "Re": 186.21, "Os": 190.23, "Ir": 192.22, "Pt": 195.08,
    "Au": 196.97, "Hg": 200.59, "Tl": 204.38, "Pb": 207.2, "Bi": 208.98, "Po": 209.0,
    "At": 210.0, "Rn": 222.0, "Fr": 223.0, "Ra": 226.0, "Ac": 227.0, "Th": 232.04,
    "Pa": 231.04, "U": 238.03,
}


def load_doublets():
    doublets = {}
    if DOUBLET_LIB.exists():
        for line in DOUBLET_LIB.read_text(encoding="latin1").splitlines():
            parts = [p.strip() for p in line.split("\t") if p.strip()]
            if len(parts) >= 3 and parts[2].startswith("doublet("):
                inner = parts[2][len("doublet("):-1].split(",")
                if len(inner) >= 2:
                    doublets[(parts[0], parts[1])] = {
                        "delta_be": float(inner[0]),
                        "area_ratio": float(inner[1]),
                    }
    return doublets


def load_elements(doublets):
    rows = []
    seen = set()
    if SCOFIELD_LIB.exists():
        for line in SCOFIELD_LIB.read_text(encoding="latin1").splitlines()[1:]:
            parts = [p.strip() for p in line.split("\t")]
            if len(parts) < 10:
                continue
            elem, orb, label, flag, scale, energy_s, fwhm_s, ls, rsf_s, src = parts[:10]
            if src not in ("Any", "Al", "Mg"):
                continue
            try:
                energy = float(energy_s)
                rsf = float(rsf_s)
            except ValueError:
                continue
            # Keep clean core levels + Auger lines
            key = (elem, orb, scale, src)
            if key in seen:
                continue
            seen.add(key)
            base_orb = orb.replace("1/2", "").replace("3/2", "").replace("5/2", "").replace("7/2", "")
            dbl = doublets.get((elem, base_orb))
            rows.append({
                "element": elem,
                "atomic_mass": ATOMIC_MASSES.get(elem, 0.0),
                "orbital": orb,
                "label": label,
                "scale": scale,  # BE or KE
                "energy": energy,
                "rsf": rsf,
                "source": src,   # Al, Mg, Any
                "lineshape": ls.strip('"'),
                "spin_orbit_delta": dbl["delta_be"] if dbl else None,
                "branching_ratio": dbl["area_ratio"] if dbl else None,
            })
    return rows


# Comprehensive chemical-state & compound database (heavily focused on oxides,
# hydroxides, carbonates, nitrides, carbides, sulfides, halides, and metals).
# Binding energies are referenced to C 1s (adventitious C-C/C-H) = 284.8 eV.
def c(compound, formula, category, element, orbital, ox, be, be_range,
      fwhm=1.2, delta=None, ratio=None, o1s=None, auger_ke=None, auger_param=None,
      satellite="", notes=""):
    return {
        "compound": compound,
        "formula": formula,
        "category": category,
        "element": element,
        "orbital": orbital,
        "oxidation_state": ox,
        "be": be,
        "be_range": be_range,
        "fwhm": fwhm,
        "spin_orbit_delta": delta,
        "branching_ratio": ratio,
        "o1s_be": o1s,
        "auger_ke": auger_ke,
        "auger_param": auger_param,
        "satellite": satellite,
        "notes": notes,
    }


COMPOUNDS = [
    # --- Oxygen (O 1s) & Carbon (C 1s) Speciation ---
    c("Metal Oxide Lattice O2-", "M-O", "oxide", "O", "1s", "O2-", 529.8, [529.0, 530.8], 1.1, o1s=529.8, notes="Typical crystalline transition-metal / main-group lattice oxygen"),
    c("Oxygen Vacancies / Defective Oxide", "O_vac", "oxide", "O", "1s", "O-", 531.2, [530.8, 531.8], 1.4, o1s=531.2, notes="Sub-stoichiometric oxide / surface low-coordination oxygen sites"),
    c("Metal Hydroxide / Oxyhydroxide", "M-OH", "hydroxide", "O", "1s", "OH-", 531.6, [531.2, 532.3], 1.4, o1s=531.6, notes="Surface hydroxyls, M(OH)x, or M-OOH"),
    c("Carbonate / C=O", "CO3^2-", "carbonate", "O", "1s", "O2-", 531.8, [531.3, 532.5], 1.5, o1s=531.8, notes="Carbonates or carbonyl oxygen"),
    c("Silicon Dioxide / Silicate", "SiO2", "oxide", "O", "1s", "O2-", 532.9, [532.4, 533.5], 1.3, o1s=532.9, notes="Native or thermal SiO2 O 1s peak"),
    c("Adsorbed Water / C-O", "H2O / C-OH", "oxide", "O", "1s", "H2O", 533.2, [532.6, 534.0], 1.6, o1s=533.2, notes="Physisorbed H2O or C-O-C / C-OH surface species"),

    c("Adventitious Carbon (C-C / C-H)", "C-C / C-H", "reference", "C", "1s", "0", 284.8, [284.5, 285.0], 1.2, notes="Standard XPS charge calibration reference (284.8 eV)"),
    c("Graphitic / sp2 Carbon", "C=C (sp2)", "carbon", "C", "1s", "0", 284.4, [284.0, 284.7], 0.9, notes="Asymmetric lineshape + pi-pi* shake-up ~291 eV"),
    c("Ether / Alcohol (C-O / C-OH)", "C-O", "polymer", "C", "1s", "C+", 286.3, [286.0, 286.8], 1.3, notes="Chemical shift ~ +1.5 eV from C-C"),
    c("Carbonyl (C=O / O-C-O)", "C=O", "polymer", "C", "1s", "C2+", 287.8, [287.4, 288.3], 1.3, notes="Chemical shift ~ +3.0 eV from C-C"),
    c("Carboxyl / Ester (O-C=O)", "O-C=O", "polymer", "C", "1s", "C3+", 288.9, [288.5, 289.4], 1.3, notes="Chemical shift ~ +4.1 eV from C-C"),
    c("Metal Carbonate (CO3^2-)", "CO3^2-", "carbonate", "C", "1s", "C4+", 289.8, [289.2, 290.5], 1.4, o1s=531.6, notes="Inorganic carbonate carbon peak"),
    c("Polytetrafluoroethylene (PTFE)", "-(CF2-CF2)n-", "polymer", "C", "1s", "CF2", 292.2, [291.8, 292.6], 1.2, notes="High-BE fluorinated carbon"),

    # --- Group 1 & 2 Oxides / Hydroxides / Carbonates ---
    c("Lithium Oxide", "Li2O", "oxide", "Li", "1s", "Li+", 53.7, [53.2, 54.3], 1.3, o1s=528.6, notes="Low O 1s BE (~528.6 eV)"),
    c("Lithium Hydroxide", "LiOH", "hydroxide", "Li", "1s", "Li+", 54.8, [54.4, 55.3], 1.4, o1s=531.2, notes="Common surface layer on Li metal / Li-ion cathodes"),
    c("Lithium Carbonate", "Li2CO3", "carbonate", "Li", "1s", "Li+", 55.2, [54.8, 55.7], 1.4, o1s=531.7, notes="Pairs with C 1s carbonate at ~289.9 eV"),
    c("Lithium Fluoride", "LiF", "halide", "Li", "1s", "Li+", 55.8, [55.3, 56.4], 1.4, notes="SEI component; pairs with F 1s ~685.0 eV"),
    c("Beryllium Oxide", "BeO", "oxide", "Be", "1s", "Be2+", 113.7, [113.2, 114.2], 1.3, o1s=531.3, notes="Insulating ceramic oxide"),
    c("Magnesium (metal)", "Mg", "metal", "Mg", "2p", "0", 49.6, [49.2, 50.0], 0.8, auger_ke=1185.5, auger_param=1235.1, notes="Strong plasmon loss peaks"),
    c("Magnesium Oxide", "MgO", "oxide", "Mg", "2p", "Mg2+", 50.4, [49.8, 51.0], 1.3, o1s=530.0, auger_ke=1180.5, auger_param=1230.9, notes="Mg 1s at ~1304.0 eV; Auger parameter distinguishes Mg vs MgO vs Mg(OH)2"),
    c("Magnesium Hydroxide", "Mg(OH)2", "hydroxide", "Mg", "2p", "Mg2+", 50.0, [49.5, 50.6], 1.4, o1s=531.4, auger_ke=1179.4, auger_param=1229.4, notes="Mg 1s at ~1303.2 eV"),
    c("Calcium Oxide", "CaO", "oxide", "Ca", "2p3/2", "Ca2+", 346.6, [346.1, 347.2], 1.3, delta=3.55, ratio=0.5, o1s=529.3, notes="Readily hydrates/carbonates in air"),
    c("Calcium Hydroxide", "Ca(OH)2", "hydroxide", "Ca", "2p3/2", "Ca2+", 347.0, [346.5, 347.6], 1.4, delta=3.55, ratio=0.5, o1s=531.3),
    c("Calcium Carbonate", "CaCO3", "carbonate", "Ca", "2p3/2", "Ca2+", 347.2, [346.8, 347.8], 1.4, delta=3.55, ratio=0.5, o1s=531.5, notes="C 1s carbonate at ~289.7 eV"),
    c("Strontium Oxide", "SrO", "oxide", "Sr", "3d5/2", "Sr2+", 132.8, [132.2, 133.4], 1.2, delta=1.79, ratio=0.667, o1s=528.8),
    c("Strontium Titanate", "SrTiO3", "oxide", "Sr", "3d5/2", "Sr2+", 133.3, [132.8, 133.8], 1.1, delta=1.79, ratio=0.667, o1s=529.6, notes="Perovskite; Ti 2p3/2 at ~458.5 eV"),
    c("Barium Oxide", "BaO", "oxide", "Ba", "3d5/2", "Ba2+", 779.6, [779.0, 780.3], 1.5, delta=15.33, ratio=0.667, o1s=528.5),
    c("Barium Titanate", "BaTiO3", "oxide", "Ba", "3d5/2", "Ba2+", 779.2, [778.6, 779.8], 1.4, delta=15.33, ratio=0.667, o1s=529.6, notes="Perovskite; Ti 2p3/2 at ~458.3 eV"),

    # --- Group 13-16 Oxides & Compounds ---
    c("Boron Oxide", "B2O3", "oxide", "B", "1s", "B3+", 193.1, [192.6, 193.7], 1.4, o1s=533.0, notes="Elemental B 1s is ~187.5 eV; suboxides 189-192 eV"),
    c("Boron Nitride (h-BN)", "BN", "nitride", "B", "1s", "B3+", 190.5, [190.0, 191.0], 1.2, notes="N 1s at ~398.1 eV with pi-pi* shake-up satellite ~+9 eV"),
    c("Aluminum (metal)", "Al", "metal", "Al", "2p3/2", "0", 72.7, [72.4, 73.0], 0.6, delta=0.41, ratio=0.5, auger_ke=1393.3, auger_param=1466.0, notes="Sharp metallic peak + bulk plasmon losses"),
    c("Aluminum Oxide (Alumina)", "Al2O3", "oxide", "Al", "2p", "Al3+", 74.4, [73.9, 75.0], 1.4, o1s=531.0, auger_ke=1387.8, auger_param=1462.2, notes="Al 2p unresolved spin-orbit in oxide (~0.4 eV); delta(Al2O3 - Al) ~ 1.7-2.0 eV"),
    c("Aluminum Oxyhydroxide (Boehmite)", "AlOOH", "hydroxide", "Al", "2p", "Al3+", 74.2, [73.8, 74.8], 1.5, o1s=531.6),
    c("Aluminum Hydroxide (Gibbsite)", "Al(OH)3", "hydroxide", "Al", "2p", "Al3+", 74.0, [73.5, 74.6], 1.5, o1s=531.8),
    c("Aluminum Nitride", "AlN", "nitride", "Al", "2p", "Al3+", 73.7, [73.3, 74.2], 1.3, notes="N 1s at ~397.1 eV"),
    c("Silicon (elemental)", "Si", "metal", "Si", "2p3/2", "0", 99.3, [99.0, 99.6], 0.6, delta=0.61, ratio=0.5, auger_ke=1616.6, auger_param=1715.9, notes="Resolved 2p3/2-2p1/2 doublet (0.61 eV)"),
    c("Silicon Suboxide (Si1+)", "Si2O", "oxide", "Si", "2p3/2", "Si+", 100.3, [100.0, 100.6], 0.9, delta=0.61, ratio=0.5, notes="Interface suboxide (+0.95 eV shift from Si0)"),
    c("Silicon Monoxide (Si2+)", "SiO", "oxide", "Si", "2p3/2", "Si2+", 101.2, [100.8, 101.6], 1.1, delta=0.61, ratio=0.5, notes="Interface suboxide (+1.8 eV shift from Si0)"),
    c("Silicon Sesquioxide (Si3+)", "Si2O3", "oxide", "Si", "2p3/2", "Si3+", 102.1, [101.7, 102.5], 1.2, delta=0.61, ratio=0.5, notes="Interface suboxide (+2.6 eV shift from Si0)"),
    c("Silicon Dioxide (Si4+)", "SiO2", "oxide", "Si", "2p", "Si4+", 103.5, [103.0, 104.0], 1.4, o1s=532.9, auger_ke=1608.6, auger_param=1712.1, notes="Thermal/native oxide (~+4.0 eV above Si0); SiO2 O 1s ~532.9 eV"),
    c("Silicon Nitride", "Si3N4", "nitride", "Si", "2p", "Si4+", 101.8, [101.4, 102.3], 1.3, notes="N 1s at ~397.7 eV"),
    c("Silicon Carbide", "SiC", "carbide", "Si", "2p3/2", "Si4+", 100.4, [100.0, 100.9], 1.0, delta=0.61, ratio=0.5, notes="C 1s carbide peak at ~282.6 eV"),
    c("Phosphorus Pentoxide / Phosphate", "P2O5 / PO4^3-", "oxide", "P", "2p3/2", "P5+", 134.1, [133.2, 135.2], 1.3, delta=0.84, ratio=0.5, o1s=531.6, notes="Phosphates ~133.3 eV; P2O5 ~135.2 eV"),
    c("Metal Sulfate (SO4^2-)", "M-SO4", "oxide", "S", "2p3/2", "S6+", 169.0, [168.4, 169.8], 1.2, delta=1.18, ratio=0.5, o1s=531.9),
    c("Metal Sulfite (SO3^2-)", "M-SO3", "oxide", "S", "2p3/2", "S4+", 166.8, [166.2, 167.5], 1.2, delta=1.18, ratio=0.5),
    c("Gallium (metal)", "Ga", "metal", "Ga", "2p3/2", "0", 1116.7, [1116.3, 1117.1], 1.0, auger_ke=1068.2, auger_param=2184.9, notes="Ga 3d at ~18.7 eV"),
    c("Gallium Oxide", "Ga2O3", "oxide", "Ga", "2p3/2", "Ga3+", 1118.0, [1117.5, 1118.6], 1.4, delta=26.84, ratio=0.5, o1s=530.7, auger_ke=1061.9, auger_param=2179.9, notes="Ga 3d at ~20.5 eV"),
    c("Gallium Oxide (Ga 3d)", "Ga2O3", "oxide", "Ga", "3d5/2", "Ga3+", 20.5, [20.0, 21.0], 1.2, delta=0.45, ratio=0.667, o1s=530.7, notes="Overlaps O 2s region (~23 eV)"),
    c("Germanium (elemental)", "Ge", "metal", "Ge", "3d5/2", "0", 29.3, [29.0, 29.6], 0.7, delta=0.59, ratio=0.667, auger_ke=1145.2, auger_param=1174.5),
    c("Germanium Monoxide (Ge2+)", "GeO", "oxide", "Ge", "3d", "Ge2+", 31.3, [30.8, 31.8], 1.2, o1s=530.8, notes="~+2.0 eV from Ge0"),
    c("Germanium Dioxide (Ge4+)", "GeO2", "oxide", "Ge", "3d", "Ge4+", 32.8, [32.3, 33.4], 1.3, o1s=531.6, auger_ke=1137.4, auger_param=1170.2, notes="~+3.5 eV from Ge0; Ge 2p3/2 ~1220.5 eV"),
    c("Arsenic Trioxide (As3+)", "As2O3", "oxide", "As", "3d5/2", "As3+", 44.5, [44.0, 45.0], 1.2, delta=0.69, ratio=0.667, o1s=531.2),
    c("Arsenic Pentoxide (As5+)", "As2O5", "oxide", "As", "3d5/2", "As5+", 46.0, [45.5, 46.6], 1.3, delta=0.69, ratio=0.667, o1s=531.6),
    c("Selenium Dioxide", "SeO2", "oxide", "Se", "3d5/2", "Se4+", 58.9, [58.3, 59.5], 1.3, delta=0.86, ratio=0.667, o1s=531.0),

    # --- 3d Transition Metals & Oxides (Sc -> Zn) ---
    c("Scandium Oxide", "Sc2O3", "oxide", "Sc", "2p3/2", "Sc3+", 401.9, [401.3, 402.5], 1.3, delta=4.4, ratio=0.5, o1s=530.0),
    c("Titanium (metal)", "Ti", "metal", "Ti", "2p3/2", "0", 454.0, [453.7, 454.3], 0.8, delta=6.1, ratio=0.5, notes="Asymmetric metallic lineshape"),
    c("Titanium Monoxide (Ti2+)", "TiO", "oxide", "Ti", "2p3/2", "Ti2+", 455.3, [454.8, 455.8], 1.2, delta=5.7, ratio=0.5, o1s=530.0),
    c("Titanium(III) Oxide (Ti3+)", "Ti2O3", "oxide", "Ti", "2p3/2", "Ti3+", 457.1, [456.6, 457.6], 1.3, delta=5.6, ratio=0.5, o1s=530.1, notes="Key defect state in reduced TiO2-x"),
    c("Titanium Dioxide (Ti4+)", "TiO2", "oxide", "Ti", "2p3/2", "Ti4+", 458.7, [458.3, 459.1], 1.1, delta=5.72, ratio=0.5, o1s=530.0, notes="Note: Ti 2p1/2 FWHM is broader than Ti 2p3/2 (~2x) due to Coster-Kronig broadening!"),
    c("Titanium Nitride", "TiN", "nitride", "Ti", "2p3/2", "Ti3+", 455.2, [454.8, 455.7], 1.1, delta=5.8, ratio=0.5, satellite="~457.5 eV shake-up", notes="N 1s at ~397.2 eV"),
    c("Titanium Carbide", "TiC", "carbide", "Ti", "2p3/2", "Ti4+", 454.8, [454.4, 455.2], 0.9, delta=6.0, ratio=0.5, notes="C 1s carbide peak at ~281.8 eV"),
    c("Vanadium (metal)", "V", "metal", "V", "2p3/2", "0", 512.2, [511.8, 512.6], 0.9, delta=7.6, ratio=0.5),
    c("Vanadium(III) Oxide", "V2O3", "oxide", "V", "2p3/2", "V3+", 515.4, [514.9, 515.9], 1.5, delta=7.4, ratio=0.5, o1s=530.0, notes="Use O 1s (530.0 eV) as internal reference: ΔBE(O 1s - V 2p3/2) ≈ 14.7 eV"),
    c("Vanadium(IV) Oxide", "VO2", "oxide", "V", "2p3/2", "V4+", 516.3, [515.8, 516.8], 1.4, delta=7.4, ratio=0.5, o1s=530.0, notes="ΔBE(O 1s - V 2p3/2) ≈ 13.7 eV"),
    c("Vanadium(V) Pentoxide", "V2O5", "oxide", "V", "2p3/2", "V5+", 517.3, [516.9, 517.8], 1.1, delta=7.4, ratio=0.5, o1s=530.1, notes="ΔBE(O 1s - V 2p3/2) ≈ 12.8 eV; Shirley bg across O 1s + V 2p together"),
    c("Chromium (metal)", "Cr", "metal", "Cr", "2p3/2", "0", 574.3, [574.0, 574.6], 0.9, delta=9.2, ratio=0.5),
    c("Chromium(III) Oxide", "Cr2O3", "oxide", "Cr", "2p3/2", "Cr3+", 576.6, [576.0, 577.2], 1.6, delta=9.6, ratio=0.5, o1s=530.3, notes="Exhibits complex Cr 2p3/2 multiplet splitting (575.7, 576.7, 577.5, 578.5, 578.9 eV)"),
    c("Chromium(III) Hydroxide", "Cr(OH)3", "hydroxide", "Cr", "2p3/2", "Cr3+", 577.3, [576.8, 577.9], 1.8, delta=9.7, ratio=0.5, o1s=531.5),
    c("Chromium(VI) Trioxide / Chromate", "CrO3", "oxide", "Cr", "2p3/2", "Cr6+", 579.6, [579.0, 580.3], 1.4, delta=9.1, ratio=0.5, o1s=530.4, notes="Sharp single peak ~3 eV above Cr2O3"),
    c("Manganese (metal)", "Mn", "metal", "Mn", "2p3/2", "0", 638.8, [638.4, 639.2], 0.9, delta=11.05, ratio=0.5),
    c("Manganese(II) Oxide", "MnO", "oxide", "Mn", "2p3/2", "Mn2+", 641.0, [640.4, 641.6], 2.0, delta=11.7, ratio=0.5, o1s=529.8, satellite="Distinct Mn2+ shake-up satellite at ~647 eV", notes="Mn 3s splitting ΔE ≈ 6.0 eV"),
    c("Manganese(II,III) Oxide", "Mn3O4", "oxide", "Mn", "2p3/2", "Mn2+/Mn3+", 641.4, [640.9, 642.0], 2.2, delta=11.7, ratio=0.5, o1s=529.9, notes="Mn 3s splitting ΔE ≈ 5.5 eV"),
    c("Manganese(III) Oxide", "Mn2O3", "oxide", "Mn", "2p3/2", "Mn3+", 641.8, [641.3, 642.4], 2.1, delta=11.7, ratio=0.5, o1s=529.8, notes="Mn 3s splitting ΔE ≈ 5.3 eV"),
    c("Manganese(IV) Dioxide", "MnO2", "oxide", "Mn", "2p3/2", "Mn4+", 642.4, [641.9, 643.0], 1.8, delta=11.7, ratio=0.5, o1s=529.7, notes="Mn 3s splitting ΔE ≈ 4.5-4.7 eV (reliable oxidation-state diagnostic!)"),
    c("Iron (metal)", "Fe", "metal", "Fe", "2p3/2", "0", 706.8, [706.5, 707.1], 0.8, delta=13.1, ratio=0.5, notes="Sharp asymmetric metallic peak"),
    c("Iron(II) Oxide (Wüstite)", "FeO", "oxide", "Fe", "2p3/2", "Fe2+", 709.5, [709.0, 710.1], 1.8, delta=13.5, ratio=0.5, o1s=530.0, satellite="Fe2+ satellite at ~715.5 eV (~+6 eV)"),
    c("Iron(II,III) Oxide (Magnetite)", "Fe3O4", "oxide", "Fe", "2p3/2", "Fe2+/Fe3+", 710.6, [710.0, 711.2], 2.4, delta=13.5, ratio=0.5, o1s=530.0, satellite="Minimal satellite between 2p3/2 and 2p1/2 (canceling Fe2+/Fe3+ satellites)"),
    c("Iron(III) Oxide (Hematite/Maghemite)", "Fe2O3", "oxide", "Fe", "2p3/2", "Fe3+", 711.0, [710.5, 711.6], 1.9, delta=13.6, ratio=0.5, o1s=530.0, satellite="Strong Fe3+ shake-up satellite at ~719.0 eV (~+8 eV)"),
    c("Iron(III) Oxyhydroxide (Goethite)", "FeOOH", "hydroxide", "Fe", "2p3/2", "Fe3+", 711.5, [711.0, 712.1], 2.0, delta=13.6, ratio=0.5, o1s=531.3, satellite="Fe3+ satellite at ~719.4 eV", notes="Equal lattice O2- (530.0 eV) and OH- (531.3 eV) O 1s peaks"),
    c("Cobalt (metal)", "Co", "metal", "Co", "2p3/2", "0", 778.2, [777.9, 778.6], 0.9, delta=15.0, ratio=0.5),
    c("Cobalt(II) Oxide", "CoO", "oxide", "Co", "2p3/2", "Co2+", 780.2, [779.7, 780.8], 2.0, delta=15.7, ratio=0.5, o1s=529.8, satellite="Intense Co2+ shake-up satellite at ~786.2 eV (~+6 eV)"),
    c("Cobalt(II,III) Oxide (Spinel)", "Co3O4", "oxide", "Co", "2p3/2", "Co2+/Co3+", 779.8, [779.4, 780.3], 1.6, delta=15.1, ratio=0.5, o1s=529.9, satellite="Weak satellite ~789.5 eV (~+9.5 eV); spin-orbit ΔE ~15.1 eV vs 15.7 eV for CoO"),
    c("Cobalt(II) Hydroxide", "Co(OH)2", "hydroxide", "Co", "2p3/2", "Co2+", 781.1, [780.6, 781.8], 2.0, delta=15.9, ratio=0.5, o1s=531.2, satellite="Strong Co2+ satellite at ~786.5 eV"),
    c("Nickel (metal)", "Ni", "metal", "Ni", "2p3/2", "0", 852.7, [852.4, 853.0], 0.9, delta=17.27, ratio=0.5, satellite="Metallic satellite at ~858.7 eV (+6 eV)"),
    c("Nickel(II) Oxide", "NiO", "oxide", "Ni", "2p3/2", "Ni2+", 853.8, [853.4, 854.4], 1.3, delta=17.5, ratio=0.5, o1s=529.5, satellite="Characteristic split main peak (853.8 + 855.6 eV) + satellite at ~861.0 eV"),
    c("Nickel(II) Hydroxide", "Ni(OH)2", "hydroxide", "Ni", "2p3/2", "Ni2+", 855.7, [855.2, 856.3], 1.8, delta=17.7, ratio=0.5, o1s=531.2, satellite="Strong satellite at ~861.6 eV"),
    c("Nickel(III) Oxyhydroxide", "NiOOH", "hydroxide", "Ni", "2p3/2", "Ni3+", 856.1, [855.6, 856.8], 1.8, delta=17.6, ratio=0.5, o1s=530.0),
    c("Copper (metal)", "Cu", "metal", "Cu", "2p3/2", "0", 932.6, [932.3, 932.9], 0.9, delta=19.8, ratio=0.5, auger_ke=918.6, auger_param=1851.2, notes="Use Cu LMM Auger parameter to distinguish Cu(0) vs Cu(I)"),
    c("Copper(I) Oxide", "Cu2O", "oxide", "Cu", "2p3/2", "Cu+", 932.4, [932.0, 932.8], 1.0, delta=19.8, ratio=0.5, o1s=530.3, auger_ke=916.8, auger_param=1849.2, notes="Weak/absent satellite; α' = 1849.2 eV (vs 1851.2 eV for Cu metal)"),
    c("Copper(II) Oxide", "CuO", "oxide", "Cu", "2p3/2", "Cu2+", 933.7, [933.2, 934.2], 1.7, delta=19.8, ratio=0.5, o1s=529.7, auger_ke=917.9, auger_param=1851.6, satellite="Strong shake-up satellites at 941-944 eV!"),
    c("Copper(II) Hydroxide", "Cu(OH)2", "hydroxide", "Cu", "2p3/2", "Cu2+", 934.7, [934.2, 935.3], 1.8, delta=19.8, ratio=0.5, o1s=531.3, auger_ke=916.3, auger_param=1851.0, satellite="Strong Cu2+ shake-up satellites at 941-944 eV"),
    c("Zinc (metal)", "Zn", "metal", "Zn", "2p3/2", "0", 1021.7, [1021.4, 1022.0], 0.9, delta=23.0, ratio=0.5, auger_ke=992.2, auger_param=2013.9, notes="Zn 2p3/2 shifts very little between Zn and ZnO — ALWAYS check Zn LMM Auger parameter!"),
    c("Zinc Oxide", "ZnO", "oxide", "Zn", "2p3/2", "Zn2+", 1021.8, [1021.3, 1022.4], 1.3, delta=23.0, ratio=0.5, o1s=530.2, auger_ke=988.2, auger_param=2010.0, notes="α' = 2010.0 eV (~4 eV lower than Zn metal 2013.9 eV)"),
    c("Zinc Hydroxide", "Zn(OH)2", "hydroxide", "Zn", "2p3/2", "Zn2+", 1022.4, [1021.9, 1023.0], 1.4, delta=23.0, ratio=0.5, o1s=531.6, auger_ke=987.2, auger_param=2009.6),

    # --- 4d & 5d Transition Metals & Oxides ---
    c("Yttrium Oxide", "Y2O3", "oxide", "Y", "3d5/2", "Y3+", 156.6, [156.0, 157.3], 1.2, delta=2.05, ratio=0.667, o1s=529.3),
    c("Zirconium (metal)", "Zr", "metal", "Zr", "3d5/2", "0", 178.9, [178.5, 179.3], 0.8, delta=2.43, ratio=0.667),
    c("Zirconium Dioxide", "ZrO2", "oxide", "Zr", "3d5/2", "Zr4+", 182.2, [181.8, 182.8], 1.2, delta=2.43, ratio=0.667, o1s=530.1, notes="Well-resolved 3d5/2-3d3/2 doublet (2.43 eV)"),
    c("Niobium (metal)", "Nb", "metal", "Nb", "3d5/2", "0", 202.3, [201.9, 202.7], 0.8, delta=2.75, ratio=0.667),
    c("Niobium(IV) Dioxide", "NbO2", "oxide", "Nb", "3d5/2", "Nb4+", 205.8, [205.2, 206.4], 1.2, delta=2.75, ratio=0.667, o1s=530.1),
    c("Niobium(V) Pentoxide", "Nb2O5", "oxide", "Nb", "3d5/2", "Nb5+", 207.2, [206.8, 207.8], 1.1, delta=2.74, ratio=0.667, o1s=530.2),
    c("Molybdenum (metal)", "Mo", "metal", "Mo", "3d5/2", "0", 227.9, [227.6, 228.2], 0.7, delta=3.13, ratio=0.667, notes="Asymmetric metallic lineshape"),
    c("Molybdenum(IV) Dioxide", "MoO2", "oxide", "Mo", "3d5/2", "Mo4+", 229.3, [228.9, 229.8], 1.0, delta=3.15, ratio=0.667, o1s=530.3, notes="Asymmetric screened peak + unscreened satellite ~+1.5 eV"),
    c("Molybdenum(V) Oxide", "Mo2O5", "oxide", "Mo", "3d5/2", "Mo5+", 231.3, [230.8, 231.8], 1.2, delta=3.15, ratio=0.667, o1s=530.4),
    c("Molybdenum(VI) Trioxide", "MoO3", "oxide", "Mo", "3d5/2", "Mo6+", 232.6, [232.2, 233.1], 1.1, delta=3.13, ratio=0.667, o1s=530.6, notes="Symmetric Voigt/LA doublet; ΔBE = 3.13 eV, 3d5/2:3d3/2 = 3:2"),
    c("Molybdenum Disulfide", "MoS2", "sulfide", "Mo", "3d5/2", "Mo4+", 229.0, [228.6, 229.5], 0.8, delta=3.13, ratio=0.667, notes="S 2s overlaps near 226.2 eV; S 2p3/2 at ~161.9 eV"),
    c("Ruthenium (metal)", "Ru", "metal", "Ru", "3d5/2", "0", 280.1, [279.8, 280.4], 0.7, delta=4.17, ratio=0.667, notes="WARNING: Ru 3d3/2 (~284.3 eV) directly overlaps C 1s (284.8 eV)! Check Ru 3p3/2 ~461.4 eV"),
    c("Ruthenium(IV) Dioxide", "RuO2", "oxide", "Ru", "3d5/2", "Ru4+", 280.8, [280.4, 281.3], 1.0, delta=4.17, ratio=0.667, o1s=529.4, satellite="Plasmon/screened satellites at 282.6 eV & 286.6 eV", notes="Ru 3p3/2 at ~462.6 eV"),
    c("Rhodium(III) Oxide", "Rh2O3", "oxide", "Rh", "3d5/2", "Rh3+", 308.4, [307.9, 309.0], 1.2, delta=4.74, ratio=0.667, o1s=529.8, notes="Rh metal at 307.2 eV"),
    c("Palladium (metal)", "Pd", "metal", "Pd", "3d5/2", "0", 335.1, [334.8, 335.4], 0.8, delta=5.26, ratio=0.667),
    c("Palladium(II) Oxide", "PdO", "oxide", "Pd", "3d5/2", "Pd2+", 336.7, [336.2, 337.3], 1.2, delta=5.26, ratio=0.667, o1s=530.0),
    c("Palladium(IV) Dioxide", "PdO2", "oxide", "Pd", "3d5/2", "Pd4+", 338.0, [337.5, 338.6], 1.3, delta=5.26, ratio=0.667, o1s=530.3),
    c("Silver (metal)", "Ag", "metal", "Ag", "3d5/2", "0", 368.2, [368.0, 368.5], 0.6, delta=6.0, ratio=0.667, auger_ke=357.8, auger_param=726.0, notes="Plasmon loss ~372 eV; Ag oxides show small negative BE shift!"),
    c("Silver(I) Oxide", "Ag2O", "oxide", "Ag", "3d5/2", "Ag+", 367.8, [367.4, 368.2], 0.9, delta=6.0, ratio=0.667, o1s=529.1, auger_ke=356.5, auger_param=724.3, notes="Anomalous negative BE shift relative to Ag0; check Ag MNN Auger parameter"),
    c("Silver(II) Oxide", "AgO", "oxide", "Ag", "3d5/2", "Ag+/Ag3+", 367.4, [367.0, 367.9], 1.1, delta=6.0, ratio=0.667, o1s=528.6),
    c("Cadmium Oxide", "CdO", "oxide", "Cd", "3d5/2", "Cd2+", 404.2, [403.7, 404.8], 1.1, delta=6.74, ratio=0.667, o1s=528.8, auger_ke=382.3, auger_param=786.5),
    c("Indium (metal)", "In", "metal", "In", "3d5/2", "0", 443.8, [443.5, 444.1], 0.8, delta=7.54, ratio=0.667, auger_ke=410.4, auger_param=854.2),
    c("Indium(III) Oxide", "In2O3", "oxide", "In", "3d5/2", "In3+", 444.6, [444.2, 445.1], 1.1, delta=7.54, ratio=0.667, o1s=530.0, auger_ke=406.5, auger_param=851.1, notes="ITO shows similar In 3d5/2 ~444.6 eV with asymmetric plasmon tail"),
    c("Tin (metal)", "Sn", "metal", "Sn", "3d5/2", "0", 485.0, [484.7, 485.3], 0.8, delta=8.41, ratio=0.667, auger_ke=437.4, auger_param=922.4),
    c("Tin(II) Oxide", "SnO", "oxide", "Sn", "3d5/2", "Sn2+", 485.9, [485.5, 486.4], 1.1, delta=8.41, ratio=0.667, o1s=530.0, auger_ke=432.6, auger_param=918.5, notes="SnO vs SnO2 closely spaced in 3d5/2; check valence band & Sn MNN Auger"),
    c("Tin(IV) Dioxide", "SnO2", "oxide", "Sn", "3d5/2", "Sn4+", 486.6, [486.2, 487.1], 1.2, delta=8.41, ratio=0.667, o1s=530.5, auger_ke=432.2, auger_param=918.8),
    c("Antimony(III) Oxide", "Sb2O3", "oxide", "Sb", "3d5/2", "Sb3+", 529.8, [529.3, 530.3], 1.1, delta=9.34, ratio=0.667, o1s=530.2, notes="WARNING: Sb 3d5/2 (~530 eV) directly overlaps O 1s (~530 eV)! Fit Sb 3d3/2 (~539.2 eV) first and constrain Sb 3d5/2!"),
    c("Antimony(V) Oxide", "Sb2O5", "oxide", "Sb", "3d5/2", "Sb5+", 530.9, [530.4, 531.5], 1.2, delta=9.34, ratio=0.667, o1s=530.5, notes="Constrain from Sb 3d3/2 (~540.2 eV) due to O 1s overlap"),
    c("Tellurium Dioxide", "TeO2", "oxide", "Te", "3d5/2", "Te4+", 576.1, [575.6, 576.7], 1.2, delta=10.39, ratio=0.667, o1s=530.4, notes="Te metal at 573.0 eV"),

    c("Hafnium Dioxide", "HfO2", "oxide", "Hf", "4f7/2", "Hf4+", 17.0, [16.5, 17.6], 1.1, delta=1.67, ratio=0.75, o1s=530.2, notes="Hf metal 4f7/2 at 14.3 eV"),
    c("Tantalum (metal)", "Ta", "metal", "Ta", "4f7/2", "0", 21.8, [21.5, 22.1], 0.7, delta=1.91, ratio=0.75),
    c("Tantalum(V) Pentoxide", "Ta2O5", "oxide", "Ta", "4f7/2", "Ta5+", 26.4, [26.0, 26.9], 1.1, delta=1.91, ratio=0.75, o1s=530.4, notes="Large +4.6 eV shift from Ta0; O 2s ~23 eV nearby"),
    c("Tungsten (metal)", "W", "metal", "W", "4f7/2", "0", 31.4, [31.1, 31.7], 0.6, delta=2.18, ratio=0.75, notes="Sharp asymmetric doublet"),
    c("Tungsten(IV) Dioxide", "WO2", "oxide", "W", "4f7/2", "W4+", 32.8, [32.3, 33.4], 1.0, delta=2.18, ratio=0.75, o1s=530.4),
    c("Tungsten(VI) Trioxide", "WO3", "oxide", "W", "4f7/2", "W6+", 35.8, [35.4, 36.2], 1.0, delta=2.18, ratio=0.75, o1s=530.6, notes="W 5p3/2 appears ~41.5 eV"),
    c("Tungsten Carbide", "WC", "carbide", "W", "4f7/2", "W4+", 31.7, [31.4, 32.1], 0.7, delta=2.18, ratio=0.75, notes="C 1s carbide peak at ~282.8 eV"),
    c("Rhenium(VII) Heptoxide", "Re2O7", "oxide", "Re", "4f7/2", "Re7+", 46.7, [46.1, 47.3], 1.1, delta=2.43, ratio=0.75, o1s=530.7, notes="Re metal 4f7/2 at 40.5 eV; ReO2 ~42.5 eV; ReO3 ~44.5 eV"),
    c("Iridium(IV) Dioxide", "IrO2", "oxide", "Ir", "4f7/2", "Ir4+", 61.8, [61.3, 62.4], 1.1, delta=2.98, ratio=0.75, o1s=530.0, notes="Asymmetric conductive oxide + satellite ~63.0 eV; Ir metal at 60.8 eV"),
    c("Platinum (metal)", "Pt", "metal", "Pt", "4f7/2", "0", 71.1, [70.8, 71.4], 0.8, delta=3.33, ratio=0.75, notes="Asymmetric metallic doublet"),
    c("Platinum(II) Oxide", "PtO", "oxide", "Pt", "4f7/2", "Pt2+", 72.4, [72.0, 72.9], 1.1, delta=3.33, ratio=0.75, o1s=530.3),
    c("Platinum(IV) Dioxide", "PtO2", "oxide", "Pt", "4f7/2", "Pt4+", 74.5, [74.0, 75.1], 1.2, delta=3.33, ratio=0.75, o1s=530.6),
    c("Gold (metal)", "Au", "metal", "Au", "4f7/2", "0", 84.0, [83.8, 84.2], 0.65, delta=3.67, ratio=0.75, notes="Primary XPS spectrometer calibration standard (Au 4f7/2 = 84.00 eV)"),
    c("Lead (metal)", "Pb", "metal", "Pb", "4f7/2", "0", 136.9, [136.6, 137.2], 0.7, delta=4.86, ratio=0.75),
    c("Lead(II) Oxide (Litharge/Massicot)", "PbO", "oxide", "Pb", "4f7/2", "Pb2+", 137.9, [137.4, 138.4], 1.1, delta=4.86, ratio=0.75, o1s=529.3),
    c("Lead(IV) Dioxide", "PbO2", "oxide", "Pb", "4f7/2", "Pb4+", 137.4, [137.0, 137.9], 1.1, delta=4.86, ratio=0.75, o1s=528.8, notes="PbO2 shows slightly lower BE than PbO due to final-state screening!"),
    c("Bismuth(III) Oxide", "Bi2O3", "oxide", "Bi", "4f7/2", "Bi3+", 158.8, [158.3, 159.4], 1.1, delta=5.31, ratio=0.75, o1s=529.9, notes="Bi metal at 157.0 eV"),

    # --- Lanthanide & Actinide Oxides ---
    c("Lanthanum(III) Oxide", "La2O3", "oxide", "La", "3d5/2", "La3+", 834.4, [833.8, 835.2], 2.0, delta=16.8, ratio=0.667, o1s=529.1, satellite="Strong bonding/antibonding multiplet split ~+4.0 eV (838.4 eV)"),
    c("Lanthanum(III) Hydroxide", "La(OH)3", "hydroxide", "La", "3d5/2", "La3+", 835.0, [834.4, 835.7], 2.0, delta=16.8, ratio=0.667, o1s=531.2, satellite="Multiplet split ~+3.5 eV"),
    c("Cerium(III) Oxide", "Ce2O3", "oxide", "Ce", "3d5/2", "Ce3+", 885.2, [884.5, 886.0], 2.4, delta=18.4, ratio=0.667, o1s=529.6, satellite="v0/v' & u0/u' doublets (4 main peaks; lacks u''' ~916.7 eV)"),
    c("Cerium(IV) Dioxide (Ceria)", "CeO2", "oxide", "Ce", "3d5/2", "Ce4+", 882.4, [881.8, 883.0], 1.8, delta=18.6, ratio=0.667, o1s=529.4, satellite="6-peak Ce4+ spectrum: v (882.4), v'' (888.8), v''' (898.3), u (900.9), u'' (907.3), u''' (916.7 eV)!", notes="u''' peak at 916.7 eV is unique fingerprint of Ce4+ fraction"),
    c("Neodymium(III) Oxide", "Nd2O3", "oxide", "Nd", "3d5/2", "Nd3+", 982.5, [981.8, 983.3], 2.4, delta=22.6, ratio=0.667, o1s=529.3),
    c("Samarium(III) Oxide", "Sm2O3", "oxide", "Sm", "3d5/2", "Sm3+", 1083.3, [1082.5, 1084.2], 2.4, delta=26.8, ratio=0.667, o1s=529.5),
    c("Gadolinium(III) Oxide", "Gd2O3", "oxide", "Gd", "4d5/2", "Gd3+", 142.3, [141.7, 143.0], 2.2, delta=5.3, ratio=0.667, o1s=529.5, notes="Gd 3d5/2 at ~1186.5 eV"),
    c("Uranium(IV) Dioxide", "UO2", "oxide", "U", "4f7/2", "U4+", 380.1, [379.6, 380.7], 1.4, delta=10.8, ratio=0.75, o1s=530.0, satellite="Satellite at +6.9 eV (~387.0 eV)"),
    c("Uranium(VI) Trioxide", "UO3", "oxide", "U", "4f7/2", "U6+", 381.9, [381.4, 382.5], 1.4, delta=10.8, ratio=0.75, o1s=530.4, satellite="Satellites at +4 eV and +10 eV"),

    # --- Additional Common Sulfides, Nitrides, Halides ---
    c("Iron Disulfide (Pyrite)", "FeS2", "sulfide", "Fe", "2p3/2", "Fe2+", 707.2, [706.8, 707.7], 0.9, delta=13.0, ratio=0.5, notes="Low-spin diamagnetic Fe2+; S 2p3/2 at 162.6 eV"),
    c("Copper(I) Sulfide", "Cu2S", "sulfide", "Cu", "2p3/2", "Cu+", 932.5, [932.1, 932.9], 1.0, delta=19.8, ratio=0.5, auger_ke=917.2, auger_param=1849.7, notes="S 2p3/2 at 161.6 eV"),
    c("Copper(II) Sulfide", "CuS", "sulfide", "Cu", "2p3/2", "Cu+/Cu2+", 932.3, [931.9, 932.8], 1.2, delta=19.8, ratio=0.5, notes="S 2p3/2 at ~162.2 eV"),
    c("Zinc Sulfide", "ZnS", "sulfide", "Zn", "2p3/2", "Zn2+", 1021.8, [1021.4, 1022.3], 1.2, delta=23.0, ratio=0.5, auger_ke=989.5, auger_param=2011.3, notes="S 2p3/2 at 161.7 eV"),
    c("Tungsten Disulfide", "WS2", "sulfide", "W", "4f7/2", "W4+", 32.6, [32.2, 33.1], 0.8, delta=2.18, ratio=0.75, notes="S 2p3/2 at 162.2 eV"),
]


def main():
    doublets = load_doublets()
    elements = load_elements(doublets)
    (DATA_DIR / "elements.json").write_text(json.dumps(elements, indent=2), encoding="utf-8")
    (DATA_DIR / "compounds.json").write_text(json.dumps(COMPOUNDS, indent=2), encoding="utf-8")
    print(f"Wrote {len(elements)} element/orbital entries and {len(COMPOUNDS)} compound entries.")


if __name__ == "__main__":
    main()
