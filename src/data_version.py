"""Let a running app notice that the data pipeline published new data.

The loaders use st.cache_data / st.cache_resource, which never expire, so
without this a refresh would only show after a restart. The pipeline saves
data/pipeline/state.json after every successful build; when its modified
time changes, the next page run clears the caches (once per server
process; every session shares those caches).
"""

from pathlib import Path

MARKER = Path(__file__).resolve().parents[1] / "data/pipeline/state.json"
_seen = {"version": None}


def current(marker=MARKER):
    try:
        return marker.stat().st_mtime_ns
    except OSError:
        return 0


def clear_caches_if_changed(st, marker=MARKER):
    """True when new data was published since the last call and the caches
    were cleared. The first call only records the starting version."""
    version = current(marker)
    if _seen["version"] is None:
        _seen["version"] = version
        return False
    if version != _seen["version"]:
        _seen["version"] = version
        st.cache_data.clear()
        st.cache_resource.clear()
        return True
    return False
