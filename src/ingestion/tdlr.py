import json
import os
from datetime import datetime, timezone
from pathlib import Path

import requests

API_URL = os.getenv(
    "TDLR_API_URL",
    "https://data.texas.gov/resource/7358-krk7.json",
)
RAW_DIR = Path("data/raw")


def fetch_tdlr(limit: int = 5000, offset: int = 0) -> Path:
    if limit < 1 or limit > 100000:
        raise ValueError("limit must be between 1 and 100000 for this reconnaissance script")

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    headers = {"Accept": "application/json"}
    token = os.getenv("SOCRATA_APP_TOKEN")
    if token:
        headers["X-App-Token"] = token

    params = {
        "$limit": limit,
        "$offset": offset,
        "$order": ":id",
    }
    response = requests.get(API_URL, params=params, headers=headers, timeout=90)
    response.raise_for_status()
    records = response.json()

    retrieved_at = datetime.now(timezone.utc)
    payload = {
        "_metadata": {
            "source": "TDLR All Licenses",
            "dataset_id": "7358-krk7",
            "api_url": response.url,
            "retrieved_at_utc": retrieved_at.isoformat(),
            "limit": limit,
            "offset": offset,
            "record_count": len(records),
        },
        "records": records,
    }

    filename = f"tdlr_all_licenses_{retrieved_at.strftime('%Y%m%dT%H%M%SZ')}_offset{offset}.json"
    output = RAW_DIR / filename
    output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return output
