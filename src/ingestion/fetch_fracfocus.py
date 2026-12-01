"""Download FracFocus job-level disclosures (frac jobs and their water use).

FracFocus publishes one ~450 MB ZIP, mostly chemical-ingredient tables we
don't need. The server supports HTTP range requests, so this reads the ZIP's
directory remotely and extracts only the job-level files:
  DisclosureList_1.csv  one row per frac job: API number, location, dates,
                        TotalBaseWaterVolume (gallons)
  WaterSource_1.csv     water sources reported per job (where available)
  readme csv.txt        column definitions

Source: https://fracfocus.org/data-download (FracFocus Chemical Disclosure
Registry, Ground Water Protection Council / IOGCC).

Output: data/raw/external/fracfocus/ (+ manifest.json)
        data/processed/frac_water/texas_frac_jobs.csv

Run:
  python src/ingestion/fetch_fracfocus.py
"""

import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

URL = "https://www.fracfocusdata.org/digitaldownload/FracFocusCSV.zip"
WANTED = ["DisclosureList_1.csv", "WaterSource_1.csv", "readme csv.txt"]
ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/external/fracfocus"
OUT = ROOT / "data/processed/frac_water"


class HttpRangeFile(io.RawIOBase):
    """Read-only, seekable view of a remote file via HTTP Range requests."""

    def __init__(self, url):
        self.url, self.pos = url, 0
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "Mozilla/5.0"
        head = self.session.head(url, allow_redirects=True, timeout=60)
        head.raise_for_status()
        self.size = int(head.headers["Content-Length"])
        self.last_modified = head.headers.get("Last-Modified")

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=io.SEEK_SET):
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self.pos,
                io.SEEK_END: self.size}[whence]
        self.pos = base + offset
        return self.pos

    def readinto(self, buffer):
        n = min(len(buffer), self.size - self.pos)
        if n <= 0:
            return 0
        response = self.session.get(
            self.url, timeout=300,
            headers={"Range": f"bytes={self.pos}-{self.pos + n - 1}"},
        )
        response.raise_for_status()
        data = response.content
        buffer[:len(data)] = data
        self.pos += len(data)
        return len(data)


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    remote = HttpRangeFile(URL)
    buffered = io.BufferedReader(remote, buffer_size=8 * 1024 * 1024)
    with zipfile.ZipFile(buffered) as archive:
        for name in WANTED:
            print("Extracting:", name)
            (RAW / name).write_bytes(archive.read(name))

    jobs = pd.read_csv(RAW / "DisclosureList_1.csv", dtype=str,
                       encoding="latin-1", low_memory=False)
    (RAW / "manifest.json").write_text(json.dumps({
        "source_page": "https://fracfocus.org/data-download",
        "url": URL,
        "remote_last_modified": remote.last_modified,
        "files_extracted": WANTED,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "disclosure_rows": len(jobs),
        "disclosure_fields": list(jobs.columns),
        "note": "Only job-level files were extracted (HTTP range reads); "
                "chemical-ingredient tables were not downloaded.",
    }, indent=2))

    texas = jobs[jobs["StateName"].str.strip().str.lower() == "texas"].copy()
    texas["job_end"] = pd.to_datetime(texas["JobEndDate"], errors="coerce",
                                      format="mixed")
    texas["year"] = texas["job_end"].dt.year
    texas["water_gal"] = pd.to_numeric(texas["TotalBaseWaterVolume"],
                                       errors="coerce")
    texas["latitude"] = pd.to_numeric(texas["Latitude"], errors="coerce")
    texas["longitude"] = pd.to_numeric(texas["Longitude"], errors="coerce")
    # Implausible volumes (negative, or above 100 million gallons per job)
    # are treated as missing.
    texas.loc[~texas["water_gal"].between(0, 100_000_000), "water_gal"] = None
    keep = texas[[
        "DisclosureId", "APINumber", "CountyName", "year", "job_end",
        "water_gal", "latitude", "longitude", "OperatorName",
    ]].rename(columns={"DisclosureId": "disclosure_id",
                       "APINumber": "api_number", "CountyName": "county",
                       "OperatorName": "operator"})
    keep.to_csv(OUT / "texas_frac_jobs.csv", index=False)
    # Water source mix: each job's volume split by the reported percentages.
    sources = pd.read_csv(RAW / "WaterSource_1.csv", dtype=str,
                          encoding="latin-1")
    sources["percent"] = pd.to_numeric(sources["Percent"], errors="coerce")
    sources = sources.merge(
        keep[["disclosure_id", "year", "water_gal"]],
        left_on="DisclosureId", right_on="disclosure_id", how="inner",
    ).dropna(subset=["percent", "water_gal"])
    sources["source_gal"] = sources["water_gal"] * sources["percent"] / 100
    mix = (sources.groupby(["year", "Description"])["source_gal"].sum()
           .rename("gallons").reset_index()
           .rename(columns={"Description": "source"}))
    reported = sources.groupby("year")["disclosure_id"].nunique()
    mix["jobs_reporting_source"] = mix["year"].map(reported)
    mix.to_csv(OUT / "texas_frac_water_sources.csv", index=False)

    print(f"{len(jobs):,} disclosures; {len(keep):,} in Texas "
          f"({keep['water_gal'].notna().sum():,} with water volume)")


if __name__ == "__main__":
    main()
