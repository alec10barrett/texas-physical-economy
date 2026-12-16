"""Saved results of the live lookups for the three example tracts.

The example buttons are many visitors' first click. Each one runs a dozen
live government map lookups, and when one is slow the visitor sees a
spinner. So the results of those lookups for the example tracts are kept in
data/curated/example_snapshots.json (committed) and served instantly.

Rules, so a snapshot can never pass for something it isn't:
- A snapshot is keyed by the lookup name and its exact inputs, so it is only
  ever used for the same tract.
- It expires (MAX_AGE_DAYS); an expired one is ignored and the lookup runs
  live, as for any other tract.
- The page says when it is showing a saved example and from when
  (see info()).

Refresh: python src/visualization/build_example_snapshots.py

Pure functions, no Streamlit. Results must be JSON-serializable.
"""

import hashlib
import json
from datetime import date
from pathlib import Path

PATH = (Path(__file__).resolve().parents[2]
        / "data/curated/example_snapshots.json")
MAX_AGE_DAYS = 45

# Set to a dict by the builder: lookups then run live and their results are
# collected here instead of being read from the file.
RECORDING = None

def prepare(obj):
    """Copy of obj with dicts that have non-string keys (e.g. the steep-
    slope table {30: share}) tagged so decode_hook restores the key types;
    plain JSON would turn the keys into strings."""
    if isinstance(obj, dict):
        if any(not isinstance(k, str) for k in obj):
            return {"__pairs__": [[k, prepare(v)] for k, v in obj.items()]}
        return {k: prepare(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [prepare(v) for v in obj]
    return obj


def encode_default(value):
    """json.dumps(default=): numpy arrays and scalars, tagged so decode()
    can restore arrays exactly."""
    import numpy as np
    if isinstance(value, np.ndarray):
        data = value.round(2) if value.dtype.kind == "f" else value
        return {"__ndarray__": data.tolist(), "dtype": str(value.dtype)}
    if isinstance(value, np.generic):
        return value.item()
    raise TypeError(f"not JSON-serializable: {type(value).__name__}")


def decode_hook(obj):
    if "__pairs__" in obj:
        return {tuple(k) if isinstance(k, list) else k: v
                for k, v in obj["__pairs__"]}
    if "__ndarray__" in obj:
        import numpy as np
        return np.array(obj["__ndarray__"], dtype=obj["dtype"])
    return obj


_loaded = {"path": None, "mtime": None, "data": {}}


def _key(name, key):
    digest = hashlib.sha256(repr(key).encode()).hexdigest()[:24]
    return f"{name}|{digest}"


def _data():
    try:
        mtime = PATH.stat().st_mtime
    except OSError:
        return {}
    if _loaded["path"] != PATH or _loaded["mtime"] != mtime:
        try:
            _loaded["data"] = json.loads(PATH.read_text(),
                                         object_hook=decode_hook)
        except (OSError, ValueError):
            _loaded["data"] = {}
        _loaded["path"], _loaded["mtime"] = PATH, mtime
    return _loaded["data"]


def fresh(today=None):
    """The snapshot file's build date if it is still within MAX_AGE_DAYS."""
    try:
        built = date.fromisoformat(_data()["built_on"])
    except (KeyError, ValueError):
        return None
    if ((today or date.today()) - built).days > MAX_AGE_DAYS:
        return None
    return built.isoformat()


def lookup(name, key):
    """The saved result of lookup `name` for exactly `key`, or None (not
    saved, expired, or the builder is recording)."""
    if RECORDING is not None or not fresh():
        return None
    return (_data().get("entries") or {}).get(_key(name, key))


def record(name, key, result):
    """Called by the builder's run: keep a live result for the file."""
    if RECORDING is not None:
        RECORDING[_key(name, key)] = result


def info(tract_key):
    """Build date (ISO) when this example tract's results are saved and
    fresh, else None. tract_key is the (lat, lon) the examples use."""
    built = fresh()
    saved = [tuple(t) for t in (_data().get("tracts") or [])]
    return built if built and tuple(tract_key) in saved else None


def cached(name, key, live):
    """Saved result if there is one, else live() (recorded when the builder
    is running)."""
    saved = lookup(name, key)
    if saved is not None:
        return saved
    result = live()
    record(name, key, result)
    return result
