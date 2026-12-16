"""Search and lookup API for XPSLab element and compound/oxide databases."""

import json
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent.parent / "data"

_ELEMENTS = None
_COMPOUNDS = None


def get_elements():
    global _ELEMENTS
    if _ELEMENTS is None:
        _ELEMENTS = json.loads((DATA_DIR / "elements.json").read_text(encoding="utf-8"))
    return _ELEMENTS


def get_compounds():
    global _COMPOUNDS
    if _COMPOUNDS is None:
        _COMPOUNDS = json.loads((DATA_DIR / "compounds.json").read_text(encoding="utf-8"))
    return _COMPOUNDS


def query_database(q="", category="", element="", be=None, tol=1.5, source="Al", limit=200):
    """Search compounds (and optionally elements) by text, category, element, or BE window."""
    q_low = (q or "").strip().lower()
    cat_low = (category or "").strip().lower()
    elem_clean = (element or "").strip()

    compounds = get_compounds()
    comp_hits = []
    for item in compounds:
        if cat_low and cat_low != "all":
            if cat_low == "oxides" and item["category"] != "oxide":
                continue
            elif cat_low == "hydroxides" and item["category"] not in ("hydroxide", "carbonate"):
                continue
            elif cat_low not in ("oxides", "hydroxides") and item["category"].lower() != cat_low:
                continue
        if elem_clean and item["element"].lower() != elem_clean.lower():
            continue
        if be is not None:
            lo, hi = item["be_range"]
            if not (lo - tol <= be <= hi + tol or abs(item["be"] - be) <= tol):
                continue
        if q_low:
            hay = " ".join([
                item["compound"],
                item["formula"],
                item["element"],
                item["orbital"],
                item["oxidation_state"],
                item["category"],
                item.get("satellite", ""),
                item.get("notes", ""),
            ]).lower()
            if q_low not in hay:
                continue
        entry = dict(item)
        if be is not None:
            entry["delta_be_from_query"] = round(item["be"] - be, 3)
        comp_hits.append(entry)

    if be is not None:
        comp_hits.sort(key=lambda r: abs(r["be"] - be))

    elements = get_elements()
    elem_hits = []
    for item in elements:
        if item["scale"] != "BE":
            continue
        if source and item["source"] not in ("Any", source):
            continue
        if elem_clean and item["element"].lower() != elem_clean.lower():
            continue
        if be is not None and abs(item["energy"] - be) > max(tol, 3.0):
            continue
        if q_low:
            hay = f"{item['element']} {item['orbital']} {item['label']}".lower()
            if q_low not in hay:
                continue
        elem_hits.append(item)

    if be is not None:
        elem_hits.sort(key=lambda r: abs(r["energy"] - be))

    return {
        "compounds": comp_hits[:limit],
        "compound_total": len(comp_hits),
        "elements": elem_hits[:limit],
        "element_total": len(elem_hits),
    }


def lookup_rsf(element, orbital, source="Al"):
    """Find best matching RSF and atomic mass for an element + orbital."""
    el_low = (element or "").strip().lower()
    orb_low = (orbital or "").strip().lower().replace(" ", "")
    if not el_low:
        return None

    candidates = [
        e for e in get_elements()
        if e["element"].lower() == el_low and e["scale"] == "BE" and e["source"] in (source, "Any")
    ]
    if not candidates:
        return None

    # Exact orbital match first, preferring specific X-ray source
    exact = [c for c in candidates if c["orbital"].lower().replace(" ", "") == orb_low]
    if exact:
        exact.sort(key=lambda c: (0 if c["source"] == source else 1, -c["rsf"]))
        return exact[0]

    # Prefix match (e.g., "Mo 3d" -> "3d" or "3d5/2")
    partial = [
        c for c in candidates
        if orb_low and (c["orbital"].lower().startswith(orb_low) or orb_low.startswith(c["orbital"].lower()))
    ]
    if partial:
        partial.sort(key=lambda c: (0 if c["source"] == source else 1, -c["rsf"]))
        return partial[0]

    candidates.sort(key=lambda c: -c["rsf"])
    return candidates[0]
