"""Last good answer for a live lookup, kept on disk.

A public map service that times out shouldn't leave a buyer with "couldn't
check" when we already have its answer for the same place. Every successful
lookup is saved under data/processed/lookup_cache/; when a later call for the
same place fails, run_all (buyer_checks) falls back to the saved answer and
the card says it is a saved result and from when. A lookup with no saved
answer for that exact place still fails and says so: nothing is guessed.

Pure functions, no Streamlit. Values must be JSON-serializable; one that
isn't is simply not saved.
"""

import hashlib
import json
from datetime import date, datetime, timezone
from pathlib import Path

CACHE_DIR = (Path(__file__).resolve().parents[1]
             / "data/processed/lookup_cache")


def _path(name, key, cache_dir=None):
    digest = hashlib.sha256(repr(key).encode()).hexdigest()[:24]
    return Path(cache_dir or CACHE_DIR) / name / f"{digest}.json"


def save(name, key, result, cache_dir=None):
    """Save a successful result. Returns True if it was saved."""
    path = _path(name, key, cache_dir)
    try:
        if date.fromisoformat(json.loads(path.read_text())["saved_on"]) \
                == date.today():
            return True  # already saved today; skip a write per rerun
    except (OSError, ValueError, KeyError):
        pass
    try:
        body = json.dumps({"saved_on": date.today().isoformat(),
                           "saved_at": datetime.now(timezone.utc).isoformat(),
                           "result": result})
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(body)
        tmp.replace(path)
        return True
    except (TypeError, ValueError, OSError):
        return False


def load(name, key, max_age_days, cache_dir=None, today=None):
    """(result, saved_on 'YYYY-MM-DD') for a saved answer no older than
    max_age_days, else None."""
    path = _path(name, key, cache_dir)
    try:
        entry = json.loads(path.read_text())
        saved_on = date.fromisoformat(entry["saved_on"])
    except (OSError, ValueError, KeyError):
        return None
    if ((today or date.today()) - saved_on).days > max_age_days:
        return None
    return entry["result"], entry["saved_on"]
