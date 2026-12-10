#!/usr/bin/env python3
"""Back-test of the Land check's well predictions (leave-future-out).

For each test well (a water-supply well finished AFTER the cutoff date) we
compute what the app would have shown using ONLY wells finished on or before
the cutoff: the median depth, depth to water and yield of the driller reports
within 5 miles (water-supply wells, report years from 2001, location-error
reports dropped; the app's defaults), then compare with the well's own
reported value.  Neighbor search uses the app's own `within_radius`; the
medians are the same expressions as `site_report.collect`.  `verify_against_app`
proves the equality on a sample by calling the app's code directly.

Also: baselines (statewide median, same-county median), calibration of the
neighbors' spread, the aquifer inference (`water_rules.match_aquifers`) at
GWDB wells with a recorded aquifer, and the dry-hole share.

Re-run:  PYTHONPATH=src:src/visualization python tests/accuracy/backtest.py \
             [--cutoff 2025-06-30] [--n 4000] [--seed 7] [--robust-cutoff 2025-12-31]
Writes docs/accuracy/backtest_results.json (docs/accuracy/BACKTEST.md is
written by hand from it).
"""
import argparse
import json
import logging
import re
import sys
import time
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src/visualization"), str(ROOT / "src")]
logging.getLogger("streamlit").setLevel(logging.ERROR)

WELLS_CSV = ROOT / "data/processed/groundwater/well_subsurface.csv"
GWDB_CSV = ROOT / "data/processed/water_context/gwdb_wells.csv"
OUT_JSON = ROOT / "docs/accuracy/backtest_results.json"

RADIUS_MI = 5            # the app's default (groundwater_page.DEFAULT_RADIUS_MI)
START_YEAR = 2001        # the app's CORE_START_YEAR
MIN_ESTIMATE = 10        # groundwater_page.MIN_WELLS_FOR_ESTIMATE
LIMITED = 20             # water.yaml samples.min_reports: "limited data"
N_BINS = [("under 10", 0, 9), ("10-19", 10, 19), ("20-49", 20, 49),
          ("50 or more", 50, 10 ** 9)]
BANDS = [("predicted under 150 ft", 0, 150), ("predicted 150-400 ft", 150, 400),
         ("predicted 400 ft or more", 400, 10 ** 9)]
MEASURES = {"depth": ("total_depth_ft", "ft"),
            "level": ("static_level_ft", "ft"),
            "yield": ("yield_gpm", "gpm")}

# ---------------------------------------------------------------- regions
_R = {
    "Panhandle / High Plains": """Dallam Sherman Hansford Ochiltree Lipscomb Hartley Moore
        Hutchinson Roberts Hemphill Oldham Potter Carson Gray Wheeler Deaf-Smith Randall
        Armstrong Donley Collingsworth Parmer Castro Swisher Briscoe Hall Childress Bailey
        Lamb Hale Floyd Motley Cochran Hockley Lubbock Crosby Dickens Yoakum Terry Lynn
        Garza Kent""",
    "Hill Country": """Kerr Kendall Bandera Blanco Gillespie Llano Burnet Travis Hays
        Comal Medina Real Kimble Mason San-Saba Menard Edwards Bexar Sutton Schleicher
        McCulloch Concho Mills Lampasas""",
    "Gulf Coast": """Harris Galveston Brazoria Fort-Bend Chambers Jefferson Orange
        Matagorda Jackson Calhoun Victoria Refugio Aransas San-Patricio Nueces Kleberg
        Kenedy Willacy Cameron Liberty Waller Wharton Montgomery Colorado Austin Lavaca
        Hardin""",
    "East Texas": """Smith Gregg Rusk Cherokee Nacogdoches Angelina Shelby Panola
        Harrison Upshur Wood Henderson Anderson Houston Trinity Polk Tyler Jasper Newton
        San-Jacinto Walker Sabine San-Augustine Van-Zandt Marion Cass Bowie Red-River
        Titus Camp Morris Franklin Hopkins Lamar Delta Rains Grimes Leon Madison
        Freestone Kaufman""",
    "West Texas": """El-Paso Hudspeth Culberson Jeff-Davis Presidio Brewster Pecos
        Reeves Loving Ward Winkler Ector Midland Andrews Martin Howard Glasscock Reagan
        Upton Crane Terrell Crockett Irion Mitchell Dawson Gaines Borden Scurry
        Sterling Coke""",
    "South Texas": """Webb Zapata Starr Hidalgo Maverick Dimmit Zavala Frio La-Salle
        McMullen Live-Oak Bee Duval Jim-Wells Brooks Atascosa Wilson Karnes Goliad
        Gonzales De-Witt Uvalde Kinney Val-Verde Guadalupe""",
}


