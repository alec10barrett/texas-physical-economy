"""Accuracy audit for Texas Land Check.

Evaluates every tract in tests/accuracy/tracts.yaml exactly as the app does
(land_check.evaluate_site + verdict + key_stats + key_fields), runs checks
against sources the app does not use for the same answer, and merges the
hand-written grades in tests/accuracy/grades.csv.

  python tests/accuracy/run_audit.py                    # run all tracts
  python tests/accuracy/run_audit.py --ids a,b          # only these
  python tests/accuracy/run_audit.py --resume           # skip finished ones
  python tests/accuracy/run_audit.py --shard 1/3        # every 3rd tract
  python tests/accuracy/run_audit.py --build            # (re)write
        docs/accuracy/results.csv and results.json from the saved raw files

Raw per-tract output goes to tests/accuracy/_raw/<id>.json (not committed).
A tract whose lookups failed is re-run once after the pass and both
attempts are recorded; a lookup that is still failing stays recorded as a
failure (never as an answer).

Needs the data folders (data/processed, data/raw) and network access.
Run with PYTHONPATH=src:src/visualization and the project interpreter.
"""

import argparse
import csv
import dataclasses
import json
import logging
import math
import re
import signal
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT / "src/visualization"), str(ROOT / "src"), str(HERE)]
logging.getLogger("streamlit").setLevel(logging.ERROR)

import yaml  # noqa: E402

import checks  # noqa: E402
import grading  # noqa: E402
from grading import IDENTITY  # noqa: E402
import independent  # noqa: E402

RAW = HERE / "_raw"
OUT = ROOT / "docs/accuracy"
TRACTS = HERE / "tracts.yaml"
GRADES = HERE / "grades.csv"
TIME_LIMIT_S = 420
DROP_KEYS = {"rings", "named_paths", "slope_grid", "geometry", "paths",
             "coords", "features", "table", "chart_wells", "_aquifers"}


# ---------------------------------------------------------------- helpers

def jsonable(x, depth=0):
    """Plain-JSON copy of app output: no geometry, arrays, dataframes."""
    if depth > 6:
        return None
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        return jsonable(dataclasses.asdict(x), depth + 1)
    if isinstance(x, dict):
        return {str(k): jsonable(v, depth + 1) for k, v in x.items()
                if str(k) not in DROP_KEYS}
    if isinstance(x, (list, tuple, set)):
        items = list(x)
        if len(items) > 60:
            items = items[:60]
        return [jsonable(v, depth + 1) for v in items]
    if isinstance(x, float):
        return x if math.isfinite(x) else str(x)
    if isinstance(x, (int, str, bool)) or x is None:
        return x
    try:
        import numpy as np
        if isinstance(x, np.generic):
            return jsonable(x.item(), depth + 1)
    except Exception:  # noqa: BLE001
        pass
    return str(x)[:300]


class Timeout(Exception):
    pass


def _alarm(signum, frame):
    raise Timeout(f"tract took longer than {TIME_LIMIT_S} s")


def clear_caches():
    import streamlit as st
    st.cache_data.clear()


def load_tracts():
    return yaml.safe_load(TRACTS.read_text())["tracts"]


# ------------------------------------------------------------- app output

