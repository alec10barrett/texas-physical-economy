"""Join the annual drought index to drilling signals, by county and year.

Inputs:
  data/processed/drought/county_year_dsci.csv  (fetch_drought_monitor.py)
  data/processed/map/business/report_business_links.csv
  data/processed/groundwater/well_subsurface.csv

Output:
  data/processed/drought/county_year_drought_drilling.csv
    county, year, dsci, new_supply_wells, domestic_wells,
    replacement_or_deepening, dry_holes

Run:
  python src/visualization/build_drought_comparison.py
"""

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DROUGHT = ROOT / "data/processed/drought/county_year_dsci.csv"
LINKS = ROOT / "data/processed/map/business/report_business_links.csv"
WELLS = ROOT / "data/processed/groundwater/well_subsurface.csv"
OUT = ROOT / "data/processed/drought/county_year_drought_drilling.csv"


def main():
    links = pd.read_csv(LINKS, usecols=["report_id", "county", "year",
                                        "well_type", "map_eligible"],
                        dtype={"report_id": str})
    links = links[links["map_eligible"].astype(str) == "True"]
    wells = pd.read_csv(WELLS, usecols=["report_id", "proposed_use",
                                        "water_supply_use",
                                        "plugged_within_48h"],
                        dtype={"report_id": str})
    data = links.merge(wells, on="report_id")
    supply = data[data["water_supply_use"].astype(str) == "True"].copy()
    supply["county_u"] = supply["county"].str.upper()
    supply["is_new"] = supply["well_type"] == "New Well"
    supply["is_repl"] = supply["well_type"].isin(["Replacement",
                                                  "Deepening"])
    supply["is_domestic"] = supply["proposed_use"] == "Domestic"
    supply["is_dry"] = supply["plugged_within_48h"].astype(str) == "True"
    drilling = (
        supply.groupby(["county_u", "year"])
        .agg(new_supply_wells=("is_new", "sum"),
             domestic_wells=("is_domestic", "sum"),
             replacement_or_deepening=("is_repl", "sum"),
             dry_holes=("is_dry", "sum"),
             supply_wells=("is_new", "size"))
        .reset_index()
    )
    drought = pd.read_csv(DROUGHT)
    drought["county_u"] = drought["county"].str.upper()
    out = drought[["county_u", "county", "year", "dsci"]].merge(
        drilling, on=["county_u", "year"], how="left"
    ).fillna({c: 0 for c in ["new_supply_wells", "domestic_wells",
                             "replacement_or_deepening", "dry_holes",
                             "supply_wells"]})
    out = out.drop(columns="county_u")
    out.to_csv(OUT, index=False)
    print(f"Saved {len(out):,} county-years to {OUT}")


if __name__ == "__main__":
    main()
