"""Edwards Aquifer Protection Program zones (30 TAC Ch. 213) on a tract.

Zones come from TCEQ's GIS layer (src/ingestion/fetch_edwards_zones.py);
rule statements come from data/curated/edwards_rules.json, whose quotes are
checked word for word by src/profiling/check_edwards_rules.py.
"""

import json
from pathlib import Path

import numpy as np
import streamlit as st

import geo
from matching.floodplain import sample_points

ROOT = Path(__file__).resolve().parents[2]
ZONES = ROOT / "data/processed/water_context/boundaries/edwards_zones.geojson"
RULES = ROOT / "data/curated/edwards_rules.json"
MANIFEST = ROOT / "data/raw/external/tceq_edwards_zones/manifest.json"

RECHARGE = "Edwards Aquifer Recharge Zone"
TRANSITION = "Edwards Aquifer Transition Zone"
CONTRIBUTING = "Edwards Aquifer Contributing Zone"
CONTRIB_IN_TRANSITION = ("Edwards Aquifer Contributing Zone within the "
                         "Transition Zone")
SHORT = {RECHARGE: "recharge", TRANSITION: "transition",
         CONTRIBUTING: "contributing",
         CONTRIB_IN_TRANSITION: "contributing-within-transition"}


@st.cache_resource
def load_zones():
    if not ZONES.exists():
        return []
    return geo.load_polygons(ZONES, keep_fields=["TYPE"])


@st.cache_data
def load_rules():
    return json.loads(RULES.read_text()) if RULES.exists() else {}


def source_date():
    if MANIFEST.exists():
        info = json.loads(MANIFEST.read_text())
        return (info.get("data_last_edited_utc") or "")[:10], \
            (info.get("retrieved_at_utc") or "")[:10]
    return None, None


def _inside_feature(feature, points):
    hit = np.zeros(len(points), dtype=bool)
    for exterior, holes in feature["parts"]:
        part = exterior.contains_points(points)
        for hole in holes:
            part &= ~hole.contains_points(points)
        hit |= part
    return hit


def zones_at(lat, lon, rings=None):
    """Share of the tract (or just the point, without an outline) in each
    Edwards zone. Returns {} outside every zone."""
    zones = load_zones()
    if not zones:
        return {}
    if rings:
        points = sample_points(rings, n=1500)
    else:
        points = np.empty((0, 2))
    if len(points) == 0:
        points = np.array([[lon, lat]])
    x0, y0 = points.min(axis=0)
    x1, y1 = points.max(axis=0)
    shares = {}
    for feature in zones:
        bx0, by0, bx1, by1 = feature["bbox"]
        if bx1 < x0 or bx0 > x1 or by1 < y0 or by0 > y1:
            continue
        share = float(_inside_feature(feature, points).mean())
        if share:
            name = feature["props"].get("TYPE")
            shares[name] = shares.get(name, 0.0) + share
    return {k: min(v, 1.0) for k, v in shares.items()}


def office_for(county):
    offices = load_rules().get("offices", {})
    for name, info in offices.items():
        if isinstance(info, dict) and county in info.get("counties", []):
            return name, info["phone"]
    return None, None


def assess(shares, acres, lots, county):
    """Plain-language finding for a buyer. Returns None outside the zones,
    else {"status", "headline", "lines": [(text, cite)], "todo": (...)}."""
    if not shares:
        return None
    rules = load_rules().get("rules", {})

    def cite(*keys):
        return "; ".join(rules[k]["cite"] for k in keys if k in rules)

    recharge = shares.get(RECHARGE, 0)
    transition = shares.get(TRANSITION, 0) + shares.get(
        CONTRIB_IN_TRANSITION, 0)
    contributing = shares.get(CONTRIBUTING, 0) + shares.get(
        CONTRIB_IN_TRANSITION, 0)
    big_single_lot = bool(acres and acres > 5)
    office, phone = office_for(county)
    lines = []
    if recharge:
        where = ("The whole tract is" if recharge > 0.98 else
                 f"{recharge:.0%} of the tract is")
        lines.append((
            f"{where} on the Edwards Aquifer recharge zone. Building there "
            "(homes, roads, clearing) needs a TCEQ-approved Water Pollution "
            "Abatement Plan before construction starts, recorded in the "
            "deed records.",
            cite("plan_required", "wpap", "deed_recordation")))
        if contributing and recharge < 0.98:
            lines.append(("Because part of the site is on the recharge "
                          "zone, the whole site is treated as recharge zone "
                          "for these rules.", cite("partial_site")))
        lines.append((
            "Exception: one house on a lot larger than 5 acres is not a "
            "regulated activity"
            + (f" — this {acres:,.1f}-acre tract qualifies for a single home, "
               "but subdividing it would not." if big_single_lot else
               (f" — this {acres:,.1f}-acre tract is too small for that "
                "exception." if acres else ".")),
            cite("recharge_single_family_exclusion")))
        lines.append((
            "Septic: at least 1 acre per house (even on public water), "
            "plans by a professional engineer or sanitarian, and drain "
            "fields at least 150 ft from caves, sinkholes and other recharge "
            "features.",
            cite("ossf_min_lot", "ossf_engineer", "ossf_feature_setback")))
        status = "check"
        headline = ("Over the Edwards Aquifer recharge zone: extra TCEQ "
                    "rules for building and septic.")
        todo = ("Ask whether you'll need an Edwards Aquifer protection plan",
                "A Water Pollution Abatement Plan adds engineering cost and "
                "review time before you can build or subdivide; ask the "
                "seller whether one was already approved and recorded.",
                f"TCEQ {office}, {phone}" if office
                else "TCEQ Edwards Aquifer Protection Program")
    elif contributing:
        subdividing = lots and lots >= 2
        lines.append((
            "On the Edwards Aquifer contributing zone. Projects that disturb "
            "5 or more acres (counting all phases of a subdivision) need a "
            "TCEQ Contributing Zone Plan before construction.",
            cite("contributing_threshold")))
        lines.append(("One house on a lot larger than 5 acres is excluded.",
                      cite("contributing_single_family_exclusion")))
        if transition:
            lines.append(("Part of it is also in the transition zone, where "
                          "fuel or chemical storage tanks need a TCEQ plan.",
                          cite("storage_tanks")))
        status = "check" if subdividing or (acres and acres >= 5) else "good"
        headline = "On the Edwards Aquifer contributing zone."
        todo = (("Ask TCEQ whether a Contributing Zone Plan applies",
                 "Needed if building or subdividing disturbs 5+ acres.",
                 f"TCEQ {office}, {phone}" if office
                 else "TCEQ Edwards Aquifer Protection Program")
                if status == "check" else None)
    else:
        lines.append(("In the Edwards Aquifer transition zone: fuel or "
                      "chemical storage tanks need a TCEQ plan.",
                      cite("storage_tanks")))
        status, headline, todo = ("good", "In the Edwards Aquifer transition "
                                  "zone (few extra rules for homes).", None)
    edited, retrieved = source_date()
    return {"status": status, "headline": headline, "lines": lines,
            "todo": todo, "recharge": recharge, "shares": shares,
            "source": (f"TCEQ Edwards Aquifer zones (data edited {edited}, "
                       f"retrieved {retrieved}); rule quotes verified "
                       f"{(load_rules().get('checked_at_utc') or '')[:10]}.")}