def _key(name):
    return re.sub(r"[^a-z]", "", str(name).lower())


COUNTY_REGION = {_key(c): r for r, names in _R.items() for c in names.split()}
OTHER_REGION = "Central / North Texas"
REGIONS = list(_R) + [OTHER_REGION]


def region_of(county):
    return COUNTY_REGION.get(_key(county), OTHER_REGION)


# ------------------------------------------------------------------ data
def load_wells(path=WELLS_CSV):
    """The well table with the app's column conventions (see
    groundwater_page.load_wells), plus a parsed completion date."""
    from common import label_counties
    w = pd.read_csv(path, low_memory=False, usecols=[
        "report_id", "latitude", "longitude", "county", "year",
        "location_error", "drilling_end_date", "total_depth_ft",
        "static_level_ft", "artesian", "yield_gpm", "water_supply_use",
        "plugged_within_48h", "company_name"])
    w["county"] = label_counties(w["county"].astype("object"))
    w["year"] = w["year"].astype("Int64")
    for col in ["artesian", "water_supply_use", "plugged_within_48h"]:
        w[col] = w[col].astype(str).eq("True")
    w["location_error"] = (pd.to_numeric(w["location_error"], errors="coerce")
                           .fillna(0).astype(int))
    w["done"] = pd.to_datetime(w["drilling_end_date"], errors="coerce")
    return w


def split(wells, cutoff):
    """(training, test pool). Training: finished on or before the cutoff and
    what the app's default search would have used (supply, year 2001+,
    location-error reports dropped). Test pool: water-supply wells finished
    after the cutoff with a trustworthy location."""
    cutoff = pd.Timestamp(cutoff)
    ok = (wells["water_supply_use"] & (wells["location_error"] == 0)
          & wells["latitude"].notna() & wells["longitude"].notna())
    train = wells[ok & (wells["done"] <= cutoff)
                  & wells["year"].between(START_YEAR, 3000)]
    test = wells[ok & (wells["done"] > cutoff)].copy()
    return train.sort_values("latitude").reset_index(drop=True), \
        test.reset_index(drop=True)


def sample_test(pool, n, seed):
    """Region-stratified sample with equal allocation (capped at what a region
    has; the shortfall goes to the others). Each row gets weight =
    pool size / sample size of its region, so weighted statistics describe the
    whole test pool."""
    pool = pool.copy()
    pool["region"] = pool["county"].map(region_of)
    sizes = pool["region"].value_counts()
    alloc, left, open_ = {}, n, list(sizes.index)
    while open_ and left > 0:
        share = left // len(open_) or 1
        done = [r for r in open_ if sizes[r] <= share]
        if not done:
            for r in open_:
                alloc[r] = share
            break
        for r in done:
            alloc[r] = int(sizes[r])
            left -= int(sizes[r])
            open_.remove(r)
    rng = np.random.default_rng(seed)
    parts = []
    for r, k in alloc.items():
        part = pool[pool["region"] == r]
        parts.append(part.iloc[np.sort(rng.choice(len(part), size=min(k, len(part)),
                                                   replace=False))])
    s = pd.concat(parts).reset_index(drop=True)
    s["weight"] = s["region"].map(sizes) / s["region"].map(s["region"].value_counts())
    return s


