"""Build the local parcel-ID index from TxGIO StratMap county downloads.

TxGIO serves one zip per county (StratMap Land Parcels). The download site
blocks scripted downloads, so download the zips in a browser and put them
in data/raw/external/txgio_parcels/. To see which counties to get first
(the most searched in the usage log) and their links, run:

  python src/ingestion/build_parcel_index.py --list [--top 20]

Then build the index for every zip in that folder:

  python src/ingestion/build_parcel_index.py

Output: data/processed/parcels/parcel_index/<county>.csv.gz with only
parcel ID, GEO_ID, a point inside the parcel and acres (no owner names or
addresses).
"""

import argparse
import io
import json
import sqlite3
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

import shapefile  # noqa: E402  (pyshp)

from matching.parcel_index import (normalize_id, projection,  # noqa: E402
                                   to_lon_lat, write_index)
from matching.parcels import interior_point  # noqa: E402

RAW = ROOT / "data/raw/external/txgio_parcels"
CATALOG = ("https://api.tnris.org/api/v1/resources/?collection_id="
           "1d33dafb-6e9c-40ac-887d-f4577909ed9b&limit=300")  # 2026 release
SQM_PER_ACRE = 4046.86


def most_searched(top):
    db = ROOT / "data/usage/usage.sqlite"
    if not db.exists():
        return []
    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "select county, count(*) from events where county is not null "
            "group by county order by 2 desc limit ?", (top,)).fetchall()
    return [county for county, _ in rows]


def list_downloads(top):
    with urllib.request.urlopen(CATALOG, timeout=60) as response:
        resources = json.load(response)["results"]
    links = {r["area_type_name"]: (r["resource"], r.get("filesize"))
             for r in resources}
    counties = most_searched(top)
    print(f"Most-searched counties ({len(counties)}): download each zip in "
          f"a browser into {RAW.relative_to(ROOT)}/\n")
    for county in counties:
        url, size = links.get(county, (None, None))
        print(f"{county:14s} {(size or 0) / 1e6:7.1f} MB  {url}")


def _attr(record, *names):
    data = record.as_dict()
    upper = {k.upper(): v for k, v in data.items()}
    for name in names:
        if upper.get(name) not in (None, ""):
            return upper[name]
    return None


def rows_from_zip(path):
    """Index rows from one county zip (shapefile inside)."""
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        shp = [n for n in names if n.lower().endswith(".shp")]
        if not shp:
            raise ValueError(f"{path.name}: no shapefile inside "
                             f"(found {names[:5]})")
        base = shp[0][:-4]

        def member(ext):
            match = [n for n in names if n.lower() == (base + ext).lower()]
            return io.BytesIO(archive.read(match[0])) if match else None

        prj = member(".prj")
        kind = projection(prj.read().decode("latin-1") if prj else "")
        if kind is None:
            raise ValueError(f"{path.name}: unsupported projection; install "
                             "pyproj or send the .prj to the developer")
        reader = shapefile.Reader(shp=member(".shp"), dbf=member(".dbf"),
                                  shx=member(".shx"))
        for shape_record in reader.iterShapeRecords():
            shape, record = shape_record.shape, shape_record.record
            if not shape.points:
                continue
            parcel_id = normalize_id(_attr(record, "PROP_ID"))
            geo_id = normalize_id(_attr(record, "GEO_ID"))
            if not parcel_id and not geo_id:
                continue
            parts = list(shape.parts) + [len(shape.points)]
            rings = [[list(to_lon_lat(x, y, kind))
                      for x, y in shape.points[a:b]]
                     for a, b in zip(parts[:-1], parts[1:])]
            lat, lon = interior_point(rings)
            acres = _attr(record, "LEGAL_AREA", "GIS_AREA")
            try:
                acres = round(float(acres), 3)
            except (TypeError, ValueError):
                acres = None
            yield {"parcel_id": parcel_id, "geo_id": geo_id,
                   "lat": round(lat, 6), "lon": round(lon, 6),
                   "acres": acres}


def county_from_zip(path):
    with urllib.request.urlopen(CATALOG, timeout=60) as response:
        resources = json.load(response)["results"]
    for r in resources:
        if r["resource"].rsplit("/", 1)[-1] == path.name:
            return r["area_type_name"]
    raise ValueError(f"{path.name}: not a known TxGIO parcel download")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--top", type=int, default=20)
    args = parser.parse_args(argv)
    if args.list:
        list_downloads(args.top)
        return
    zips = sorted(RAW.glob("*.zip"))
    if not zips:
        sys.exit(f"No zips in {RAW}. Run with --list to see what to "
                 "download.")
    for path in zips:
        county = county_from_zip(path)
        rows = list(rows_from_zip(path))
        out = write_index(county, rows)
        print(f"{county}: {len(rows):,} parcels -> "
              f"{out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
