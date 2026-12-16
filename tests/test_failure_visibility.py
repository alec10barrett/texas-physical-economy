"""A failed or garbage live lookup must never read as an all-clear.

Part 1 (offline, fast): each lookup function raises (never returns "no
result") when its service times out, refuses, errors, or sends garbage; each
answer card, tile, verdict and checklist says "Couldn't check" for a failed
dependency; failures aren't cached.

Part 2 (live, TPEO_LIVE_TESTS=1): cut off ONE service at a time on the Burnet
test tract and check every surface a buyer sees (tests/failure_probe.py).
"""

import os

import pytest
import requests

import faults
import failure_probe as probe

import buyer_checks
import land_check as lc
import verdict as vd
from matching import floodplain, land_context, oilgas, parcels, soils
from matching import topography
from matching import service_guard

BROKEN = faults.BROKEN_MODES
RING = [[[-98.27, 30.76], [-98.269, 30.76], [-98.269, 30.761],
         [-98.27, 30.761], [-98.27, 30.76]]]


# ---------------------------------------------------------
# Part 1a: lookup functions raise instead of returning "nothing here"
# ---------------------------------------------------------

LOOKUPS = {
    "fema": ("hazards.fema.gov", None,
             lambda: floodplain.flood_zones(RING, timeout=5)),
    "nrcs": ("sdmdataaccess.sc.egov.usda.gov", None,
             lambda: soils.septic_suitability(RING, timeout=5)),
    "rrc_wells": ("gis.rrc.texas.gov", None,
                  lambda: oilgas.nearby(30.76, -98.27, timeout=5)),
    "rrc_pipes": ("gis.rrc.texas.gov", None,
                  lambda: oilgas.surface_constraints(RING, timeout=5)),
    "3dep": ("elevation.nationalmap.gov", None,
             lambda: topography.terrain(RING, timeout=5, retries=1)),
    "roads": ("services.arcgis.com", "/KTcxiTD9dsQw4r7Z/",
              lambda: land_context.road_access(30.76, -98.27, RING,
                                               timeout=5)),
    "cities": ("services.arcgis.com", "/KTcxiTD9dsQw4r7Z/",
               lambda: land_context.city_status(30.76, -98.27, timeout=5)),
    "habitat": ("services.arcgis.com", "/QVENGdaPbd4LUkLV/",
                lambda: land_context.critical_habitat(30.76, -98.27, RING,
                                                      timeout=5)),
    "puc": ("services6.arcgis.com", None,
            lambda: land_context.electric_provider(30.76, -98.27,
                                                   timeout=5)),
    "wildfire": ("imagery.geoplatform.gov", None,
                 lambda: land_context.wildfire_hazard(30.76, -98.27,
                                                      timeout=5)),
    "parcel": ("feature.geographic.texas.gov", None,
               lambda: parcels.identify_parcel(30.76, -98.27, timeout=5)),
    "census": ("geocoding.geo.census.gov", None,
               lambda: land_context.census_block(30.76, -98.27, timeout=5)),
    "census_geo": ("geocoding.geo.census.gov", None,
                   lambda: land_context.census_geo(30.76, -98.27, 300,
                                                   timeout=5)),
    "geocoder": ("geocoding.geo.census.gov", None,
                 lambda: __import__("groundwater_page").geocode_address(
                     "100 Congress Ave, Austin, TX")),
}


@pytest.fixture(autouse=True)
def _isolated_state(tmp_path, monkeypatch):
    """Road-layer history and the whole-layer canary cache stay in memory
    and out of the real data folder."""
    state = tmp_path / "road_layer.json"
    real = land_context.road_layer_ok
    monkeypatch.setattr(land_context, "road_layer_ok",
                        lambda count, state_path=state: real(count,
                                                             state_path))
    monkeypatch.setitem(land_context._road_layer, "count", None)
    service_guard._layer_ok.clear()
    yield
    service_guard._layer_ok.clear()


@pytest.mark.parametrize("mode", BROKEN)
@pytest.mark.parametrize("name", list(LOOKUPS))
def test_broken_service_raises_never_returns_nothing(name, mode):
    host, path, call = LOOKUPS[name]
    with faults.cut(host, mode, path):
        with pytest.raises(Exception):
            call()


