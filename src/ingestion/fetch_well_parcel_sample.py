"""Look up the parcel under a random sample of recent domestic wells.

Answers "what kind of property gets a new private well?": tract size,
owner type (individual, business, trust, government), land use and value.
The TxGIO parcel service is queried one point at a time, so this uses a
random sample rather than every well, with a small thread pool.

Privacy: owner names, mailing/situs addresses and parcel IDs are never
written. See src/matching/parcels.py.

Output: data/processed/parcels/domestic_well_parcels.csv (+ cache, summary)

Run:
  python src/ingestion/fetch_well_parcel_sample.py [--n 3000]
"""

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from matching.parcels import SOURCE_PAGE, identify_parcel  # noqa: E402

LINKS = ROOT / "data/processed/map/business/report_business_links.csv"
CONTEXT = ROOT / "data/processed/water_context/well_context.csv"
OUT = ROOT / "data/processed/parcels"
CACHE = OUT / "parcel_lookup_cache.jsonl"
YEARS = (2023, 2025)
WORKERS = 3
SEED = 20261130


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=3000)
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)

    links = pd.read_csv(
        LINKS,
        usecols=["report_id", "latitude", "longitude", "county", "year",
                 "proposed_use", "location_error", "map_eligible"],
        dtype={"report_id": str},
    )
    pool = links[
        (links["proposed_use"] == "Domestic")
        & links["year"].between(*YEARS)
        & (links["location_error"] == 0)
        & (links["map_eligible"].astype(str) == "True")
    ]
    sample = pool.sample(n=min(args.n, len(pool)), random_state=SEED)
    print(f"Sampling {len(sample):,} of {len(pool):,} domestic wells "
          f"({YEARS[0]}–{YEARS[1]})")

    done = {}
    if CACHE.exists():
        for line in CACHE.read_text().splitlines():
            row = json.loads(line)
            done[row["report_id"]] = row
    todo = sample[~sample["report_id"].isin(done)]
    print(f"{len(done):,} cached, {len(todo):,} to look up")

    lock = threading.Lock()
    session = requests.Session()

    def lookup(row):
        for attempt in range(3):
            try:
                parcel = identify_parcel(row.latitude, row.longitude,
                                         session=session)
                return {"report_id": row.report_id, "found": parcel is not None,
                        **(parcel or {})}
            except requests.RequestException:
                time.sleep(2 * (attempt + 1))
        return {"report_id": row.report_id, "found": False, "error": True}

    with ThreadPoolExecutor(WORKERS) as executor, CACHE.open("a") as cache:
        futures = [executor.submit(lookup, row)
                   for row in todo.itertuples(index=False)]
        for i, future in enumerate(as_completed(futures), 1):
            result = future.result()
            with lock:
                done[result["report_id"]] = result
                cache.write(json.dumps(result) + "\n")
                if i % 250 == 0:
                    cache.flush()
                    print(f"  {i:,}/{len(todo):,}")

    results = pd.DataFrame([done[r] for r in sample["report_id"]
                            if r in done])
    out = sample[["report_id", "county", "year"]].merge(results,
                                                        on="report_id")
    if CONTEXT.exists():
        context = pd.read_csv(CONTEXT, dtype={"report_id": str},
                              usecols=["report_id", "in_water_ccn", "gcd"])
        out = out.merge(context, on="report_id", how="left")
    out.to_csv(OUT / "domestic_well_parcels.csv", index=False)

    found = out[out["found"]]
    summary = {
        "built_at": datetime.now(timezone.utc).isoformat(),
        "source": SOURCE_PAGE,
        "population": f"Domestic wells {YEARS[0]}–{YEARS[1]}, mapped, "
                      "no location-error flag",
        "population_size": len(pool),
        "sample_size": len(sample),
        "random_state": SEED,
        "parcels_found": len(found),
        "lookup_errors": int(out.get("error", pd.Series(dtype=bool))
                             .fillna(False).sum()),
    }
    (OUT / "parcel_sample_summary.json").write_text(
        json.dumps(summary, indent=2)
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
