"""Snapshot tests: fixed sites must keep the same card verdicts.

These call live public services (parcels, FEMA, soils, RRC, TxDOT...), so
they run only with `pytest -m live` (or TPEO_LIVE_TESTS=1). A failure means
a data refresh or code change flipped a verdict: check it, then run
`python tests/regression_sites.py --update` if the new answer is right.
"""

import json
import os

import pytest

import regression_sites as rs

live = pytest.mark.skipif(
    not (os.environ.get("TPEO_LIVE_TESTS") == "1"
         or "live" in (os.environ.get("PYTEST_ADDOPTS") or "")),
    reason="live-service snapshot tests; set TPEO_LIVE_TESTS=1")


@pytest.fixture(scope="module")
def wells():
    import groundwater_page as gw
    return gw.load_wells()


@pytest.fixture(scope="module")
def snapshot():
    return json.loads(rs.SNAPSHOT.read_text())


@live
@pytest.mark.live
@pytest.mark.parametrize("name", list(rs.SITES))
def test_site_matches_snapshot(name, wells, snapshot):
    expected = snapshot[name]
    got = rs.run_site(rs.SITES[name][0], wells)
    assert got["parcel_match"] == expected["parcel_match"]
    flips = {q: (expected["cards"].get(q, {}).get("status"), c["status"])
             for q, c in got["cards"].items()
             if expected["cards"].get(q, {}).get("status") != c["status"]}
    assert not flips, f"verdicts changed for {name}: {flips}"
    changed = {q: c["headline"] for q, c in got["cards"].items()
               if expected["cards"].get(q, {}).get("headline")
               != c["headline"]}
    assert not changed, f"headlines changed for {name}: {changed}"


def test_snapshot_covers_every_site(snapshot):
    assert set(snapshot) == set(rs.SITES)


def test_snapshot_covers_required_cases(snapshot):
    cards = {name: site["cards"] for name, site in snapshot.items()}
    assert snapshot["lake_buchanan_no_parcel"]["parcel_match"] is None
    assert "Edwards Aquifer rules?" in cards["georgetown_edwards"]
    assert any(c["status"] == "problem" for c in
               [cards["seguin_floodplain"]["Flood, slopes, pipelines?"]])
