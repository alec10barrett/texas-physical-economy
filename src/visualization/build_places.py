"""Build data/processed/places/tx_places.csv from the Census Gazetteer
places file: every Texas incorporated place and census-designated place,
with its internal point. Run: python -I src/visualization/build_places.py

Source: US Census Bureau, 2025 Gazetteer Files (places), public domain.
"""

import csv
import io
import json
import sys
import zipfile
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from places import split_name  # noqa: E402

VINTAGE = 2025
URL = ("https://www2.census.gov/geo/docs/maps-data/data/gazetteer/"
       f"{VINTAGE}_Gazetteer/{VINTAGE}_Gaz_place_national.zip")
OUT_DIR = ROOT / "data/processed/places"


def fetch_rows():
    response = requests.get(URL, timeout=120)
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        name = archive.namelist()[0]
        text = io.TextIOWrapper(archive.open(name), encoding="utf-8")
        first = text.readline()
        delimiter = "|" if "|" in first else "\t"
        header = [h.strip() for h in first.split(delimiter)]
        reader = csv.DictReader(text, fieldnames=header, delimiter=delimiter)
        return [{k: (v or "").strip() for k, v in row.items()}
                for row in reader]


def build():
    rows = [r for r in fetch_rows() if r["USPS"] == "TX"]
    if len(rows) < 1500:
        raise ValueError(f"Expected ~1,800 Texas places; found {len(rows)}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = []
    for r in rows:
        name, kind = split_name(r["NAME"])
        out.append({"name": name, "kind": kind, "geoid": r["GEOID"],
                    "lat": r["INTPTLAT"], "lon": r["INTPTLONG"],
                    "land_sq_mi": r["ALAND_SQMI"]})
    with open(OUT_DIR / "tx_places.csv", "w", newline="",
              encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(out[0]))
        writer.writeheader()
        writer.writerows(sorted(out, key=lambda r: r["name"]))
    (OUT_DIR / "manifest.json").write_text(json.dumps({
        "source": "US Census Bureau Gazetteer Files, places",
        "vintage": VINTAGE, "url": URL, "rows": len(out),
        "fetched": date.today().isoformat()}, indent=2))
    print(f"Wrote {len(out)} Texas places to {OUT_DIR / 'tx_places.csv'}")


if __name__ == "__main__":
    build()
