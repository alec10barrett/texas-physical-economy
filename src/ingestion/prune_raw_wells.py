"""Keep the newest complete statewide TWDB driller-report pulls in
data/raw/ and delete older ones (each is about 500 MB), together with any
sample runs made with --limit.

  python src/ingestion/prune_raw_wells.py [--keep 2]
"""

import argparse
import json
from pathlib import Path


def prune(raw=Path("data/raw"), keep=2):
    raw = Path(raw)
    complete, others = [], []
    for manifest in sorted(raw.glob("twdb_well_reports_*.manifest.json")):
        stem = manifest.name[:-len(".manifest.json")]
        try:
            m = json.loads(manifest.read_text())
        except ValueError:
            m = {}
        total, got = m.get("total_source_object_ids"), m.get(
            "downloaded_records")
        (complete if total and got == total else others).append(stem)
    drop = others + complete[:-keep] if keep else others
    if not complete:           # never delete the only data there is
        return []
    for stem in drop:
        for suffix in (".jsonl", ".manifest.json", ".jsonl.partial"):
            path = raw / f"{stem}{suffix}"
            if path.exists():
                path.unlink()
    return drop


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--keep", type=int, default=2)
    removed = prune(keep=parser.parse_args().keep)
    print(f"removed {len(removed)} old pull(s): {removed}")