# ------------------------------------------------- the app's prediction
def neighbors(train, lat, lon, radius=RADIUS_MI):
    """Training reports within `radius` mi: the app's `within_radius`, run on
    a latitude slice (a superset of its bounding box, so the same result)."""
    from groundwater_page import within_radius
    dlat = radius / 69.0
    lo = np.searchsorted(train["latitude"].to_numpy(), lat - dlat, "left")
    hi = np.searchsorted(train["latitude"].to_numpy(), lat + dlat, "right")
    return within_radius(train.iloc[lo:hi], lat, lon, radius, "latitude",
                         "longitude")


def app_facts(near):
    """The numbers the Land check shows: the same expressions as
    site_report.collect (median depth, median level of non-artesian wells,
    median yield) and the dry-hole share."""
    depths = near["total_depth_ft"].dropna()
    levels = near.loc[~near["artesian"], "static_level_ft"].dropna()
    yields = near["yield_gpm"].dropna()
    return {"reports": len(near),
            "depth": depths, "level": levels, "yield": yields,
            "dry_rate": (float(near["plugged_within_48h"].mean())
                         if len(near) >= MIN_ESTIMATE else None)}


def verify_against_app(train, sample, k=12, seed=1):
    """Prove `neighbors` + `app_facts` equal the app's own code
    (groundwater_page.nearby and site_report.collect) on k sample sites."""
    import streamlit as st
    import groundwater_page as gp
    import site_report
    import water_context
    _quiet()
    st.session_state["exclude_location_error"] = True
    water_context.available = lambda: False          # skip the lab-data parts
    site_report.oil_gas_at = lambda *a, **k_: (_ for _ in ()).throw(
        RuntimeError("offline"))                       # no network
    rows = sample.sample(min(k, len(sample)), random_state=seed)
    bad = []
    for _, r in rows.iterrows():
        mine = app_facts(neighbors(train, r.latitude, r.longitude))
        N = gp.nearby(train, r.latitude, r.longitude, RADIUS_MI,
                      (START_YEAR, int(train["year"].max())), True)
        facts = site_report.collect(train, N["near"], r.latitude, r.longitude,
                                    RADIUS_MI, N["county"], N["dry_rate"],
                                    N["state_dry_rate"],
                                    (START_YEAR, int(train["year"].max())))

        def same(a, b):
            return (a is None and b is None) or (
                a is not None and b is not None and abs(a - b) < 1e-9)
        m = lambda s: float(s.median()) if len(s) else None  # noqa: E731
        ok = (mine["reports"] == facts["reports"]
              and same(m(mine["depth"]), facts["depth_ft"])
              and same(m(mine["level"]), facts["level_ft"])
              and same(m(mine["yield"]), facts["yield_gpm"])
              and same(mine["dry_rate"], N["dry_rate"]))
        if not ok:
            bad.append(int(r.report_id))
    return {"sites_checked": int(len(rows)), "all_equal": not bad,
            "mismatching_report_ids": bad}


def evaluate_wells(train, sample):
    """Prediction, spread and baselines for every sampled test well."""
    state = {m: float(train[c].median()) for m, (c, _) in MEASURES.items()}
    state["level"] = float(train.loc[~train["artesian"], "static_level_ft"].median())
    by_county = {}
    for m, (c, _) in MEASURES.items():
        t = train if m != "level" else train[~train["artesian"]]
        g = t.groupby("county")[c].agg(["median", "count"])
        by_county[m] = g[g["count"] >= 5]["median"].to_dict()
    recs = []
    for r in sample.itertuples(index=False):
        near = neighbors(train, r.latitude, r.longitude)
        f = app_facts(near)
        rec = {"report_id": r.report_id, "county": r.county, "region": r.region,
               "weight": r.weight, "nn": f["reports"], "dry_pred": f["dry_rate"],
               "dry_actual": bool(r.plugged_within_48h)}
        for m, (col, _) in MEASURES.items():
            v = f[m].to_numpy(float)
            rec[f"{m}_cnt"] = len(v)
            rec[f"{m}_pred"] = float(np.median(v)) if len(v) else np.nan
            for q in (10, 25, 75, 90):
                rec[f"{m}_p{q}"] = (float(np.percentile(v, q))
                                    if len(v) >= MIN_ESTIMATE else np.nan)
            rec[f"{m}_state"] = state[m]
            rec[f"{m}_county"] = by_county[m].get(r.county, state[m])
            act = getattr(r, col)
            if m == "level" and r.artesian:
                act = np.nan
            rec[f"{m}_act"] = act
        recs.append(rec)
    return pd.DataFrame(recs)


