"""Texas place names from the Census Gazetteer: incorporated cities, towns
and villages plus census-designated places (unincorporated communities
such as Driftwood or Canyon Lake). Used by site search when someone types
a town name.

Pure Python. Built by src/visualization/build_places.py into
data/processed/places/tx_places.csv.
"""

import csv
import re
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLACES_PATH = ROOT / "data/processed/places/tx_places.csv"
# Census LSAD words at the end of a place name.
KIND_WORDS = {"city": "city", "town": "town", "village": "village",
              "CDP": "community"}


def split_name(census_name):
    """'Driftwood CDP' -> ('Driftwood', 'community')."""
    for word, kind in KIND_WORDS.items():
        if census_name.endswith(" " + word):
            return census_name[: -len(word) - 1].strip(), kind
    return census_name.strip(), "place"


def _key(name):
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


@lru_cache(maxsize=2)
def load_places(path=PLACES_PATH):
    """{normalized name: [row, ...]} or {} when the file isn't built."""
    try:
        with open(path, newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
    except OSError:
        return {}
    index = {}
    for row in rows:
        index.setdefault(_key(row["name"]), []).append(row)
    return index


def find_place(name, path=PLACES_PATH):
    """{"name", "lat", "lon", "kind"} for a Texas place, or None. Where
    two places share a name, the larger by land area wins."""
    rows = load_places(path).get(_key(name or ""))
    if not rows:
        return None
    row = max(rows, key=lambda r: float(r.get("land_sq_mi") or 0))
    return {"name": row["name"], "lat": float(row["lat"]),
            "lon": float(row["lon"]), "kind": row["kind"]}