def test_empty_answers_from_an_empty_layer_are_refused():
    """A valid-looking empty answer is believed only if the layer holds
    records at all (the whole-layer canary)."""
    for name in ("rrc_wells", "cities", "habitat", "parcel_unused"):
        if name not in LOOKUPS:
            continue
        host, path, call = LOOKUPS[name]
        with faults.cut(host, "empty", path):
            with pytest.raises(Exception):
                call()
    with faults.cut("services6.arcgis.com", "empty"):
        with pytest.raises(Exception):
            land_context.electric_provider(30.76, -98.27, timeout=5)


def test_fema_empty_answer_is_unmapped_not_clear():
    with faults.cut("hazards.fema.gov", "empty"):
        result = floodplain.flood_zones(RING, timeout=5)
    assert result["mapped"] is False  # reads "unmapped", not "no flood risk"


def test_partial_electric_failure_is_flagged(monkeypatch):
    real = land_context._query

    def query(url, params, timeout, retries=2):
        if url == land_context.PUC_ELECTRIC["investor-owned"]:
            raise requests.ConnectionError("down")
        if url == land_context.PUC_ELECTRIC["cooperative"]:
            return {"features": [{"attributes": {
                "COMPANY_NAME": "Test Co-op"}}]}
        return {"features": []}
    monkeypatch.setattr(land_context, "_query", query)
    providers = land_context.electric_provider(30.76, -98.27, timeout=5)
    assert providers and all(p["partial"] for p in providers)
    card = buyer_checks.utilities_answer({"electric": providers}, lc._answer)
    assert card["failed"] and card["status"] != "good"
    assert "Couldn't check" in card["details"][0]


# ---------------------------------------------------------
# Part 1b: answer cards
# ---------------------------------------------------------

def tract(**over):
    R = {"parcel": {"rings": RING, "acres": 53.0}, "flood": {
        "mapped": True, "sfha_share": 0.0, "floodway_share": 0.0},
        "constraints": {"crossing": [], "horizontal_under": 0,
                        "pipeline_feet_inside": 0},
        "terrain": {"steep_share": {10: 0.0, 15: 0.0, 30: 0.0},
                    "relief_ft": 20, "median_slope_pct": 2.0},
        "soils": {"summary": {"Not limited": 0.9, "Somewhat limited": 0.1},
                  "reasons": [], "units": []},
        "soils_error": False, "terrain_error": False, "parcel_error": False,
        "septic_rules": {}, "county": "Burnet", "lots_ready": False,
        "parcel_acres": 53.0, "inputs": {"acres": 53.0}, "utility": None,
        "district_name": None, "district": None}
    R.update(over)
    return R


def said_couldnt_check(card):
    assert card["status"] == "unknown", card
    assert card["failed"] is True
    assert card["headline"].startswith("Couldn't check"), card["headline"]
    assert vd.display_status(card) == "failed"
    assert lc.STATUS["failed"][1] == "Couldn't check"


def test_flood_failure_card():
    card = lc.land_risks_answer(tract(flood={"error": True}))
    said_couldnt_check(card)
    assert "flood zones" in card["headline"]
    assert "FEMA's flood map" in card["headline"]
    assert "Try again in a minute" in card["headline"]


def test_pipeline_failure_card():
    card = lc.land_risks_answer(tract(constraints={"error": True}))
    said_couldnt_check(card)
    assert "pipelines" in card["headline"]


def test_slope_failure_card():
    card = lc.land_risks_answer(tract(terrain=None, terrain_error=True))
    said_couldnt_check(card)
    assert "slopes" in card["headline"]


def test_parcel_failure_cards():
    R = tract(parcel=None, parcel_error=True, flood=None, constraints=None,
              terrain=None, soils=None)
    said_couldnt_check(lc.land_risks_answer(R))
    said_couldnt_check(lc.septic_answer(R))
    R.update(lots_ready=False, parcel_acres=None, inputs={"acres": None})
    said_couldnt_check(lc.lots_answer(R))


