"""Build one facts file per Texas county from the pipeline's processed data.

Output: data/processed/site/county_facts/<slug>.json plus index.json.
Every fact carries its source and as-of so pages can cite it. A county only
gets a rules section when verified, quoted rules exist for it.

Run: python src/site/build_county_facts.py
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from rank_rules import display

ROOT = Path(__file__).resolve().parents[2]
P = ROOT / "data" / "processed"
OUT = P / "site" / "county_facts"
RECENT_FROM = 2015          # "recent" wells, matches the GCD coverage window
MIN_DISTRICT_SHARE = 0.10   # a district counts for a county above this share
# Drinking-water reference levels used only to describe samples.
LIMITS = {"TDS": (1000, "mg/L", "TCEQ secondary standard"),
          "Nitrate (as N)": (10, "mg/L", "EPA/TCEQ maximum contaminant level"),
          "Arsenic": (10, "µg/L", "EPA/TCEQ maximum contaminant level"),
          "Fluoride": (4, "mg/L", "EPA/TCEQ maximum contaminant level")}


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") + "-county"


def key(s):
    return s.astype(str).str.strip().str.upper()


def rank_of(series):
    """1 = highest value; NaN stays NaN."""
    return series.rank(ascending=False, method="min")


def num(x, nd=0):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return None
    return round(float(x), nd) if nd else int(round(float(x)))


def well_stats():
    cols = ["report_id", "county", "year", "proposed_use", "total_depth_ft",
            "static_level_ft", "yield_gpm", "water_supply_use"]
    w = pd.read_csv(P / "groundwater" / "well_subsurface.csv", usecols=cols)
    w["k"] = key(w["county"])
    ctx = pd.read_csv(P / "water_context" / "well_context.csv",
                      usecols=["report_id", "gcd", "major_aquifer"])
    w = w.merge(ctx, on="report_id", how="left")
    return w


def aggregate_wells(w):
    sup = w[w["water_supply_use"].fillna(False).astype(bool)]
    rec = sup[sup["year"] >= RECENT_FROM]
    dom = rec[rec["proposed_use"] == "Domestic"]
    g = pd.DataFrame({
        "reports_all": w.groupby("k").size(),
        "supply_wells_recent": rec.groupby("k").size(),
        "domestic_wells_recent": dom.groupby("k").size(),
        "median_depth_ft": dom.groupby("k")["total_depth_ft"].median(),
        "depth_n": dom.groupby("k")["total_depth_ft"].count(),
        "median_yield_gpm": dom.groupby("k")["yield_gpm"].median(),
        "yield_n": dom.groupby("k")["yield_gpm"].count(),
        "median_static_ft": dom.groupby("k")["static_level_ft"].median(),
        "static_n": dom.groupby("k")["static_level_ft"].count(),
    }).fillna({"supply_wells_recent": 0, "domestic_wells_recent": 0,
               "depth_n": 0, "yield_n": 0, "static_n": 0})
    return g


def districts_by_county(w):
    rec = w[w["year"] >= RECENT_FROM].dropna(subset=["gcd"])
    tot = w[w["year"] >= RECENT_FROM].groupby("k").size()
    share = (rec.groupby(["k", "gcd"]).size() / tot).dropna()
    out = {}
    for (k, d), s in share.items():
        if s >= MIN_DISTRICT_SHARE:
            out.setdefault(k, []).append((d, float(s)))
    for k in out:
        out[k].sort(key=lambda t: -t[1])
    in_gcd = rec.groupby("k").size() / tot
    return out, in_gcd


def aquifers_by_county(w):
    d = w[w["year"] >= RECENT_FROM].dropna(subset=["major_aquifer"])
    tot = w[w["year"] >= RECENT_FROM].groupby("k").size()
    s = (d.groupby(["k", "major_aquifer"]).size() / tot).dropna()
    out = {}
    for (k, a), v in s.items():
        if v >= 0.10:
            out.setdefault(k, []).append((a, float(v)))
    for k in out:
        out[k].sort(key=lambda t: -t[1])
    return out


def quality():
    q = pd.read_csv(P / "water_context" / "gwdb_quality.csv",
                    usecols=["state_well_number", "constituent", "value",
                             "unit", "sample_year"],
                    dtype={"state_well_number": str})
    w = pd.read_csv(P / "water_context" / "gwdb_wells.csv",
                    usecols=["state_well_number", "county"],
                    dtype={"state_well_number": str}).drop_duplicates("state_well_number")
    q = q[q["sample_year"] >= 2000].merge(w, on="state_well_number")
    q["k"] = key(q["county"])
    out = {}
    for (k, c), g in q.groupby(["k", "constituent"]):
        if c not in LIMITS or len(g) < 10:
            continue
        lim, unit, basis = LIMITS[c]
        out.setdefault(k, {})[c] = {
            "samples": int(len(g)), "wells": int(g["state_well_number"].nunique()),
            "median": num(g["value"].median(), 2), "unit": unit,
            "limit": lim, "limit_basis": basis,
            "share_over_limit": num((g["value"] > lim).mean(), 3),
            "years": "2000-%d" % int(g["sample_year"].max())}
    return out


def level_change():
    c = pd.read_csv(P / "water_context" / "gwdb_level_change.csv",
                    usecols=["change_ft", "county", "early_n", "recent_n"])
    c["k"] = key(c["county"])
    g = c.groupby("k")["change_ft"].agg(["median", "count"])
    g["declining"] = c.assign(d=c["change_ft"] > 0).groupby("k")["d"].mean()
    return g[g["count"] >= 5]


def drought():
    d = pd.read_csv(P / "drought" / "county_year_dsci.csv")
    d["k"] = key(d["county"])
    last = int(d["year"].max())
    out = {}
    for k, g in d.groupby("k"):
        recent = g[g["year"] >= last - 4]
        out[k] = {"fips": int(g["FIPS"].iloc[0]),
                  "recent_avg_dsci": num(recent["dsci"].mean(), 1),
                  "pct_weeks_d2_plus_recent": num(recent["pct_weeks_d2_plus"].mean(), 3),
                  "years": f"{last - 4}-{last}",
                  "long_avg_dsci": num(g["dsci"].mean(), 1)}
    return out


def permits():
    p = pd.read_csv(P / "map" / "texas_county_building_permits.csv")
    p["k"] = key(p["county"])
    last = int(p["year"].max())
    out = {}
    for k, g in p.groupby("k"):
        a = g[g["year"] >= last - 4]["permitted_housing_units"].sum()
        b = g[(g["year"] >= last - 14) & (g["year"] <= last - 10)]["permitted_housing_units"].sum()
        out[k] = {"recent_units": int(a), "earlier_units": int(b),
                  "recent_years": f"{last - 4}-{last}",
                  "earlier_years": f"{last - 14}-{last - 10}"}
    return out


def frac():
    f = pd.read_csv(P / "frac_water" / "texas_frac_jobs.csv",
                    usecols=["county", "year", "water_gal"])
    f["k"] = key(f["county"])
    last = int(f["year"].max())
    r = f[f["year"] >= last - 4]
    g = r.groupby("k").agg(jobs=("year", "size"), gal=("water_gal", "sum"))
    return {k: {"jobs": int(v.jobs), "water_acre_ft": num(v.gal / 325851),
                "years": f"{last - 4}-{last}"} for k, v in g.iterrows() if v.jobs}


def gcd_rules():
    g = json.loads((P / "gcd_rules" / "gcd_rules.json").read_text())
    return g["field_labels"], g["districts"]


def main():
    started = datetime.now(timezone.utc)
    w = well_stats()
    g = aggregate_wells(w)
    dist, in_gcd = districts_by_county(w)
    aqs = aquifers_by_county(w)
    qual, lvl, dro, per, fra = quality(), level_change(), drought(), permits(), frac()
    area = pd.read_csv(P / "map" / "texas_county_land_area.csv")
    area["k"] = key(area["county"])
    area = area.set_index("k")["land_area_sq_mi"]
    names = {key(pd.Series([n]))[0]: n for n in
             pd.read_csv(P / "drought" / "county_year_dsci.csv")["county"].unique()}
    labels, rules = gcd_rules()
    ossf = json.loads((P / "ossf_rules" / "ossf_local_normalized.json").read_text())
    ossf = {key(pd.Series([c]))[0]: v for c, v in ossf.items()}

    # ranks (only counties with a usable number)
    ok_depth = g["depth_n"] >= 30
    g["depth_rank"] = rank_of(g["median_depth_ft"].where(ok_depth))
    g["wells_rank"] = rank_of(g["supply_wells_recent"])
    n_depth = int(ok_depth.sum())

    OUT.mkdir(parents=True, exist_ok=True)
    index = []
    for k, name in sorted(names.items(), key=lambda t: t[1]):
        r = g.loc[k] if k in g.index else None
        facts = {"county": name, "slug": slugify(name), "fips": dro[k]["fips"],
                 "land_area_sq_mi": num(area.get(k), 0)}
        if r is not None:
            facts["wells"] = {
                "reports_all_time": int(r.reports_all),
                "supply_wells_recent": int(r.supply_wells_recent),
                "domestic_wells_recent": int(r.domestic_wells_recent),
                "recent_from": RECENT_FROM,
                "median_depth_ft": num(r.median_depth_ft) if r.depth_n >= 30 else None,
                "median_yield_gpm": num(r.median_yield_gpm, 1) if r.yield_n >= 30 else None,
                "median_static_level_ft": num(r.median_static_ft) if r.static_n >= 30 else None,
                "depth_n": int(r.depth_n), "yield_n": int(r.yield_n), "static_n": int(r.static_n),
                "depth_rank": num(r.depth_rank) if ok_depth[k] else None,
                "depth_rank_of": n_depth,
                "supply_wells_rank": num(r.wells_rank), "supply_wells_rank_of": len(g),
                "source": "TWDB Submitted Driller Reports (SDR), domestic wells drilled since %d" % RECENT_FROM}
        if k in aqs:
            facts["aquifers"] = [{"name": a, "share": round(s, 2)} for a, s in aqs[k]]
        if k in lvl.index:
            facts["water_level_trend"] = {
                "wells": int(lvl.loc[k, "count"]),
                "median_change_ft": num(lvl.loc[k, "median"], 1),
                "share_deeper": num(lvl.loc[k, "declining"], 2),
                "periods": "2001-2010 vs 2017-2026",
                "source": "TWDB Groundwater Database; positive = water level is deeper now"}
        if k in qual:
            facts["quality"] = {"source": "TWDB Groundwater Database samples", "by_constituent": qual[k]}
        facts["drought"] = dro[k]
        facts["permits"] = per.get(k)
        if k in fra:
            facts["frac_water"] = fra[k]
        # groundwater districts and verified rules
        ds = []
        for d, s in dist.get(k, []):
            entry = {"name": d, "share_of_recent_wells": round(s, 2), "rules": None}
            if d in rules:
                entry["rules"] = {"label_map": labels, **rules[d]}
                entry["rules"]["display"] = display(rules[d])
            ds.append(entry)
        facts["districts"] = ds
        facts["share_of_wells_in_a_district"] = num(in_gcd.get(k), 2)
        if k in ossf:
            facts["septic"] = ossf[k]
        verified = bool(facts.get("septic")) or any(d["rules"] for d in ds)
        enough = r is not None and r.depth_n >= 30
        facts["has_verified_rules"] = verified
        facts["indexable"] = bool(verified and enough)
        facts["built_at"] = started.isoformat()
        (OUT / (facts["slug"] + ".json")).write_text(json.dumps(facts, indent=1, default=str))
        index.append({"county": name, "slug": facts["slug"], "fips": facts["fips"],
                      "has_verified_rules": verified, "indexable": facts["indexable"]})
    (OUT / "index.json").write_text(json.dumps({"built_at": started.isoformat(), "counties": index}, indent=1))
    n = sum(c["indexable"] for c in index)
    print(f"wrote {len(index)} county files; {n} indexable (verified rules + enough well data)")


if __name__ == "__main__":
    main()
