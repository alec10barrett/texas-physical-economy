"""Build groundwater-district rules coverage: which districts have verified
rules and lot-yield parameters, weighted by recent water-supply wells and
by Land check searches, with a priority list of districts to add next.

Inputs:  data/processed/water_context/boundaries/gcd.geojson (all districts)
         data/processed/gcd_rules/gcd_rules.json (verified rules)
         data/curated/gcd_feasibility_params.json (lot-yield parameters)
         data/processed/groundwater/ (driller reports; supply wells 2015+)
         data/usage/usage.sqlite (search counts by county; optional)
Output:  data/processed/gcd_rules/coverage.csv and coverage_summary.json

Run:
  python src/profiling/build_gcd_coverage.py
"""

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src/visualization"), str(ROOT / "src")]

import geo  # noqa: E402
from gcd_coverage import (coverage_rows, coverage_summary,  # noqa: E402
                          searches_by_district)

OUT = ROOT / "data/processed/gcd_rules"
SINCE_YEAR = 2015


def county_searches():
    db = ROOT / "data/usage/usage.sqlite"
    if not db.exists():
        return {}
    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "select county, count(*) from events where county is not null "
            "and event in ('site_checked', 'area_viewed') group by county"
        ).fetchall()
    return {county: n for county, n in rows}


def main():
    import groundwater_page as gw  # loads the driller-report table

    polygons = geo.load_polygons(
        ROOT / "data/processed/water_context/boundaries/gcd.geojson",
        keep_fields=["DistrictName"])
    districts = sorted({f["props"]["DistrictName"] for f in polygons})
    verified = set(json.loads((OUT / "gcd_rules.json").read_text())
                   ["districts"])
    params = set(json.loads((ROOT / "data/curated/gcd_feasibility_params"
                             ".json").read_text())["districts"])

    wells = gw.load_wells()
    wells = wells[wells["water_supply_use"] & (wells["year"] >= SINCE_YEAR)
                  & (wells["location_error"] == 0)].copy()
    wells["district"] = geo.assign(polygons, wells["longitude"].to_numpy(),
                                   wells["latitude"].to_numpy(),
                                   "DistrictName")
    in_district = wells.dropna(subset=["district"])
    well_counts = in_district["district"].value_counts().to_dict()
    split = (in_district.groupby(["county", "district"], observed=True).size()
             .unstack(fill_value=0))
    county_split = {county: row[row > 0].to_dict()
                    for county, row in split.iterrows()}
    searches = searches_by_district(county_searches(), county_split)

    rows = coverage_rows(districts, verified, params, well_counts, searches)
    summary = coverage_summary(rows)
    summary.update({"built_at_utc": datetime.now(timezone.utc).isoformat(),
                    "wells_since": SINCE_YEAR})
    OUT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(OUT / "coverage.csv", index=False)
    (OUT / "coverage_summary.json").write_text(json.dumps(summary, indent=2))
    print(f"{summary['covered']} of {summary['districts']} districts covered "
          f"({summary['district_share']:.0%}); {summary['well_share']:.0%} of "
          f"in-district water-supply wells since {SINCE_YEAR}"
          + (f"; {summary['search_share']:.0%} of searches"
             if summary["search_share"] is not None else ""))
    print("Next to add:")
    for row in [r for r in rows if not r["covered"]][:10]:
        print(f"  {row['priority']:>2}. {row['district']} "
              f"({row['recent_supply_wells']:,} wells, "
              f"{row['searches']:g} searches)")


if __name__ == "__main__":
    main()