def test_absent_data_stays_not_enough_data():
    """No tract outline (no parcel record) is absence of data, not a failure."""
    R = tract(parcel=None, flood=None, constraints=None, terrain=None,
              soils=None)
    card = lc.land_risks_answer(R)
    assert card["status"] == "unknown" and not card.get("failed")
    assert vd.display_status(card) == "unknown"


def test_soils_failure_card():
    said_couldnt_check(lc.septic_answer(tract(soils=None,
                                              soils_error=True)))


def test_unrated_soils_are_not_workable():
    card = lc.septic_answer(tract(soils={
        "summary": {"Not rated": 0.9, "Not limited": 0.1},
        "reasons": [], "units": []}))
    assert card["status"] == "unknown" and "no septic rating" in \
        card["headline"]


def test_finding_survives_a_partial_failure():
    """A real problem stays a problem; the missing check is said first."""
    R = tract(flood={"mapped": True, "sfha_share": 0.6, "floodway_share": 0},
              constraints={"error": True})
    card = lc.land_risks_answer(R)
    assert card["status"] == "problem" and card["failed"]
    assert card["details"][0].startswith("**Couldn't check**")


def test_minerals_failure_cards():
    R = tract()
    facts = {"oil_gas": None, "oil_gas_error": True}
    said_couldnt_check(lc.minerals_answer(facts, R))
    quiet = {"oil_gas": {"counts": {}, "miles": 3.0, "total": 0,
                         "nearest_injection_mi": None}}
    assert lc.minerals_answer(quiet, R)["status"] == "good"
    # nearby wells fine, but horizontal well paths (same RRC service) not
    R2 = tract(constraints={"error": True})
    said_couldnt_check(lc.minerals_answer(quiet, R2))


def test_buyer_check_failure_cards():
    err = {"error": "x", "failed": True, "kind": "timed out"}
    A = lc._answer
    said_couldnt_check(buyer_checks.access_answer({"road": err}, True, A))
    said_couldnt_check(buyer_checks.city_tax_answer({"city": err}, None, A))
    said_couldnt_check(buyer_checks.utilities_answer({"electric": err}, A))
    both = buyer_checks.nature_answer({"wildfire": err, "habitat": err},
                                      False, A)
    said_couldnt_check(both)
    one = buyer_checks.nature_answer(
        {"wildfire": err, "habitat": {"on_tract": [], "nearby": [],
                                      "miles": 1.0}}, False, A)
    said_couldnt_check(one)
    assert "wildfire" in one["headline"]
    # a real habitat finding stands when wildfire couldn't run
    found = buyer_checks.nature_answer(
        {"wildfire": err, "habitat": {"on_tract": ["Bird"], "nearby": [],
                                      "miles": 1.0}}, False, A)
    assert found["status"] == "problem" and found["failed"]


def test_wildfire_no_rating_is_not_an_all_clear():
    card = buyer_checks.nature_answer(
        {"wildfire": None, "habitat": {"on_tract": [], "nearby": [],
                                       "miles": 1.0}}, False, lc._answer)
    assert card["status"] == "unknown"


def test_internet_lookup_failure_is_not_reassuring(monkeypatch):
    monkeypatch.setattr(buyer_checks, "broadband_tables",
                        lambda: ({}, {}, "2025-01-01"))
    status, text = buyer_checks.internet_line({"error": "x"})
    assert status == "failed" and "Couldn't check" in text
    card = buyer_checks.utilities_answer(
        {"electric": [{"name": "Test Co-op", "type": "cooperative",
                       "source": "puc"}], "block": {"error": "x"}},
        lc._answer)
    assert card["status"] != "good" and card["failed"]


def test_missing_broadband_data_is_visible_as_uncertainty(monkeypatch):
    monkeypatch.setattr(buyer_checks, "broadband_tables", lambda: None)
    status, text = buyer_checks.internet_line(None)
    assert status == "unknown" and "isn't loaded" in text
    card = buyer_checks.utilities_answer(
        {"electric": [{"name": "Test Co-op", "type": "cooperative",
                       "source": "puc"}]},
        lc._answer)
    assert card["status"] == "unknown"
    assert any("FCC broadband data isn't loaded" in detail
               for detail in card["details"])


