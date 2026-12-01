"""Local parcel-ID index: (county, parcel ID) -> a point inside the parcel.

The live StratMap parcel service can only look up a point, not an ID, so
IDs are resolved from county files built by
src/ingestion/build_parcel_index.py from TxGIO StratMap downloads.

Index rows keep only the parcel ID (PROP_ID and GEO_ID), a point inside
the parcel and its acreage: no owner names, mailing or site addresses.
"""

import csv
import gzip
import math
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INDEX_DIR = ROOT / "data/processed/parcels/parcel_index"
FIELDS = ("parcel_id", "geo_id", "lat", "lon", "acres")


def normalize_id(value):
    """'849736.000' -> '849736'; ' r531317 ' -> 'R531317'."""
    text = str(value or "").strip().upper()
    if text in ("", "NULL", "NONE", "NAN"):
        return None
    return re.sub(r"\.0+$", "", text)


def county_key(county):
    return re.sub(r"[^a-z]", "", str(county or "").lower().replace(
        " county", ""))


def index_path(county):
    return INDEX_DIR / f"{county_key(county)}.csv.gz"


def available_counties():
    return sorted(p.name[:-len(".csv.gz")] for p in
                  INDEX_DIR.glob("*.csv.gz")) if INDEX_DIR.exists() else []


def write_index(county, rows):
    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    path = index_path(county)
    with gzip.open(path, "wt", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k) for k in FIELDS})
    return path


@lru_cache(maxsize=32)
def _load(county):
    path = index_path(county)
    if not path.exists():
        return None
    table = {}
    with gzip.open(path, "rt", newline="") as handle:
        for row in csv.DictReader(handle):
            point = (float(row["lat"]), float(row["lon"]),
                     float(row["acres"]) if row["acres"] else None)
            for key in (row["parcel_id"], row["geo_id"]):
                key = normalize_id(key)
                if key:
                    table.setdefault(key, point)
    return table


def find_parcel(county, parcel_id):
    """(lat, lon, acres) of a point inside the parcel, None if the ID isn't
    in that county's index, or raises LookupError if the county has no
    index yet."""
    table = _load(county_key(county))
    if table is None:
        raise LookupError(f"No parcel-ID index for {county} County yet.")
    return table.get(normalize_id(parcel_id))


# ---------------------------------------------------------
# Coordinates from the downloaded files
# ---------------------------------------------------------

def projection(prj_text):
    """'geographic' or 'web_mercator' from a .prj file, else None."""
    text = (prj_text or "").upper()
    if "MERCATOR" in text and ("AUXILIARY" in text or "3857" in text
                               or "PSEUDO" in text):
        return "web_mercator"
    if text.startswith("GEOGCS"):
        return "geographic"
    return None


def to_lon_lat(x, y, kind):
    if kind == "geographic":
        return x, y
    if kind == "web_mercator":
        r = 6378137.0
        lon = math.degrees(x / r)
        lat = math.degrees(2 * math.atan(math.exp(y / r)) - math.pi / 2)
        return lon, lat
    raise ValueError(f"unsupported projection: {kind}")


PARCEL_QUERY = [
    # "parcel 849736.000 Anderson", "parcel R531317, Williamson County"
    re.compile(r"^\s*parcel\s*(?:id|#|no\.?)?\s*:?\s*([A-Za-z0-9.\-]+)\s*,?"
               r"\s*(?:in\s+)?([A-Za-z][A-Za-z ]*?)(?:\s+county)?\s*$", re.I),
    # "Anderson County parcel 849736.000", "Anderson parcel 849736"
    re.compile(r"^\s*([A-Za-z][A-Za-z ]*?)(?:\s+county)?\s*,?\s*parcel\s*"
               r"(?:id|#|no\.?)?\s*:?\s*([A-Za-z0-9.\-]+)\s*$", re.I),
]


def parse_parcel_query(text):
    """(county, parcel_id) from a search like 'parcel 849736 Anderson', or
    None. Requires the word 'parcel' so addresses aren't misread."""
    first = PARCEL_QUERY[0].match(text or "")
    if first:
        return first.group(2).strip().title(), first.group(1)
    second = PARCEL_QUERY[1].match(text or "")
    if second:
        return second.group(1).strip().title(), second.group(2)
    return None
