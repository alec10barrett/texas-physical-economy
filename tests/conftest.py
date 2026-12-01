import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src/visualization"), str(ROOT / "src")]
# Streamlit warns about a missing script context when modules are imported
# outside `streamlit run`; that's expected in tests.
logging.getLogger("streamlit").setLevel(logging.ERROR)
