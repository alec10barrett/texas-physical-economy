"""OpenStreetMap road fallback and USGS open-water check."""
import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from matching import land_context as lc  # noqa: E402


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload, self.status = payload, status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(str(self.status))

    def json(self):
        return self.payload


def way(name, lons_lats, **tags):
    return {"type": "way", "tags": {"highway": "track", **(
        {"name": name} if name else {}), **tags},
        "geometry": [{"lon": x, "lat": y} for x, y in lons_lats]}


BASE = {"named_paths": [("FM 1", [[[-98.0, 30.0], [-98.0, 30.01]]])],
        "search_m": 1500, "fronts_road": False, "roads": ["FM 1"],
        "nearest_m": 900.0}


def test_osm_road_at_boundary_is_recorded_not_promoted(monkeypatch):
    # A track passing 10 m from the point: recorded, but fronts_road stays False.
    track = way("Ranch Lane", [(-98.30, 29.90), (-98.30, 29.91)],
                access="private")
    monkeypatch.setattr(lc.requests, "post", lambda *a, **k: FakeResponse(
        {"elements": [track]}))
    out = lc.osm_fallback(dict(BASE), 29.905, -98.30009, None, 5)
    assert out["fronts_road"] is False
    assert out["osm_fronts"][0]["name"] == "Ranch Lane"
    assert out["osm_fronts"][0]["private"] is True
    assert out["named_paths"][-1][0] == "Ranch Lane"


def test_osm_failure_keeps_txdot_answer(monkeypatch):
    monkeypatch.setattr(lc.time, "sleep", lambda s: None)
    monkeypatch.setattr(lc.requests, "post", lambda *a, **k: FakeResponse(
        {}, status=502))
    out = lc.osm_fallback(dict(BASE), 30.0, -98.0, None, 5)
    assert "osm_error" in out and "osm_fronts" not in out
    assert out["named_paths"] == BASE["named_paths"]


def test_far_osm_road_is_not_frontage(monkeypatch):
    track = way(None, [(-98.30, 29.90), (-98.30, 29.91)])
    monkeypatch.setattr(lc.requests, "post", lambda *a, **k: FakeResponse(
        {"elements": [track]}))
    out = lc.osm_fallback(dict(BASE), 29.905, -98.29, None, 5)  # ~970 m
    assert "osm_fronts" not in out and out["osm_nearest"]["m"] > 500
    assert out["osm_nearest"]["name"] == lc.GENERIC_ROAD


@pytest.mark.parametrize("layer_hits, expected", [
    ({lc.NHD_WATERBODY: [{"FTYPE": 390, "GNIS_NAME": "Lake Livingston"}]},
     True),
    ({lc.NHD_WATERBODY: [{"FTYPE": 466, "GNIS_NAME": None}]}, False),
    ({lc.NHD_AREA: [{"FTYPE": 460, "GNIS_NAME": "Brazos River"}]}, True),
    ({}, False)])
def test_water_body(monkeypatch, layer_hits, expected):
    monkeypatch.setattr(lc, "_query", lambda url, params, t: {
        "features": [{"attributes": a} for a in layer_hits.get(url, [])]})
    assert lc.water_body(30.76, -95.10)["in_water"] is expected


def test_open_water_point_with_no_parcel_is_blocked():
    from visualization import land_check as L
    R = {"no_parcel": True, "checks": {"water": {
        "in_water": True, "kind": "lake or pond", "name": "Lake Livingston"}}}
    blocked = L.site_blocked(R)
    assert blocked["kind"] == "water" and "Lake Livingston" in blocked["text"]
    R["checks"]["water"] = {"in_water": False}
    assert L.site_blocked(R)["kind"] == "none"
