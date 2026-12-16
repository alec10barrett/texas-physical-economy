import json
from datetime import date, timedelta

import numpy as np

import example_snapshots as es


def _use(tmp_path, monkeypatch, body):
    path = tmp_path / "snap.json"
    path.write_text(json.dumps(es.prepare(body), default=es.encode_default))
    monkeypatch.setattr(es, "PATH", path)
    monkeypatch.setattr(es, "RECORDING", None)


def _body(built, result):
    return {"built_on": built.isoformat(), "tracts": [[30.76, -98.27]],
            "entries": {es._key("flood", (1, 2)): result}}


def test_fresh_snapshot_is_served_and_only_for_the_same_inputs(
        tmp_path, monkeypatch):
    _use(tmp_path, monkeypatch, _body(date.today(), {"mapped": True}))
    assert es.lookup("flood", (1, 2)) == {"mapped": True}
    assert es.lookup("flood", (1, 3)) is None      # another tract
    assert es.lookup("soils", (1, 2)) is None      # another lookup
    assert es.info((30.76, -98.27)) == date.today().isoformat()
    assert es.info((31.0, -98.0)) is None


def test_expired_snapshot_is_ignored(tmp_path, monkeypatch):
    old = date.today() - timedelta(days=es.MAX_AGE_DAYS + 1)
    _use(tmp_path, monkeypatch, _body(old, {"mapped": True}))
    assert es.lookup("flood", (1, 2)) is None
    assert es.info((30.76, -98.27)) is None
    called = []
    assert es.cached("flood", (1, 2), lambda: called.append(1) or "live") \
        == "live" and called


def test_arrays_and_int_keys_round_trip(tmp_path, monkeypatch):
    result = {"steep_share": {10: 0.2, 30: 0.0},
              "slope_grid": np.array([[1.0, 2.5], [np.nan, 3.0]]),
              "bbox": (1, 2, 3, 4), "n": np.int64(5)}
    _use(tmp_path, monkeypatch, _body(date.today(), result))
    got = es.lookup("flood", (1, 2))
    assert got["steep_share"] == {10: 0.2, 30: 0.0}
    assert isinstance(got["slope_grid"], np.ndarray)
    assert got["slope_grid"].shape == (2, 2) and np.isnan(got["slope_grid"][1, 0])
    assert list(got["bbox"]) == [1, 2, 3, 4] and got["n"] == 5


def test_recording_runs_live_and_collects(monkeypatch):
    monkeypatch.setattr(es, "RECORDING", {})
    assert es.cached("x", (1,), lambda: {"a": 1}) == {"a": 1}
    assert list(es.RECORDING.values()) == [{"a": 1}]


def test_committed_snapshot_covers_every_example_tract():
    import land_check
    data = json.loads(es.PATH.read_text())
    assert [tuple(t) for t in data["tracts"]] == [
        (round(lat, 4), round(lon, 4)) for lat, lon, *_ in
        land_check.EXAMPLES]
    names = {k.split("|")[0] for k in data["entries"]}
    assert {"parcel", "flood", "soils", "terrain", "constraints",
            "oil_gas", "road", "city", "electric"} <= names


def test_placeholder_zero_parcel_id_is_not_shown():
    from matching.parcels import summarize
    assert summarize({"prop_id": "0"})["parcel_id"] is None
    assert summarize({"prop_id": "51518"})["parcel_id"] == "51518"