def test_city_card_when_only_the_parcel_failed():
    card = buyer_checks.city_tax_answer(
        {"city": {"inside_city": None, "etj_city": None}}, None, lc._answer,
        parcel_failed=True)
    said_couldnt_check(card)
    assert "property taxes" in card["headline"]


# ---------------------------------------------------------
# Part 1c: verdict, tally, tiles, key fields, checklist, cost, report
# ---------------------------------------------------------

def card(status, failed=False, q="Flood, slopes, pipelines?"):
    return {"question": q, "status": status, "headline": "h",
            "details": [], "failed": failed}


def test_verdict_is_never_good_with_a_failed_lookup():
    for failed_count in (1, 3):
        (rated, text), _ = vd.rating([card("good")], failed=failed_count)
        assert rated != "good" and "couldn't run" in text
    # the cards' own flags count even if the caller's count missed them
    (rated, text), _ = vd.rating([card("unknown", True)], failed=0)
    assert rated != "good" and "1 check couldn't run" in text


def test_failed_cards_rank_in_the_look_into_first_list():
    risks = vd.top_risks([card("good"), card("unknown", True),
                          card("check", q="Is there road access?")])
    assert [a["status"] for a in risks] == ["unknown", "check"]


def test_pill_and_tally_say_couldnt_check():
    assert "Couldn&#x27;t check" in lc.pill_html("failed")
    assert "lc-pill.failed" in lc.CARD_CSS
    assert lc.tally_text(["failed", "good"]) == \
        "1 couldn't check · 1 nothing flagged"
    html = lc.card_html({**card("unknown", True), "headline":
                         "Couldn't check x: y."})
    assert "lc-card failed" in html and "Couldn&#x27;t check</span>" in html


def test_every_live_lookup_is_in_failed_lookups():
    R = tract(parcel_error=True, soils_error=True, terrain_error=True,
              flood={"error": True}, constraints={"error": True})
    R["checks"] = {name: {"error": "x"} for name in
                   buyer_checks.LOOKUPS}
    names = lc.failed_lookups(R, {"oil_gas_error": True})
    for expected in ("parcel", "flood", "pipelines", "soils", "slopes",
                     "oil_gas", "road", "city", "electric", "habitat",
                     "wildfire", "block"):
        assert expected in names, expected
    assert set(names) <= set(lc.LOOKUP_WORDS)


def tiles_for(R, facts=None, plan="build"):
    v = {"cost": {"typical": 1, "p10": 1, "p90": 2, "confidence": "Low"},
         "plan": plan}
    out = {}
    for name in lc.TILES:
        label, value, note = lc.TILES[name](facts or {}, R, v)
        out[label] = (value, note)
    return out


def test_tiles_say_not_checked():
    err = {"error": "x", "failed": True}
    R = tract(flood={"error": True}, soils=None, soils_error=True,
              checks={"road": err}, frontage=None, parcel_error=False)
    out = tiles_for(R, {"oil_gas": None, "oil_gas_error": True})
    for label in ("Flood", "Septic", "Road access", "Lots on the road",
                  "Oil & gas"):
        assert out[label][0] == "Not checked", (label, out[label])
    R2 = tract(parcel=None, parcel_error=True, flood=None, soils=None,
               checks={}, frontage=None)
    out = tiles_for(R2)
    for label in ("Flood", "Septic", "Appraisal district value", "Homesites"):
        assert out[label][0] == "Not checked", (label, out[label])


def test_price_tiles_dont_call_unchecked_land_buildable():
    R = tract(flood={"error": True})
    assert lc._land_unchecked(R) == ["flood zones"]
    R = tract(parcel_error=True)
    assert len(lc._land_unchecked(R)) == 3


def test_failed_checklist_items_exist_for_every_lookup():
    R = tract()
    for name, build in lc.FAILED_TODOS.items():
        task, why, who = build(R)
        assert task and why and who, name
        assert name in lc.LOOKUP_WORDS


def test_pdf_has_a_couldnt_check_word_and_color():
    import pdf_report
    assert pdf_report.STATUS_WORD["failed"] == "COULDN'T CHECK"
    assert "failed" in pdf_report.STATUS_COLOR


