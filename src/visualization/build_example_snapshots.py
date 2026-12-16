"""Rebuild data/curated/example_snapshots.json: run the live lookups for the
three example tracts once and save their results (see example_snapshots).

    python src/visualization/build_example_snapshots.py

Run it about monthly (snapshots expire after 45 days and the app then goes
back to live lookups). It makes ~15 requests per tract to public services,
so it takes a few minutes. A lookup that fails or can't be saved as JSON is
reported and left out; the app runs that one live.
"""

import json
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import example_snapshots as snapshots  # noqa: E402


def _run_examples():
    import land_check as lc
    import groundwater_page as gw
    wells, _ = gw.load_or_stop()
    for lat, lon, *_ in lc.EXAMPLES:
        lc.evaluate_site(wells, round(lat, 4), round(lon, 4))


def main():
    from streamlit.testing.v1 import AppTest
    snapshots.RECORDING = {}
    at = AppTest.from_function(_run_examples, default_timeout=600)
    at.run()
    if at.exception:
        print("Run failed:", at.exception[0].value)
        return 1
    entries, skipped = {}, []
    for key, result in snapshots.RECORDING.items():
        try:
            entries[key] = json.loads(
                json.dumps(snapshots.prepare(result),
                           default=snapshots.encode_default))
        except (TypeError, ValueError):
            skipped.append(key)
    import land_check as lc
    body = {"built_on": date.today().isoformat(),
            "tracts": [[round(lat, 4), round(lon, 4)]
                       for lat, lon, *_ in lc.EXAMPLES],
            "entries": entries}
    snapshots.PATH.write_text(json.dumps(
        body, separators=(",", ":"), default=snapshots.encode_default))
    print(f"Saved {len(entries)} lookups for {len(body['tracts'])} tracts "
          f"to {snapshots.PATH} ({snapshots.PATH.stat().st_size // 1024} KB)")
    for key in skipped:
        print("  not saved (not JSON):", key)
    return 0


if __name__ == "__main__":
    sys.exit(main())
