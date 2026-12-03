"""Fixed Texas sites for the Land check regression snapshots.

Run `python tests/regression_sites.py --update` to (re)write the snapshot
after a deliberate change; `pytest -m live` compares against it.
"""

import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src/visualization"), str(ROOT / "src")]
logging.getLogger("streamlit").setLevel(logging.ERROR)

SNAPSHOT = ROOT / "tests/snapshots/land_check.json"

# name -> (search text, what the case covers)
# The three review fixtures (docs/ARCHITECTURE.md build plan):
#   anderson_review (a), burnet_rural (b), midland_permian (c: West Texas,
#   no utility water service).
FIXTURES = ("anderson_review", "burnet_rural", "midland_permian")

SITES = {
    "anderson_review": ("31.8210, -95.6600",
                        "Anderson Co. parcel 849736.000, 117 acres"),
    "austin_city_hall": ("301 W 2nd St, Austin, TX", "in-city, address"),
    "burnet_rural": ("1200 CO RD 140, Burnet, TX",
                     "rural, district lot minimum, mixed water trend"),
    "georgetown_edwards": ("108 Jim Bowie Dr, Georgetown, TX",
                           "Edwards recharge, no GCD, ETJ, address->parcel"),
    "seguin_floodplain": ("29.556, -97.972", "mostly floodplain"),
    "lake_buchanan_no_parcel": ("30.80, -98.42", "no parcel"),
    "midland_permian": ("31.95, -102.05", "oil and gas active, pipelines"),
    "galveston_gulf": ("29.27, -94.83", "Gulf Coast island, floodplain"),
    "brazoria_gulf_rural": ("29.10, -95.45", "Gulf Coast rural"),
    "comal_small_lot": ("29.95, -98.33", "small Hill Country lot"),
    "lamesa_high_plains": ("32.7, -101.95", "High Plains, arsenic"),
    "kerrville_city": ("30.05, -99.14", "inside city limits"),
}


def run_site(query, wells):
    import batch_page
    import land_check
    import pandas as pd

    if "," in query and query.replace(",", "").replace(".", "").replace(
            "-", "").replace(" ", "").isdigit():
        lat, lon = (float(x) for x in query.split(","))
        row = pd.Series({"lat": lat, "lon": lon})
        cols = {"lat": "lat", "lon": "lon", "address": None}
    else:
        row = pd.Series({"address": query})
        cols = {"lat": None, "lon": None, "address": "address"}
    lat, lon, _ = batch_page.locate(row, cols)
    lat, lon = round(lat, 4), round(lon, 4)
    # Retry when a public service failed, so a transient outage isn't
    # recorded as the site's answer.
    for attempt in range(3):
        facts, R, N, answers, items = land_check.evaluate_site(wells, lat,
                                                               lon)
        failed = land_check.failed_lookups(R, facts)
        if not failed:
            break
        land_check.fzp.flood_for.clear()
        land_check.fzp.constraints_for.clear()
        land_check.fzp.soils_for.clear()
    v = land_check.verdict(answers, facts, R, R.get("checks") or {})
    cost = v["cost"]

    def money(x):
        return int(round(x, -2))
    return {
        "point": [lat, lon],
        "parcel_match": (R["parcel"] or {}).get("match"),
        "parcel_id": (R["parcel"] or {}).get("parcel_id"),
        "failed_lookups": failed,
        "cards": {a["question"]: {"status": a["status"],
                                  "headline": a["headline"]}
                  for a in answers},
        "verdict": {key: value for key, value in v.items()
                    if key in ("rating",)} | {
            "risks": [land_check.risk_text(a) for a in v["risks"]],
            "opportunities": list(v.get("opportunities") or [])},
        "cost": {
            "headline": [money(cost["p10"]), money(cost["typical"]),
                         money(cost["p90"])],
            "confidence": cost["confidence"],
            "items": {i.key: [money(i.low), money(i.high), i.confidence]
                      for i in cost["items"]},
            "annual": {i.key: [money(i.low), money(i.high), i.confidence]
                       for i in cost["annual"]},
        },
        "checklist": [task for task, _, _ in items],
    }


def snapshot_all():
    import groundwater_page as gw
    wells = gw.load_wells()
    return {name: run_site(query, wells)
            for name, (query, _) in SITES.items()}


if __name__ == "__main__":
    if "--update" not in sys.argv:
        sys.exit("Use --update to rewrite the snapshot.")
    data = snapshot_all()
    SNAPSHOT.write_text(json.dumps(data, indent=2, ensure_ascii=False)
                        + "\n")
    print(f"Wrote {len(data)} sites to {SNAPSHOT}")