# ---------------------------------------------------------
# Part 1d: failures are not cached, so a retry re-queries
# ---------------------------------------------------------

def test_a_failed_lookup_is_retried_not_cached(monkeypatch):
    import streamlit as st
    st.cache_data.clear()
    calls = []

    def flaky(lat, lon, timeout=0):
        calls.append(1)
        if len(calls) == 1:
            raise requests.ConnectTimeout("down")
        return {"inside_city": None, "etj_city": None}
    monkeypatch.setattr(land_context, "city_status", flaky)
    first = buyer_checks.run_all(30.1, -98.1, None)
    assert first["city"]["error"] and first["city"]["failed"]
    second = buyer_checks.run_all(30.1, -98.1, None)  # service is back
    assert "error" not in second["city"]
    assert len(calls) == 2
    third = buyer_checks.run_all(30.1, -98.1, None)  # good answer cached
    assert len(calls) == 2 and third["city"] == second["city"]
    st.cache_data.clear()


# ---------------------------------------------------------
# Part 2: live sweep, one service cut off at a time
# ---------------------------------------------------------

live = pytest.mark.skipif(
    not (os.environ.get("TPEO_LIVE_TESTS") == "1"
         or "live" in (os.environ.get("PYTEST_ADDOPTS") or "")),
    reason="live sweep; set TPEO_LIVE_TESTS=1")


@pytest.fixture(scope="module")
def wells():
    import groundwater_page as gw
    return gw.load_wells()


@pytest.fixture(scope="module")
def healthy(wells):
    """The tract with nothing cut off, to skip a case when a service that
    isn't under test is down."""
    obs = probe.probe(wells)
    if obs["error"] or obs["failed"]:
        pytest.skip(f"a live service is down right now: "
                    f"{obs.get('failed') or obs['error']}")
    return obs


@live
@pytest.mark.live
@pytest.mark.parametrize("mode", BROKEN)
@pytest.mark.parametrize("name", list(probe.SERVICES))
def test_cutting_off_one_service(name, mode, wells, healthy):
    bad = probe.run_case(wells, name, mode)
    assert not bad, f"{name} / {mode}:\n" + "\n".join(bad)


@live
@pytest.mark.live
def test_empty_answers_never_read_as_good(wells, healthy):
    """The documented limit: a valid empty reply from a service whose layer
    is otherwise intact can't be told from 'nothing here'. Where a
    whole-layer check exists it is caught; otherwise at least no card may
    show an all-clear it didn't have, and the road/electric/city/habitat/
    wells layers (which have canaries) are refused."""
    for name in ("txdot_roads", "txdot_cities", "habitat", "puc", "rrc"):
        bad = probe.run_case(wells, name, "empty")
        reassuring = [b for b in bad if b.startswith("R:")]
        assert not reassuring, f"{name} / empty:\n" + "\n".join(reassuring)


@pytest.mark.parametrize("mode", BROKEN + ("empty",))
def test_hifld_fallback_failure_is_a_failure(mode, monkeypatch):
    """HIFLD is asked only when the PUC layers have nothing here, so the
    live tract never reaches it; test it with the PUC answer stubbed."""
    monkeypatch.setattr(land_context, "_puc_electric",
                        lambda lat, lon, timeout: ([], 0))
    with faults.cut("eedgis.pnnl.gov", mode):
        with pytest.raises(Exception):
            land_context.electric_provider(30.76, -98.27, timeout=5)



def test_wildfire_timeout_fails_fast_without_per_point_fanout(monkeypatch):
    import requests
    from matching import land_context as lc
    calls = {"point": 0}

    def slow(points, timeout):
        raise requests.Timeout("slow")

    def point(*a, **k):
        calls["point"] += 1
        return 3
    monkeypatch.setattr(lc, "_wildfire_samples", slow)
    monkeypatch.setattr(lc, "_wildfire_point", point)
    monkeypatch.setattr(lc.time, "sleep", lambda s: None)
    import pytest
    with pytest.raises(requests.Timeout):
        lc.wildfire_hazard(30.0, -98.0, None)
    assert calls["point"] == 0
