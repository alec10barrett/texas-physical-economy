"""Download the Texas Comptroller's Active Franchise Taxpayers list.

Source: https://data.texas.gov/dataset/9cir-efmm (Socrata). Business registry
records only (entity name, taxpayer number, Secretary of State file number,
city, organization type, status). Used as outside evidence for company
entity resolution: two reported name variants that map to the same taxpayer
number are the same legal entity.

Output: data/raw/external/comptroller_franchise/
          active_franchise_taxpayers.csv.gz + manifest.json

Run:
  python src/ingestion/fetch_comptroller_taxpayers.py
"""

import gzip
import io
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

DATASET_ID = "9cir-efmm"
API = f"https://data.texas.gov/resource/{DATASET_ID}.csv"
COLUMNS = [
    "taxpayer_number", "taxpayer_name", "taxpayer_city", "taxpayer_state",
    "taxpayer_zip", "taxpayer_organizational_type",
    "secretary_of_state_sos_or_coa_file_number", "sos_charter_date",
    "sos_status_code", "right_to_transact_business_code",
]
PAGE = 200_000
RETRIES = 4
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/raw/external/comptroller_franchise"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "Mozilla/5.0"
    frames, offset, urls = [], 0, []
    while True:
        params = {
            "$select": ",".join(COLUMNS),
            "$order": "taxpayer_number",
            "$limit": PAGE,
            "$offset": offset,
        }
        for attempt in range(RETRIES):
            try:
                response = session.get(API, params=params, timeout=600)
                response.raise_for_status()
                break
            except requests.RequestException as exc:
                if attempt == RETRIES - 1:
                    raise
                print(f"  retry {attempt + 1} after: {exc}")
                time.sleep(5 * (attempt + 1))
        urls.append(response.url)
        page = pd.read_csv(io.StringIO(response.text), dtype=str)
        print(f"offset {offset:,}: {len(page):,} rows")
        if page.empty:
            break
        frames.append(page)
        if len(page) < PAGE:
            break
        offset += PAGE
    data = pd.concat(frames, ignore_index=True)
    path = OUT / "active_franchise_taxpayers.csv.gz"
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        data.to_csv(handle, index=False)
    manifest = {
        "source_page": f"https://data.texas.gov/dataset/{DATASET_ID}",
        "api": API,
        "requests": urls,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "record_count": len(data),
        "fields": COLUMNS,
        "note": "Active franchise taxpayers only; inactive or dissolved "
                "entities are absent. Registration is not proof of an "
                "operating business.",
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"Saved {len(data):,} rows to {path}")


if __name__ == "__main__":
    main()