# -------------------------------------------------------------- statistics
def wq(v, w, q):
    """Weighted quantile (lower interpolation)."""
    if len(v) == 0:
        return float("nan")
    o = np.argsort(v, kind="stable")
    cw = np.cumsum(w[o])
    i = min(np.searchsorted(cw, q * cw[-1], "left"), len(v) - 1)
    return float(v[o][i])


def wshare(cond, w):
    return float((w * cond).sum() / w.sum()) if len(w) else float("nan")


def stats(d, kind, want=None):
    """Metrics for one measure on arrays in dict d (act, pred, state, county,
    p10.., w). `want` limits the metrics (speed in the bootstrap)."""
    w, act, pred = d["w"], d["act"], d["pred"]
    out = {"n": int(len(act))}
    if len(act) == 0:
        return out
    ae = np.abs(pred - act)
    aes = np.abs(d["state"] - act)
    aec = np.abs(d["county"] - act)
    out["mae"] = wq(ae, w, .5)
    out["mae_state"] = wq(aes, w, .5)
    out["mae_county"] = wq(aec, w, .5)
    out["skill_state"] = 1 - out["mae"] / out["mae_state"] if out["mae_state"] else np.nan
    out["skill_county"] = 1 - out["mae"] / out["mae_county"] if out["mae_county"] else np.nan
    out["beats_county_share"] = wshare(ae < aec, w) + 0.5 * wshare(ae == aec, w)
    out["beats_state_share"] = wshare(ae < aes, w) + 0.5 * wshare(ae == aes, w)
    if kind == "ft":
        out["bias_ft"] = wq(pred - act, w, .5)
        out["x80"] = wq(ae, w, .8)
        out["x80_state"] = wq(aes, w, .8)
        out["x80_county"] = wq(aec, w, .8)
        for t in (25, 50, 100):
            out[f"within{t}ft"] = wshare(ae <= t, w)
            out[f"within{t}ft_county"] = wshare(aec <= t, w)
            out[f"within{t}ft_state"] = wshare(aes <= t, w)
        rel = ae / np.maximum(act, 1.0)
        out["within25pct"] = wshare(rel <= .25, w)
        out["within50pct"] = wshare(rel <= .50, w)
        out["within50pct_county"] = wshare(aec / np.maximum(act, 1.0) <= .5, w)
    else:
        a = np.maximum(act, .1)
        lr = np.abs(np.log2(np.maximum(pred, .1) / a))
        lrc = np.abs(np.log2(np.maximum(d["county"], .1) / a))
        lrs = np.abs(np.log2(np.maximum(d["state"], .1) / a))
        out["within_factor2"] = wshare(lr <= 1, w)
        out["within_factor2_county"] = wshare(lrc <= 1, w)
        out["within_factor2_state"] = wshare(lrs <= 1, w)
        out["within_factor1_5"] = wshare(lr <= np.log2(1.5), w)
        out["typical_factor"] = float(2 ** wq(lr, w, .5))
        out["typical_factor_county"] = float(2 ** wq(lrc, w, .5))
        out["typical_factor_state"] = float(2 ** wq(lrs, w, .5))
        out["skill_factor_county"] = 1 - np.log2(out["typical_factor"]) / np.log2(
            out["typical_factor_county"]) if out["typical_factor_county"] > 1 else np.nan
        out["skill_factor_state"] = 1 - np.log2(out["typical_factor"]) / np.log2(
            out["typical_factor_state"]) if out["typical_factor_state"] > 1 else np.nan
        out["bias_ratio"] = float(2 ** wq(np.log2(np.maximum(pred, .1) / a), w, .5))
    cal = ~np.isnan(d["p25"])
    if cal.any():
        c, ww = cal, w[cal]
        out["cal_n"] = int(c.sum())
        out["cover50"] = wshare((act[c] >= d["p25"][c]) & (act[c] <= d["p75"][c]), ww)
        out["cover80"] = wshare((act[c] >= d["p10"][c]) & (act[c] <= d["p90"][c]), ww)
    if want:
        out = {k: v for k, v in out.items() if k in want or k == "n"}
    return out


