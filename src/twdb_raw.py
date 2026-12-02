"""Find the newest complete statewide pull of TWDB driller well reports.

The ingest script (src/ingestion/ingest_twdb_wells.py) writes one
timestamped .jsonl per run plus a .manifest.json. A run limited to a sample
(--limit) is not a statewide pull, so only a manifest whose downloaded count
equals the source's total counts.
"""

import json
from pathlib import Path


def latest_complete_wells_jsonl(raw=Path("data/raw")):
    """Path of the newest complete pull. Raises FileNotFoundError when
    there is none."""
    raw = Path(raw)
    best = None
    for manifest in sorted(raw.glob("twdb_well_reports_*.manifest.json")):
        try:
            m = json.loads(manifest.read_text())
        except ValueError:
            continue
        total, got = m.get("total_source_object_ids"), m.get(
            "downloaded_records")
        path = raw / (manifest.name[:-len(".manifest.json")] + ".jsonl")
        if total and got == total and path.exists():
            best = path
    if best is None:
        raise FileNotFoundError(
            f"no complete statewide twdb_well_reports_*.jsonl in {raw}; "
            "run src/ingestion/ingest_twdb_wells.py --limit 0")
    return best
