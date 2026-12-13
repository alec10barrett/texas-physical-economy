import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src/visualization"), str(ROOT / "src")]
# Streamlit warns about a missing script context when modules are imported
# outside `streamlit run`; that's expected in tests.
logging.getLogger("streamlit").setLevel(logging.ERROR)


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _isolated_lookup_cache(tmp_path, monkeypatch):
    """Tests never read or write the real saved lookup answers."""
    import lookup_cache
    monkeypatch.setattr(lookup_cache, "CACHE_DIR", tmp_path / "lookup_cache")