def _arrays(D, m, rows):
    d = {k: D[f"{m}_{k}"].to_numpy(float)[rows]
         for k in ("act", "pred", "state", "county", "p10", "p25", "p75", "p90")}
    d["w"] = D["weight"].to_numpy(float)[rows]
    return d


def make_draws(D, B, seed):
    """Cluster bootstrap: resample counties with replacement inside each
    region (wells in one county are not independent), keeping region weights."""
    rng = np.random.default_rng(seed)
    groups = {}
    for i, (r, c) in enumerate(zip(D["region"], D["county"])):
        groups.setdefault(r, {}).setdefault(c, []).append(i)
    draws = []
    for _ in range(B):
        idx = []
        for r, cs in groups.items():
            keys = list(cs)
            for k in rng.integers(0, len(keys), len(keys)):
                idx.extend(cs[keys[k]])
        draws.append(np.array(idx))
    return draws


def with_ci(D, m, kind, mask, draws, want):
    """Point estimates for all metrics; 95% bootstrap intervals for `want`."""
    base = np.flatnonzero(mask)
    pt = stats(_arrays(D, m, base), kind)
    reps = []
    for ix in draws:
        rows = ix[mask[ix]]
        if len(rows) < 5:
            continue
        reps.append(stats(_arrays(D, m, rows), kind, want))
    for k in want:
        vals = np.array([r[k] for r in reps if k in r], dtype=float)
        vals = vals[~np.isnan(vals)]
        if len(vals) > 20 and k in pt:
            pt[k] = {"value": round(float(pt[k]), 4),
                     "lo": round(float(np.percentile(vals, 2.5)), 4),
                     "hi": round(float(np.percentile(vals, 97.5)), 4)}
    return _round(pt)


def _round(o):
    if isinstance(o, dict):
        return {k: _round(v) for k, v in o.items()}
    if isinstance(o, (float, np.floating)):
        return None if np.isnan(o) else round(float(o), 4)
    if isinstance(o, np.integer):
        return int(o)
    return o


CI_FT = ["mae", "x80", "within25ft", "within50ft", "within100ft",
         "within25pct", "within50pct", "skill_state", "skill_county",
         "beats_county_share", "cover50", "cover80", "bias_ft"]
CI_GPM = ["mae", "within_factor2", "within_factor1_5", "typical_factor",
          "skill_state", "skill_county", "skill_factor_county",
          "skill_factor_state", "beats_county_share", "cover50", "cover80",
          "bias_ratio"]
CI_LITE = ["mae", "skill_county", "cover50"]