def evaluate(wells, lat, lon, plan="build"):
    """One app evaluation; returns (record, ok). Never raises."""
    import land_check
    t0 = time.time()
    try:
        facts, R, N, answers, items = land_check.evaluate_site(
            wells, lat, lon, plan=plan)
        failed = land_check.failed_lookups(R)
        v = land_check.verdict(answers, facts, R, R.get("checks") or {},
                               plan)
        stats = land_check.key_stats(facts, R, v)
        fields = land_check.key_fields(facts, R, answers, plan)
        cost = v["cost"]
    except Exception as exc:  # noqa: BLE001 - the audit must keep going
        import traceback
        return {"crashed": f"{type(exc).__name__}: {exc}",
                "trace": traceback.format_exc()[-1500:],
                "seconds": round(time.time() - t0, 1)}, False

    parcel = R.get("parcel") or {}
    road = (R.get("checks") or {}).get("road") or {}
    road_small = {k: v2 for k, v2 in road.items() if k != "named_paths"}
    record = {
        "seconds": round(time.time() - t0, 1),
        "failed_lookups": failed,
        "parcel": jsonable({k: v2 for k, v2 in parcel.items()
                            if k != "rings"}),
        "R": jsonable({
            "county": R.get("county"),
            "parcel_acres": R.get("parcel_acres"),
            "mapped_acres": R.get("mapped_acres"),
            "lots_ready": R.get("lots_ready"),
            "inputs": R.get("inputs"),
            "district_name": R.get("district_name"),
            "has_district_params": R.get("district") is not None,
            "regulation": R.get("regulation"),
            "utility": R.get("utility"),
            "local": R.get("local"),
            "flood": R.get("flood"),
            "constraints": R.get("constraints"),
            "soils": {k: v2 for k, v2 in (R.get("soils") or {}).items()
                      if k in ("summary", "reasons")},
            "terrain": R.get("terrain"),
            "sfha_used": R.get("sfha_used"),
            "steep_used": R.get("steep_used"),
            "easement_acres": R.get("easement_acres"),
            "buildable": R.get("buildable"),
            "edwards_shares": R.get("edwards_shares"),
            "private": R.get("private"),
            "private_low": {k: v2 for k, v2 in
                            (R.get("private_low") or {}).items()
                            if k in ("max_lots", "lot_acres", "binding")},
            "public": R.get("public"),
            "homesite": R.get("homesite"),
            "frontage": R.get("frontage"),
            "septic_min_lots": {k: v2 for k, v2 in
                                (R.get("septic_rules") or {}).items()
                                if k != "state"},
            "parcel_error": R.get("parcel_error"),
            "soils_error": R.get("soils_error"),
            "terrain_error": R.get("terrain_error"),
        }),
        "checks": jsonable({
            "road": road_small,
            "city": (R.get("checks") or {}).get("city"),
            "electric": (R.get("checks") or {}).get("electric"),
            "habitat": (R.get("checks") or {}).get("habitat"),
            "wildfire": (R.get("checks") or {}).get("wildfire"),
        }),
        "facts": jsonable({k: v2 for k, v2 in facts.items()
                           if k not in ("quality",)}),
        "cards": jsonable([{"question": a["question"],
                            "status": a["status"],
                            "headline": a["headline"],
                            "details": list(a.get("details") or [])}
                           for a in answers]),
        "verdict": jsonable({
            "rating": v["rating"], "counts": v["counts"],
            "risks": [land_check.risk_text(a) for a in v["risks"]],
            "opportunities": list(v.get("opportunities") or []),
            "acres_known": v.get("acres_known")}),
        "tiles": jsonable([list(s) for s in stats]),
        "cost": jsonable({
            "typical": cost["typical"], "p10": cost["p10"],
            "p90": cost["p90"], "confidence": cost["confidence"],
            "items": cost["items"], "annual": cost["annual"],
            "annual_total": cost.get("annual_total"),
            "not_priced": cost.get("not_priced"),
            "hidden": cost.get("hidden"),
            "existing_buildings": cost.get("existing_buildings")}),
        "checklist": jsonable([[t, d, who] for t, d, who in items[:8]]),
        "key_fields": jsonable(fields),
    }
    return record, not failed


def run_one(wells, tract, tries=1):
    attempts = []
    for attempt in range(tries):
        signal.signal(signal.SIGALRM, _alarm)
        signal.alarm(TIME_LIMIT_S)
        try:
            rec, ok = evaluate(wells, tract["lat"], tract["lon"])
        except Timeout as exc:
            rec, ok = {"crashed": str(exc), "seconds": TIME_LIMIT_S}, False
        finally:
            signal.alarm(0)
        attempts.append({"failed_lookups": rec.get("failed_lookups"),
                         "crashed": rec.get("crashed"),
                         "seconds": rec.get("seconds")})
        if ok:
            break
        clear_caches()
    rec["attempts"] = attempts
    return rec


def independent_block(tract, rec):
    lat, lon = tract["lat"], tract["lon"]
    out = {"census": independent.census(lat, lon),
           "elevation": independent.elevation_ft(lat, lon)}
    terrain = (rec.get("R") or {}).get("terrain") or {}
    bbox = terrain.get("bbox")
    acres = (rec.get("R") or {}).get("parcel_acres")
    if bbox and len(bbox) == 4 and acres and acres <= 700:
        x0, y0, x1, y1 = bbox
        grid = []
        for fy in (0.15, 0.5, 0.85):
            for fx in (0.15, 0.5, 0.85):
                e = independent.elevation_ft(y0 + (y1 - y0) * fy,
                                             x0 + (x1 - x0) * fx)
                if e.get("elevation_ft") is not None:
                    grid.append(round(e["elevation_ft"], 1))
        out["elevation_grid_ft"] = grid
    return out


def process(wells, tract, rerun_failed=True):
    RAW.mkdir(exist_ok=True)
    rec = run_one(wells, tract)
    rec.update(id=tract["id"], lat=tract["lat"], lon=tract["lon"],
               region=tract["region"], category=tract["category"],
               why=tract["why"])
    rec["independent"] = independent_block(tract, rec)
    (RAW / f"{tract['id']}.json").write_text(
        json.dumps(rec, indent=1, ensure_ascii=False))
    return rec


