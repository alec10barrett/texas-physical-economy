"""Download and unpack TWDB's two nightly bulk databases (public, no key):

  sdr   Submitted Driller Report tables  -> SDRDownload/
        https://www.twdb.texas.gov/groundwater/data/SDRDownload.zip
  gwdb  Groundwater Database (lab water quality, monitored levels, wells)
        -> data/raw/external/twdb_gwdb/extracted/
        https://www.twdb.texas.gov/groundwater/data/GWDBDownload.zip

  python src/ingestion/fetch_twdb_bulk.py sdr
  python src/ingestion/fetch_twdb_bulk.py gwdb [--force]

Safe to run on a schedule: it asks the server whether the file changed and
stops if it didn't; it downloads to a temporary file, checks the size and
the zip, unpacks beside the live copy, checks the key tables, and only then
swaps the new copy in (two renames), so readers never see a half-written
database. The old copy is deleted only after the swap.

The manifest (data/raw/external/<name>/manifest.json) records the server's
ETag and Last-Modified, the retrieval time, and what the tables contain.
"""

import argparse
import json
import re
import shutil
import sys
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "data/raw/external"
BASE = "https://www.twdb.texas.gov/groundwater/data"
UA = {"User-Agent": "texas-land-check-pipeline"}

# A table smaller than this means a truncated or reshaped download.
# (Sizes are about half of what the tables measured on 2026-12-01.)
DATASETS = {
    "sdr": {
        "url": f"{BASE}/SDRDownload.zip",
        "manifest": EXT / "twdb_sdr/manifest.json",
        "target": ROOT / "SDRDownload",
        "required": {"SDRDownload/WellData.txt": 150_000_000,
                     "SDRDownload/WellLithology.txt": 90_000_000,
                     "SDRDownload/PlugData.txt": 50_000_000,
                     "SDRDownload/WellLevels.txt": 6_000_000,
                     "SDRDownload/WellTest.txt": 4_000_000},
        "extras": [],
    },
    "gwdb": {
        "url": f"{BASE}/GWDBDownload.zip",
        "manifest": EXT / "twdb_gwdb/manifest.json",
        "target": EXT / "twdb_gwdb/extracted",
        "keep_zip": EXT / "twdb_gwdb/GWDBDownload.zip",
        "required": {"GWDBDownload/WellMain.txt": 30_000_000,
                     "GWDBDownload/WaterQualityMajor.txt": 500_000_000,
                     "GWDBDownload/WaterLevelsMajor.txt": 170_000_000,
                     "GWDBDownload/WaterLevelsMinor.txt": 30_000_000},
        "extras": [f"{BASE}/WellDataDownload_DataDictionary.xlsx",
                   f"{BASE}/WaterLevelsDownload_DataDictionary.xlsx"],
    },
}


def remote_state(url, timeout=60):
    response = requests.head(url, headers=UA, timeout=timeout,
                             allow_redirects=True)
    response.raise_for_status()
    h = response.headers
    return {"etag": h.get("ETag"), "last_modified": h.get("Last-Modified"),
            "length": int(h["Content-Length"]) if h.get("Content-Length")
            else None}


def local_state(manifest_path):
    try:
        return json.loads(Path(manifest_path).read_text()).get("remote")
    except (OSError, ValueError):
        return None


def download(url, dest, expect_length, attempts=3):
    """Stream url to dest; retry, and check the size against the server's."""
    last = None
    for attempt in range(1, attempts + 1):
        try:
            with requests.get(url, headers=UA, stream=True,
                              timeout=(30, 120)) as response:
                response.raise_for_status()
                with open(dest, "wb") as handle:
                    for chunk in response.iter_content(1 << 20):
                        handle.write(chunk)
            size = Path(dest).stat().st_size
            if expect_length and size != expect_length:
                raise IOError(f"got {size:,} bytes, expected "
                              f"{expect_length:,}")
            return
        except (requests.RequestException, IOError) as exc:
            last = exc
            print(f"download attempt {attempt} failed: {exc}")
            time.sleep(10 * attempt)
    raise RuntimeError(f"download failed after {attempts} attempts: {last}")