def analyse_measure(D, m, draws, B_lite):
    kind = MEASURES[m][1]
    has = D[f"{m}_act"].notna().to_numpy() & D[f"{m}_pred"].notna().to_numpy()
    if m == "yield":
        has &= D["yield_act"].to_numpy() > 0
    nn = D["nn"].to_numpy()
    cnt = D[f"{m}_cnt"].to_numpy()
    full = CI_FT if kind == "ft" else CI_GPM
    res = {"unit": kind,
           "all_with_neighbors": with_ci(D, m, kind, has, draws, full),
           "estimate_shown": with_ci(D, m, kind, has & (nn >= MIN_ESTIMATE),
                                     draws, full),
           "coverage_of_test_wells": {
               "share_with_10_or_more_reports": round(float(
                   np.average(nn >= MIN_ESTIMATE, weights=D["weight"])), 4),
               "share_with_20_or_more_reports": round(float(
                   np.average(nn >= LIMITED, weights=D["weight"])), 4),
               "share_with_50_or_more_reports": round(float(
                   np.average(nn >= 50, weights=D["weight"])), 4),
               "share_with_no_reports": round(float(
                   np.average(nn == 0, weights=D["weight"])), 4)}}
    lite = draws[:B_lite]
    res["by_neighbor_count"] = {
        lab: with_ci(D, m, kind, has & (nn >= lo) & (nn <= hi), lite,
                     CI_LITE + (["within50ft", "x80"] if kind == "ft"
                                else ["within_factor2"]))
        for lab, lo, hi in N_BINS if (has & (nn >= lo) & (nn <= hi)).sum() >= 20}
    res["by_region"] = {
        r: with_ci(D, m, kind, has & (nn >= MIN_ESTIMATE) & (D["region"] == r).to_numpy(),
                   lite, CI_LITE + (["within50ft", "x80"] if kind == "ft"
                                    else ["within_factor2"]))
        for r in REGIONS
        if (has & (nn >= MIN_ESTIMATE) & (D["region"] == r).to_numpy()).sum() >= 20}
    pd_ = D["depth_pred"].to_numpy()
    res["by_predicted_depth"] = {
        lab: with_ci(D, m, kind, has & (nn >= MIN_ESTIMATE) & (pd_ >= lo) & (pd_ < hi),
                     lite, CI_LITE + (["within50ft", "x80"] if kind == "ft"
                                      else ["within_factor2"]))
        for lab, lo, hi in BANDS
        if (has & (nn >= MIN_ESTIMATE) & (pd_ >= lo) & (pd_ < hi)).sum() >= 20}
    # Calibration by neighbor count (spread honesty)
    res["calibration_by_neighbor_count"] = {}
    for lab, lo, hi in N_BINS:
        mk = has & (nn >= lo) & (nn <= hi) & (cnt >= MIN_ESTIMATE)
        if mk.sum() >= 20:
            s = stats(_arrays(D, m, np.flatnonzero(mk)), kind, ["cover50", "cover80"])
            res["calibration_by_neighbor_count"][lab] = _round(s)
    return res


# ------------------------------------------------------------- dry holes
def analyse_dry(D, draws):
    ok = D["dry_pred"].notna().to_numpy()
    pred = D["dry_pred"].to_numpy(float)
    act = D["dry_actual"].to_numpy(float)
    w = D["weight"].to_numpy(float)
    state = float(np.average(act, weights=w))   # for reference only

    def f(rows):
        p, a, ww = pred[rows], act[rows], w[rows]
        mean_p = np.average(p, weights=ww)
        mean_a = np.average(a, weights=ww)
        brier = np.average((p - a) ** 2, weights=ww)
        base = np.average((a - mean_a) ** 2, weights=ww)   # constant = new-well rate
        # rank agreement: dry rate among the top-quartile vs bottom-quartile prediction
        qh, ql = wq(p, ww, .75), wq(p, ww, .25)
        hi = a[p >= qh]
        lo = a[p <= ql]
        return {"predicted_mean": mean_p, "actual": mean_a,
                "brier_skill_vs_constant_actual_rate": 1 - brier / base if base else np.nan,
                "actual_in_highest_predicted_quartile": float(hi.mean()) if len(hi) else np.nan,
                "actual_in_lowest_predicted_quartile": float(lo.mean()) if len(lo) else np.nan}
    base_rows = np.flatnonzero(ok)
    pt = f(base_rows)
    res = {"n": int(ok.sum()), "state_new_well_rate_unweighted": None}
    reps = []
    for ix in draws[:300]:
        rows = ix[ok[ix]]
        if len(rows) > 20:
            reps.append(f(rows))
    for k in pt:
        vals = np.array([r[k] for r in reps], dtype=float)
        vals = vals[~np.isnan(vals)]
        res[k] = {"value": round(float(pt[k]), 4),
                  "lo": round(float(np.percentile(vals, 2.5)), 4),
                  "hi": round(float(np.percentile(vals, 97.5)), 4)}
    bins = [(0, .03), (.03, .06), (.06, .10), (.10, .20), (.20, 1.01)]
    res["by_predicted_rate"] = {}
    for lo, hi in bins:
        mk = ok & (pred >= lo) & (pred < hi)
        if mk.sum() >= 20:
            res["by_predicted_rate"][f"{lo:.0%} to {min(hi, 1):.0%}"] = {
                "n": int(mk.sum()),
                "predicted_mean": round(float(np.average(pred[mk], weights=w[mk])), 4),
                "actual": round(float(np.average(act[mk], weights=w[mk])), 4)}
    res.pop("state_new_well_rate_unweighted")
    return res