# ------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ids")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--shard", help="i/n: run tract numbers i, i+n, ...")
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--out-suffix", default="",
                    help="with --build: write results<suffix>.csv/json "
                         "(and COUNTS<suffix>.md) instead of overwriting "
                         "the first run's files, e.g. _after_fixes")
    ap.add_argument("--no-retry", action="store_true")
    ap.add_argument("--extras", action="store_true",
                    help="add the county-line probe to saved raw files")
    args = ap.parse_args()
    tracts = load_tracts()

    if args.build:
        build(tracts, args.out_suffix)
        return
    if args.extras:
        extras(tracts)
        return

    if args.ids:
        wanted = set(args.ids.split(","))
        tracts = [t for t in tracts if t["id"] in wanted]
    if args.shard:
        i, n = (int(x) for x in args.shard.split("/"))
        tracts = [t for k, t in enumerate(tracts) if k % n == i - 1]
    if args.resume:
        tracts = [t for t in tracts if not (RAW / f"{t['id']}.json").exists()]

    import groundwater_page as gw
    wells = gw.load_wells()
    done = []
    for k, t in enumerate(tracts, 1):
        t0 = time.time()
        rec = process(wells, t)
        done.append(rec)
        print(f"[{k}/{len(tracts)}] {t['id']}: {rec.get('seconds')} s "
              f"failed={rec.get('failed_lookups')} "
              f"crashed={rec.get('crashed')} "
              f"({time.time() - t0:.0f} s incl. checks)", flush=True)
        clear_caches()
        wells = gw.load_wells()

    if args.no_retry:
        return
    # One more try, later, for tracts where a live service failed.
    again = [r for r in done if r.get("failed_lookups") or r.get("crashed")]
    for r in again:
        t = next(x for x in load_tracts() if x["id"] == r["id"])
        time.sleep(20)
        clear_caches()
        wells = gw.load_wells()
        first = r.get("attempts") or []
        rec = process(wells, t)
        rec["attempts"] = first + (rec.get("attempts") or [])
        rec["rerun"] = True
        (RAW / f"{t['id']}.json").write_text(
            json.dumps(rec, indent=1, ensure_ascii=False))
        print(f"[retry] {t['id']}: failed={rec.get('failed_lookups')} "
              f"crashed={rec.get('crashed')}", flush=True)


def extras(tracts):
    """County-line probe: distance to another county from the point, and
    the counties at the corners of the parcel's bounding box."""
    for t in tracts:
        path = RAW / f"{t['id']}.json"
        if not path.exists():
            continue
        rec = json.loads(path.read_text())
        census = (rec.get("independent") or {}).get("census") or {}
        base = census.get("county")
        if not base:
            continue
        d, other = independent.county_line_distance(
            t["lat"], t["lon"], base, step_m=(150, 300, 500))
        corners = []
        bbox = ((rec.get("R") or {}).get("terrain") or {}).get("bbox")
        if bbox and len(bbox) == 4:
            x0, y0, x1, y1 = bbox
            for la, lo in ((y0, x0), (y0, x1), (y1, x0), (y1, x1)):
                corners.append(independent.census(la, lo).get("county"))
        rec.setdefault("independent", {})["county_line"] = {
            "distance_m": d, "other_county": other,
            "bbox_corner_counties": corners}
        path.write_text(json.dumps(rec, indent=1, ensure_ascii=False))
        print(f"{t['id']}: line {d} m {other} corners {corners}",
              flush=True)


# ------------------------------------------------------------------ build

def load_grades():
    grades = {}
    if GRADES.exists():
        with GRADES.open(newline="") as f:
            for row in csv.DictReader(f):
                grades[(row["tract_id"], row["card"])] = row
    return grades


