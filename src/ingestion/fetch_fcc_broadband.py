"""Build the Texas fixed-broadband summary from the FCC National Broadband
Map (Broadband Data Collection) location-level availability files.

The FCC's public data API needs a free FCC account and API token:
  1. Sign in at https://broadbandmap.fcc.gov (create an FCC user account).
  2. Account > Manage API Access > Generate token.
  3. Set FCC_USERNAME (your account email) and FCC_API_TOKEN.

  python src/ingestion/fetch_fcc_broadband.py            # download + build
  python src/ingestion/fetch_fcc_broadband.py --from-dir DIR --as-of DATE
      (build from availability CSV/zip files you downloaded yourself)

Output: data/processed/broadband/blocks.csv.gz, tracts.csv.gz,
        manifest.json (as-of date, files used)

NOTE: the API calls follow the FCC Public Data API specification but have
not been run against the live API yet (no credentials during development).
"""

import argparse
import csv
import gzip
import io
import json
import os
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from broadband import summarize  # noqa: E402

API = "https://broadbandmap.fcc.gov/api/public/map"
RAW = ROOT / "data/raw/external/fcc_bdc"
OUT = ROOT / "data/processed/broadband"
TEXAS_FIPS = "48"
SUMMARY_FIELDS = ["geoid", "locations", "served_share", "underserved_share",
                  "fiber_share", "providers", "best_wired_down",
                  "best_wired_up", "best_fw_down", "best_fw_up"]


def _headers():
    user, token = os.environ.get("FCC_USERNAME"), os.environ.get(
        "FCC_API_TOKEN")
    if not user or not token:
        sys.exit("Set FCC_USERNAME and FCC_API_TOKEN (see this file's "
                 "docstring), or use --from-dir.")
    return {"username": user, "hash_value": token,
            "User-Agent": "texas-land-check"}


def latest_as_of(headers):
    data = requests.get(f"{API}/listAsOfDates", headers=headers,
                        timeout=60).json()["data"]
    dates = [d["as_of_date"][:10] for d in data
             if d.get("data_type") == "availability"]
    return max(dates)


def texas_fixed_files(as_of, headers):
    data = requests.get(f"{API}/downloads/listAvailabilityData/{as_of}",
                        params={"category": "State",
                                "subcategory": "Location Coverage"},
                        headers=headers, timeout=120).json()["data"]
    return [f for f in data
            if str(f.get("state_fips")) == TEXAS_FIPS
            and "fixed" in str(f.get("technology_type", "")).lower()]


def download(file_info, headers):
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / f"{file_info['file_name']}.zip"
    if not path.exists():
        url = f"{API}/downloads/downloadFile/availability/{file_info['file_id']}"
        with requests.get(url, headers=headers, timeout=600,
                          stream=True) as response:
            response.raise_for_status()
            with path.open("wb") as handle:
                for chunk in response.iter_content(1 << 20):
                    handle.write(chunk)
    return path


def rows_from(path):
    """Rows from a CSV, or every CSV inside a zip."""
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if name.lower().endswith(".csv"):
                    with archive.open(name) as handle:
                        yield from csv.DictReader(io.TextIOWrapper(
                            handle, encoding="utf-8"))
    else:
        with path.open(newline="", encoding="utf-8") as handle:
            yield from csv.DictReader(handle)


def write_outputs(blocks, tracts, as_of, sources):
    OUT.mkdir(parents=True, exist_ok=True)
    for name, table in (("blocks", blocks), ("tracts", tracts)):
        with gzip.open(OUT / f"{name}.csv.gz", "wt", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=SUMMARY_FIELDS)
            writer.writeheader()
            for geoid, s in table.items():
                writer.writerow({"geoid": geoid, **{
                    k: (round(v, 4) if isinstance(v, float) else v)
                    for k, v in s.items()}})
    (OUT / "manifest.json").write_text(json.dumps({
        "source": "FCC National Broadband Map, Broadband Data Collection "
                  "(fixed availability, location level)",
        "as_of_date": as_of, "files": sources,
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "blocks": len(blocks), "tracts": len(tracts)}, indent=2))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-dir")
    parser.add_argument("--as-of")
    args = parser.parse_args(argv)
    if args.from_dir:
        if not args.as_of:
            sys.exit("--from-dir needs --as-of (the FCC data date)")
        paths = sorted(Path(args.from_dir).glob("*.csv")) + sorted(
            Path(args.from_dir).glob("*.zip"))
        as_of = args.as_of
    else:
        headers = _headers()
        as_of = latest_as_of(headers)
        paths = [download(f, headers)
                 for f in texas_fixed_files(as_of, headers)]
    if not paths:
        sys.exit("No availability files found.")

    def all_rows():
        for path in paths:
            print(f"reading {path.name}")
            yield from rows_from(path)
    blocks, tracts = summarize(all_rows())
    write_outputs(blocks, tracts, as_of, [p.name for p in paths])
    print(f"{len(blocks):,} blocks, {len(tracts):,} tracts (as of {as_of})")


if __name__ == "__main__":
    main()