# --------------------------------------------------------------- aquifers
def analyse_aquifer(train, wells_all_region, seed, n=3000):
    """At GWDB wells with a recorded aquifer, infer the aquifer the way the
    app does (water_rules.match_aquifers) from training-period driller depths
    within 5 mi and the OTHER GWDB wells within 10 mi, and compare."""
    import water_rules
    from common import label_counties
    g = pd.read_csv(GWDB_CSV, dtype={"state_well_number": str})
    g = g.dropna(subset=["latitude", "longitude", "aquifer", "well_depth_ft"])
    g = g[~g["aquifer"].isin(water_rules.NOT_AN_AQUIFER)].reset_index(drop=True)
    g["county"] = label_counties(g["county"].astype("object"))
    g["region"] = g["county"].map(region_of)
    rng = np.random.default_rng(seed)
    per = max(1, n // len(REGIONS))
    pick = []
    for r in REGIONS:
        ix = np.flatnonzero(g["region"] == r)
        pick.extend(rng.choice(ix, size=min(per, len(ix)), replace=False))
    sample = g.iloc[sorted(pick)]
    gl = g.sort_values("latitude").reset_index(drop=True)
    glat = gl["latitude"].to_numpy()
    rows = []
    for t in sample.itertuples(index=False):
        near_d = neighbors(train, t.latitude, t.longitude)
        near_d = near_d[near_d["distance_mi"] > 0.1]     # not the well itself
        lo = np.searchsorted(glat, t.latitude - 10 / 69, "left")
        hi = np.searchsorted(glat, t.latitude + 10 / 69, "right")
        from water_context import _near
        ng = _near(gl.iloc[lo:hi], t.latitude, t.longitude, 10)
        ng = ng[ng["state_well_number"] != t.state_well_number]
        match = water_rules.match_aquifers(
            near_d["total_depth_ft"].dropna().tolist(),
            zip(ng["aquifer"], ng["well_depth_ft"]))
        inferred = match["aquifers"]
        # naive baseline: the most common recorded aquifer within 10 mi
        valid = ng[~ng["aquifer"].isin(water_rules.NOT_AN_AQUIFER)]["aquifer"]
        naive = valid.value_counts().index[0] if len(valid) else None
        shares = valid.value_counts(normalize=True)
        layered = int((shares >= 0.25).sum()) >= 2   # two or more aquifers common nearby
        rows.append({"region": t.region, "made": bool(inferred),
                     "hit": bool(inferred) and t.aquifer in inferred,
                     "top1": bool(inferred) and inferred[0] == t.aquifer,
                     "n_inferred": len(inferred),
                     "naive_hit": naive == t.aquifer, "has_naive": naive is not None,
                     "drillers": len(near_d), "layered": layered})
    R = pd.DataFrame(rows)
    rng2 = np.random.default_rng(seed + 1)

    def summary(df):
        made = df[df["made"]]
        out = {"n_wells": int(len(df)),
               "inference_made_share": round(float(df["made"].mean()), 4),
               "n_made": int(len(made))}
        if len(made):
            out["recorded_in_inferred_share"] = round(float(made["hit"].mean()), 4)
            out["top_ranked_correct_share"] = round(float(made["top1"].mean()), 4)
            out["avg_aquifers_named"] = round(float(made["n_inferred"].mean()), 2)
            nv = df[df["has_naive"]]
            out["naive_most_common_aquifer_share"] = round(float(nv["naive_hit"].mean()), 4)
            nh = nv["naive_hit"].to_numpy(float)
            bs = [rng2.choice(nh, len(nh)).mean() for _ in range(500)]
            out["naive_ci"] = [round(float(np.percentile(bs, 2.5)), 4),
                               round(float(np.percentile(bs, 97.5)), 4)]
            # intervals: bootstrap over wells
            hits = made["hit"].to_numpy(float)
            bs = [rng2.choice(hits, len(hits)).mean() for _ in range(500)]
            out["recorded_in_inferred_ci"] = [round(float(np.percentile(bs, 2.5)), 4),
                                              round(float(np.percentile(bs, 97.5)), 4)]
            top1 = made["top1"].to_numpy(float)
            bs = [rng2.choice(top1, len(top1)).mean() for _ in range(500)]
            out["top_ranked_correct_ci"] = [round(float(np.percentile(bs, 2.5)), 4),
                                            round(float(np.percentile(bs, 97.5)), 4)]
        return out
    res = summary(R)
    res["by_region"] = {r: summary(R[R["region"] == r]) for r in REGIONS
                        if (R["region"] == r).sum() >= 20}
    res["layered_areas"] = summary(R[R["layered"]])
    res["single_aquifer_areas"] = summary(R[~R["layered"]])
    return res


# ------------------------------------------------------------------- main
def run(wells, cutoff, n, seed, B=1000, with_aquifer=True, verify=True,
        log=print):
    t0 = time.time()
    train, pool = split(wells, cutoff)
    sample = sample_test(pool, n, seed)
    log(f"  cutoff {cutoff}: training {len(train):,}, test pool {len(pool):,}, sample {len(sample):,}")
    res = {"meta": {
        "cutoff": str(cutoff), "seed": seed, "sample_requested": n,
        "sample_size": int(len(sample)), "training_wells": int(len(train)),
        "test_pool_wells": int(len(pool)), "radius_mi": RADIUS_MI,
        "min_reports_for_estimate": MIN_ESTIMATE, "limited_data_below": LIMITED,
        "bootstrap_reps": B, "bootstrap": "county-cluster, within region",
        "data_last_completion_date": str(wells["done"].max().date()),
        "test_wells_by_region": sample["region"].value_counts().to_dict(),
        "test_pool_by_region": pool["county"].map(region_of).value_counts().to_dict(),
        "run_date": date.today().isoformat()}}
    if verify:
        res["meta"]["equality_check"] = verify_against_app(train, sample)
        log(f"  equality with app code: {res['meta']['equality_check']}")
    D = evaluate_wells(train, sample)
    log(f"  predictions done ({time.time() - t0:.0f}s)")
    draws = make_draws(D, B, seed + 100)
    for m in MEASURES:
        res[m] = analyse_measure(D, m, draws, min(B, 300))
        log(f"  {m} done ({time.time() - t0:.0f}s)")
    res["dry_hole"] = analyse_dry(D, draws)
    if with_aquifer:
        res["aquifer"] = analyse_aquifer(train, None, seed)
        log(f"  aquifer done ({time.time() - t0:.0f}s)")
    res["meta"]["seconds"] = round(time.time() - t0)
    return res


def _quiet():
    """Streamlit warns about a missing script context when its helpers are
    used outside `streamlit run`; that is expected here."""
    for name in list(logging.root.manager.loggerDict):
        if name.startswith("streamlit"):
            logging.getLogger(name).setLevel(logging.ERROR)


def main(argv=None):
    import streamlit  # noqa: F401  (the app modules we reuse import it)
    _quiet()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--cutoff", default="2025-06-30")
    ap.add_argument("--robust-cutoff", default="2025-12-31",
                    help="second cutoff as a robustness check ('none' to skip)")
    ap.add_argument("--n", type=int, default=4000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--reps", type=int, default=1000)
    ap.add_argument("--out", default=str(OUT_JSON))
    a = ap.parse_args(argv)
    t0 = time.time()
    wells = load_wells()
    print(f"loaded {len(wells):,} reports")
    out = run(wells, a.cutoff, a.n, a.seed, a.reps)
    if a.robust_cutoff.lower() != "none":
        out["robustness"] = {a.robust_cutoff: run(
            wells, a.robust_cutoff, a.n, a.seed, min(a.reps, 500),
            with_aquifer=False, verify=False)}
    out["meta"]["total_seconds"] = round(time.time() - t0)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1))
    print(f"wrote {a.out} in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