def build(tracts, suffix=""):
    OUT.mkdir(parents=True, exist_ok=True)
    grades = load_grades()
    full, rows = [], []
    for t in tracts:
        path = RAW / f"{t['id']}.json"
        if not path.exists():
            continue
        rec = json.loads(path.read_text())
        rec["expect"] = t.get("expect")
        rec["checks_run"] = checks.run_checks(rec, t)
        full.append(rec)
        rows.extend(card_rows(rec, grades))
    (OUT / f"results{suffix}.json").write_text(
        json.dumps(full, indent=1, ensure_ascii=False))
    fields = ["tract_id", "region", "category", "lat", "lon", "county_app",
              "county_census", "card", "status", "headline", "grade",
              "reason", "grade_basis", "auto_flags", "independent_checks",
              "failed_lookups", "overall"]
    with (OUT / f"results{suffix}.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    write_counts(rows, suffix)
    print(f"{len(full)} tracts, {len(rows)} rows -> {OUT}")


def write_counts(rows, suffix=""):
    """docs/accuracy/COUNTS.md: grade counts by grade, region and card."""
    from collections import Counter, defaultdict
    grades = ["correct", "plausible-unverified", "overconfident",
              "misleading", "wrong"]
    out = ["# Grade counts (generated by run_audit.py --build)\n"]

    def table(title, key):
        by = defaultdict(Counter)
        for r in rows:
            by[r[key]][r["grade"]] += 1
        out.append(f"\n## {title}\n")
        out.append("| " + title.split(' ')[-1] + " | " + " | ".join(grades)
                   + " | total |")
        out.append("|---|" + "---|" * (len(grades) + 1))
        for k in sorted(by):
            cnt = by[k]
            out.append(f"| {k} | " + " | ".join(str(cnt[g]) for g in grades)
                       + f" | {sum(cnt.values())} |")
        tot = Counter(r["grade"] for r in rows)
        out.append("| **all** | " + " | ".join(str(tot[g]) for g in grades)
                   + f" | {len(rows)} |")
    table("By region", "region")
    table("By card", "card")
    table("By category", "category")
    (OUT / f"COUNTS{suffix}.md").write_text("\n".join(out) + "\n")


def card_rows(rec, grades):
    rows = []
    cr = rec["checks_run"]
    census = (rec.get("independent") or {}).get("census") or {}
    parcel = rec.get("parcel") or {}
    cards = list(rec.get("cards") or [])
    cards += [{"question": "VERDICT",
               "status": ((rec.get("verdict") or {}).get("rating")
                          or [None])[0],
               "headline": ((rec.get("verdict") or {}).get("rating")
                            or [None, ""])[1]},
              {"question": "COST BOX", "status": "info",
               "headline": ("NOT SHOWN: " + str(
                   (rec.get("cost") or {}).get("hidden"))[:90]
                   if (rec.get("cost") or {}).get("hidden") else
                   "typical {} (p10 {} / p90 {})".format(
                       *(round((rec.get("cost") or {}).get(k) or 0, -2)
                         for k in ("typical", "p10", "p90")))
                   if rec.get("cost") else "")},
              {"question": IDENTITY, "status": "info",
               "headline": "app county {}; parcel {} ({} ac, county {}); "
                           "Census county {}".format(
                               (rec.get("R") or {}).get("county"),
                               parcel.get("match") or "none",
                               parcel.get("acres"), parcel.get("county"),
                               census.get("county"))}]
    for card in cards:
        q = card["question"]
        mine = [c for c in cr if (c.get("card") == "ALL") == (q == IDENTITY)
                and (q == IDENTITY or c.get("card") == q)]
        flags = [f"{c['outcome'].upper()} {c['check']}: {c['detail']}"
                 for c in mine if c["outcome"] in ("fail", "warn")]
        indep = [f"{c['check']}={c['outcome']}" for c in mine]
        g = grades.get((rec["id"], q))
        basis = None
        if g and g.get("graded_headline") not in (None, "") \
                and g["graded_headline"] != (card.get("headline") or ""):
            # The text changed since this was graded: the old grade is
            # about different words, so it must not be reused.
            grade, reason = grading.default_grade(rec, q, card, mine)
            reason = (f"STALE hand grade '{g['grade']}' was written for "
                      f"'{g['graded_headline'][:90]}'; the card now says "
                      f"something else and needs re-grading. Rule grade: "
                      + reason)
            basis = "stale hand grade (needs re-grade)"
        elif g:
            grade, reason = g["grade"], g["reason"]
        else:
            grade, reason = grading.default_grade(rec, q, card, mine)
        rows.append({
            "tract_id": rec["id"], "region": rec["region"],
            "category": rec["category"], "lat": rec["lat"],
            "lon": rec["lon"],
            "county_app": (rec.get("R") or {}).get("county"),
            "county_census": census.get("county"),
            "card": q, "status": card.get("status"),
            "headline": card.get("headline"),
            "grade": grade, "reason": reason,
            "grade_basis": basis or ("reviewed" if g else "default rule"),
            "auto_flags": " | ".join(flags),
            "independent_checks": "; ".join(indep),
            "failed_lookups": ",".join(rec.get("failed_lookups") or []),
            "overall": ((rec.get("verdict") or {}).get("rating")
                        or [None])[0],
        })
    return rows


if __name__ == "__main__":
    main()