def check_zip(path, required):
    """The zip is intact and its key tables are large enough."""
    with zipfile.ZipFile(path) as archive:
        bad = archive.testzip()
        if bad:
            raise RuntimeError(f"corrupt zip entry {bad}")
        sizes = {i.filename: i.file_size for i in archive.infolist()}
        for name, minimum in required.items():
            if sizes.get(name, 0) < minimum:
                raise RuntimeError(
                    f"{name} is {sizes.get(name, 0):,} bytes in the zip "
                    f"(expected at least {minimum:,}); the download looks "
                    "truncated or reshaped")
        newest = max(i.date_time for i in archive.infolist()
                     if not i.is_dir())
    return "%04d-%02d-%02d" % newest[:3]


def swap_in(new_dir, target):
    """Replace target with new_dir using renames (the only window is the
    time between two renames), then delete the old copy."""
    target, new_dir = Path(target), Path(new_dir)
    old = target.with_name(target.name + ".old")
    if old.exists():
        shutil.rmtree(old)
    if target.exists():
        target.rename(old)
    new_dir.rename(target)
    if old.exists():
        shutil.rmtree(old)


def fetch(name, force=False):
    cfg = DATASETS[name]
    remote = remote_state(cfg["url"])
    if not force and remote == local_state(cfg["manifest"]) \
            and cfg["target"].exists():
        print(f"{name}: unchanged since the last download "
              f"({remote['last_modified']}); nothing to do.")
        return False
    print(f"{name}: downloading {remote['length'] or 0:,} bytes "
          f"(server copy {remote['last_modified']})")
    work = cfg["target"].parent / f".{cfg['target'].name}.work"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    try:
        zip_path = work / "download.zip"
        download(cfg["url"], zip_path, remote["length"])
        text_date = check_zip(zip_path, cfg["required"])
        new_dir = work / "new"
        with zipfile.ZipFile(zip_path) as archive:
            archive.extractall(new_dir)
        for rel in cfg["required"]:
            if not (new_dir / rel).exists():
                raise RuntimeError(f"{rel} missing after unpacking")
        extras = {}
        for url in cfg["extras"]:
            target = work / Path(url).name
            download(url, target, None)
            extras[Path(url).name] = target
        swap_in(new_dir, cfg["target"])
        keep = cfg.get("keep_zip")
        if keep:
            keep.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(zip_path), str(keep))
            for fname, path in extras.items():
                shutil.move(str(path), str(keep.parent / fname))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    write_manifest(name, cfg, remote, text_date)
    print(f"{name}: updated (tables dated {text_date}).")
    return True


def write_manifest(name, cfg, remote, text_date):
    """Update the manifest in place, keeping any notes already in it."""
    path = Path(cfg["manifest"])
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        manifest = json.loads(path.read_text())
    except (OSError, ValueError):
        manifest = {}
    manifest.update({
        "source_page": f"{BASE}/data-well-reports.asp",
        "download_urls": [cfg["url"], *cfg["extras"]],
        "remote": remote,
        "zip_last_modified": (f"{remote['last_modified']} (text files dated "
                              f"{text_date}; page says updated nightly)"),
        "retrieved_utc": datetime.now(timezone.utc).isoformat(),
        "downloaded_by": "src/ingestion/fetch_twdb_bulk.py",
        # table sizes from the previous hand-made profile are out of date
        "files_note": "row counts were measured on 2026-11-30; see the "
                      "tables for current counts",
    })
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(manifest, indent=2))
    tmp.replace(path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("dataset", choices=sorted(DATASETS))
    parser.add_argument("--force", action="store_true",
                        help="download even if the server copy is unchanged")
    args = parser.parse_args(argv)
    try:
        fetch(args.dataset, args.force)
    except (RuntimeError, requests.RequestException, zipfile.BadZipFile,
            OSError) as exc:
        sys.exit(f"{args.dataset}: FAILED: {exc}")


if __name__ == "__main__":
    main()
