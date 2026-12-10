"""Build the Texas fixed-broadband summary from the FCC National Broadband
Map (Broadband Data Collection) location-level availability files.

Two ways to get the data:

A. Download the files yourself (no API token needed; start here. The
   page may ask you to sign in with a free FCC account.)
   1. Open https://broadbandmap.fcc.gov/data-download, "By State" tab.
   2. Pick the latest "Availability Data As Of" date and the state Texas.
   3. Under Fixed Broadband, download each wired and fixed-wireless
      technology: Cable, Copper, Fiber to the Premises, Licensed Fixed
      Wireless, Licensed-by-Rule Fixed Wireless, Unlicensed Fixed Wireless.
      (Satellite files aren't needed; they're ignored.) Each file is named
      bdc_48_<Technology>_fixed_broadband_<as-of date>_<revision>.zip.
   4. Put the zips in data/raw/external/fcc_bdc/ and run:
        python -I src/ingestion/fetch_fcc_broadband.py \
            --from-dir data/raw/external/fcc_bdc --as-of YYYY-MM-DD
      where the date is the as-of date in the file names.

B. Let the script download them through the FCC's public data API, which
   needs a free FCC account and API token:
  1. Sign in at https://broadbandmap.fcc.gov (create an FCC user account).
  2. Account > Manage API Access > Generate token.
  3. Set FCC_USERNAME (your account email) and FCC_API_TOKEN.
  python src/ingestion/fetch_fcc_broadband.py            # download + build

File layout (checked against the FCC's "Specifications for Data Downloads
from the National Broadband Map", June 28 2024): one row per location and
provider with location_id, technology (10 copper, 40 cable, 50 fiber, 60/61
satellite, 70/71/72 fixed wireless), max_advertised_download_speed and
_upload_speed, business_residential_code (B/R/X), block_geoid (15-digit
2020 census block) and brand_name. Location coordinates are not published.

Output: data/processed/broadband/blocks.csv.gz, tracts.csv.gz,
        manifest.json (as-of date, files used)

NOTE: the file layout above is confirmed against the FCC spec. The API
calls (way B) are NOT: the FCC's API documentation couldn't be read during
development and they have never run against the live API. Prefer way A.
Memory: the summary keeps every location in memory (about 12 million for
Texas), so allow several GB; the downloaded zips are cached under
data/raw/external/fcc_bdc/ so a re-run doesn't download again.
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
                  "fiber_share", "providers", "provider_names",
                  "best_wired_down", "best_wired_up", "best_fw_down",
                  "best_fw_up"]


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
                    k: (json.dumps(v, ensure_ascii=False)
                        if k == "provider_names" else
                        round(v, 4) if isinstance(v, float) else v)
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
        # FCC-named files: only the fixed availability files (not mobile
        # coverage or summary files that may sit in the same folder).
        named = [p for p in paths if "fixed_broadband" in p.name
                 and "summary" not in p.name]
        paths = named or paths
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
