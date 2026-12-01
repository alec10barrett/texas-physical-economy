"""Download U.S. Drought Monitor county statistics for Texas and build an
annual drought index per county.

Source: USDM Data Services (University of Nebraska-Lincoln, USDA, NOAA),
https://droughtmonitor.unl.edu/DmData/DataDownload.aspx
API: usdmdataservices.unl.edu CountyStatistics, cumulative percent area.

Outputs:
  data/raw/external/usdm/tx_county_drought_weekly.csv.gz + manifest.json
  data/processed/drought/county_year_dsci.csv

DSCI (Drought Severity and Coverage Index) = D0 + D1 + D2 + D3 + D4 using
cumulative percent area (0 = no drought, 500 = all of the county in
exceptional drought). Annual value = mean of the weekly maps.

Run:
  python src/ingestion/fetch_drought_monitor.py
"""

import io
import json
import time
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import requests

API = ("https://usdmdataservices.unl.edu/api/CountyStatistics/"
       "GetDroughtSeverityStatisticsByAreaPercent")
FIRST_YEAR = 2000
ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/external/usdm"
OUT = ROOT / "data/processed/drought"


def fetch_year(session, year):
    end = min(date(year, 12, 31), date.today())
    params = {
        "aoi": "TX",
        "startdate": f"1/1/{year}",
        "enddate": f"{end.month}/{end.day}/{end.year}",
        "statisticsType": 1,  # cumulative percent area
    }
    for attempt in range(4):
        try:
            response = session.get(API, params=params, timeout=300,
                                   headers={"Accept": "text/csv"})
            response.raise_for_status()
            return pd.read_csv(io.StringIO(response.text), dtype={"FIPS": str})
        except (requests.RequestException, pd.errors.ParserError):
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "Mozilla/5.0"
    frames = []
    for year in range(FIRST_YEAR, date.today().year + 1):
        frame = fetch_year(session, year)
        print(year, len(frame))
        frames.append(frame)
    weekly = pd.concat(frames, ignore_index=True).drop_duplicates(
        ["MapDate", "FIPS"]
    )
    weekly.to_csv(RAW / "tx_county_drought_weekly.csv.gz", index=False,
                  compression="gzip")
    (RAW / "manifest.json").write_text(json.dumps({
        "source_page": "https://droughtmonitor.unl.edu/DmData/DataDownload.aspx",
        "api": API,
        "params": "aoi=TX, statisticsType=1 (cumulative percent area), "
                  f"yearly requests {FIRST_YEAR}–{date.today().year}",
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "record_count": len(weekly),
        "fields": list(weekly.columns),
        "credit": "The U.S. Drought Monitor is jointly produced by the "
                  "National Drought Mitigation Center at the University of "
                  "Nebraska-Lincoln, the USDA, and NOAA.",
    }, indent=2))

    for col in ["D0", "D1", "D2", "D3", "D4"]:
        weekly[col] = pd.to_numeric(weekly[col], errors="coerce")
    weekly["dsci"] = weekly[["D0", "D1", "D2", "D3", "D4"]].sum(axis=1)
    weekly["year"] = weekly["MapDate"].astype(str).str[:4].astype(int)
    weekly["county"] = weekly["County"].str.replace(" County", "",
                                                    regex=False)
    annual = (
        weekly.groupby(["FIPS", "county", "year"])
        .agg(dsci=("dsci", "mean"), weeks=("dsci", "size"),
             pct_weeks_d2_plus=("D2", lambda s: (s > 0).mean()))
        .reset_index()
        .round({"dsci": 1, "pct_weeks_d2_plus": 3})
    )
    annual.to_csv(OUT / "county_year_dsci.csv", index=False)
    print(f"Saved {len(weekly):,} weekly rows; {len(annual):,} county-years")


if __name__ == "__main__":
    main()
