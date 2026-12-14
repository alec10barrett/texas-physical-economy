"""Unit tests for the buyer-facing additions: verdict and costs, new
checks, permalink, usage log, feature flags, PDF build."""

import sqlite3

import pytest

import buyer_checks
import features
import land_check
import pdf_report
import usage
import verdict
from costs import SiteInputs, estimate_homesite_costs
from matching import land_context

A = land_check._answer


def test_top_risks_puts_problems_first_and_orders_by_importance():
    answers = [A("Power and internet?", "check", "p"),
               A("Will it take a septic system?", "check", "s"),
               A("Is there road access?", "problem", "r"),
               A("Can I get water?", "check", "w")]
    risks = verdict.top_risks(answers)
    assert [a["headline"] for a in risks] == ["r", "w", "s"]
    assert verdict.risk_text(risks[0]).startswith("Access: ")


def test_access_card_states():
    ok = buyer_checks.access_answer(
        {"road": {"fronts_road": True, "roads": ["County Road 140"],
                  "nearest_m": 0}}, True, A)
    assert ok["status"] == "good" and "County Road 140" in ok["headline"]
    far = buyer_checks.access_answer(
        {"road": {"fronts_road": False, "roads": ["Fm 1431"],
                  "nearest_m": 400}}, True, A)
    # A road missing from TxDOT's map is a reason to check, never a
    # "problem" on that evidence alone.
    assert far["status"] == "check"
    assert "confirm legal access" in far["headline"]
    none = buyer_checks.access_answer(
        {"road": {"fronts_road": False, "roads": [], "nearest_m": None}},
        True, A)
    assert none["status"] == "check"
    assert "No public road is mapped within about a mile" in \
        " ".join(none["details"])
    err = buyer_checks.access_answer({"road": {"error": "timed out"}},
                                     True, A)
    assert err["status"] == "unknown" and "timed out" in err["details"][0]


def test_ag_valuation_warns_about_rollback():
    card = buyer_checks.city_tax_answer(
        {"city": {"inside_city": None, "etj_city": None}},
        {"land_use_code": "D1", "appraisal_district": "BURNET CAD"}, A)
    assert card["status"] == "check"
    assert any("§23.55" in d for d in card["details"])
    assert "rollback" in card["risk_text"]


def test_etj_reach_by_population():
    assert land_context.etj_miles(150_000) == 5.0
    assert land_context.etj_miles(30_000) == 2.0
    assert land_context.etj_miles(800) == 0.5


def test_several_electric_providers_is_not_a_warning(monkeypatch):
    monkeypatch.setattr(buyer_checks, "broadband_tables", lambda: None)
    card = buyer_checks.utilities_answer({"electric": [
        {"name": "A COOP", "type": "COOPERATIVE", "phone": "1"},
        {"name": "B ELECTRIC", "type": "INVESTOR OWNED", "phone": "2"}]}, A)
    assert card["status"] == "unknown"  # broadband data is not loaded
    assert any("FCC broadband data isn't loaded" in d
               for d in card["details"])
    assert not card["headline"].endswith("..")
    # The pill says "not enough data": the headline says which half.
    assert card["headline"].endswith("Internet wasn't checked.")


def test_city_lots_defer_to_the_city_without_asserting_zoning():
    R = {"lots_ready": False, "parcel_acres": 0.3, "private": None,
         "public": None}
    card = land_check.lots_answer(R, {"city": {"inside_city": "Kerrville"}})
    assert card["status"] == "check"
    # Houston has no zoning: never say "set by <city>'s zoning".
    assert "zoning" not in card["headline"]
    assert "land-use and development rules" in card["headline"]


def test_wildfire_high_is_flagged():
    card = buyer_checks.nature_answer(
        {"wildfire": {"class": 5, "label": "very high"},
         "habitat": {"on_tract": [], "nearby": [], "miles": 1}}, False, A)
    assert card["status"] == "check"


def test_feature_tiers(monkeypatch):
    monkeypatch.setenv("TPEO_PAYWALL", "0")
    assert features.allowed("pdf_report")
    monkeypatch.setenv("TPEO_PAYWALL", "1")
    monkeypatch.setenv("TPEO_PAID_PREVIEW", "0")
    assert features.tier() == "free"
    assert features.allowed("summary_cards")
    assert not features.allowed("batch")


def test_usage_log_writes_no_search_text(tmp_path, monkeypatch):
    db = tmp_path / "u.sqlite"
    monkeypatch.setattr(usage, "DB_PATH", db)
    usage.log("search", county="Burnet", kind="address", ok=True)
    rows = sqlite3.connect(db).execute("select * from events").fetchall()
    assert len(rows) == 1
    assert rows[0][2] == "search" and rows[0][3] == "Burnet"
    assert "CO RD" not in (rows[0][4] or "")


def test_pdf_builds_without_network(monkeypatch):
    def offline(*args, **kwargs):
        raise pdf_report.requests.RequestException("offline")
    monkeypatch.setattr(pdf_report.requests, "get", offline)
    answer = A("Can I get water?", "good", "With a **private well**.",
               ["Water at 80 ft — §213.4 ≥ 5 acres."],
               sources=[("TWDB", "2026-11-29")])
    pdf = pdf_report.build_pdf({
        "title": "Test tract", "lat": 30.0, "lon": -98.0,
        "rings": [[[-98.001, 30.0], [-97.999, 30.0], [-97.999, 30.002],
                   [-98.001, 30.0]]],
        "summary_rows": [("County", "Burnet County")],
        "verdict": {"rating": ("good", "No red flags."), "risks": [],
                    "cost": estimate_homesite_costs(
                        SiteInputs(state_depth_range=(100.0, 500.0))),
                    "acres_known": False, "counts": {}},
        "answers": [answer], "checklist": [("Call", "why", "who")],
        "prepared_by": "Test Broker", "logo_bytes": None})
    assert pdf[:4] == b"%PDF" and len(pdf) > 5000


@pytest.mark.parametrize("value,ok", [("a@b.co", True), ("nope", False)])
def test_email_pattern(value, ok):
    import re
    assert bool(re.match(r"[^@\s]+@[^@\s]+\.[^@\s]+$", value)) is ok


def test_road_beside_lot_line_with_far_vertices_measures_close():
    # 0.001 deg (~100 m) square lot; road runs north-south 0.0001 deg
    # (~10 m) west of it, with vertices 0.01 deg (~1 km) beyond each corner
    ring = [[0.0, 0.0], [0.001, 0.0], [0.001, 0.001], [0.0, 0.001],
            [0.0, 0.0]]
    road = [[[-0.0001, -0.01], [-0.0001, 0.011]]]
    d = land_context._path_to_tract_m(road, 0.0005, 0.0005, [ring])
    assert d < 15


# --- electric providers (PUC service areas)

def _utilities(electric):
    import buyer_checks
    return buyer_checks.utilities_answer(
        {"electric": electric},
        lambda q, s, h, lines, sources=None: {"status": s, "headline": h,
                                              "lines": lines,
                                              "sources": sources})


def test_provider_name_never_doubles_the_period():
    import buyer_checks
    assert buyer_checks.provider_name("ENTERGY TEXAS INC.") == \
        "Entergy Texas Inc."
    assert buyer_checks.provider_name("NAVASOTA VALLEY ELEC COOP, INC") == \
        "Navasota Valley Electric Co-op, Inc."
    assert buyer_checks.provider_name(
        "Oncor Electric Delivery Company LLC") == \
        "Oncor Electric Delivery Company LLC"


def test_ercot_choice_note_only_for_ercot_investor_owned():
    coop = {"name": "Pedernales Electric Cooperative, Inc.",
            "type": "cooperative", "grid": "ERCOT", "source": "puc"}
    oncor = {"name": "Oncor Electric Delivery Company LLC",
             "type": "investor-owned", "grid": "ERCOT", "source": "puc"}
    entergy = {"name": "Entergy Texas, Inc.", "type": "investor-owned",
               "grid": "MISO", "source": "puc"}
    sps = {"name": "Southwestern Public Service Company",
           "type": "investor-owned", "grid": "SPP", "source": "puc"}

    def has_note(providers):
        return any("retail electric provider" in line
                   for line in _utilities(providers)["lines"])
    assert has_note([coop, oncor])
    assert not has_note([coop])
    assert not has_note([entergy])
    assert not has_note([sps])


def test_puc_card_says_maps_are_unofficial_and_hifld_fallback_is_labeled():
    puc = _utilities([{"name": "X Co-op", "type": "cooperative",
                       "grid": "ERCOT", "source": "puc"}])
    assert any("unofficial" in line for line in puc["lines"])
    hifld = _utilities([{"name": "A", "type": "cooperative", "grid": None,
                         "source": "hifld"},
                        {"name": "B", "type": "cooperative", "grid": None,
                         "source": "hifld"}])
    assert any("whole-county" in line for line in hifld["lines"])
    assert "HIFLD" in hifld["sources"][0][0]


# --- source dates: vintage vs fetch time

def test_when_text_separates_vintage_from_fetch():
    import land_check
    assert land_check.when_text("2026-11-25", "2026-11-29",
                                through_word="newest report") == \
        "newest report 2026-11-25; fetched 2026-11-29"
    assert land_check.when_text(fetched="2026-11-30") == "fetched 2026-11-30"
    assert land_check.when_text(live="2026-12-01") == \
        "checked live 2026-12-01"


def test_gwdb_publication_date_read_from_manifest(tmp_path):
    import json
    import land_check
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"zip_last_modified": (
        "Sat, 28 Nov 2026 03:02:48 GMT (text files dated 2026-11-27 21:00; "
        "page says updated nightly)")}))
    assert land_check._gwdb_published(path) == "2026-11-27"


def test_road_layer_mid_reload_is_not_trusted(tmp_path):
    """A half-loaded TxDOT road layer must not read as 'landlocked'."""
    from matching import land_context as lc
    state = tmp_path / "road_layer.json"
    assert lc.road_layer_ok(300_000, state)          # no history: trust
    assert lc.road_layer_ok(300_500, state)          # stable
    assert not lc.road_layer_ok(57_000, state)       # dropped: reloading
    assert not lc.road_layer_ok(74_603, state)       # still growing
    assert not lc.road_layer_ok(200_000, state)      # growing, below 80%
    assert not lc.road_layer_ok(300_000, state)      # last jump
    assert lc.road_layer_ok(300_000, state)          # stable again


def test_road_map_reload_says_so_on_the_card(monkeypatch):
    import buyer_checks
    from matching import land_context as lc

    def reloading(*args):
        raise lc.RoadMapIncomplete("TxDOT's road map is being updated and "
                                   "looks incomplete, so road access wasn't "
                                   "checked. Try again later.")
    monkeypatch.setitem(buyer_checks.LOOKUPS, "road",
                        ("TxDOT road map", reloading, True))
    monkeypatch.setattr(buyer_checks, "broadband_tables", lambda: None)
    for name in ("city", "electric", "habitat", "wildfire"):
        monkeypatch.setitem(buyer_checks.LOOKUPS, name,
                            (name, lambda *a: {}, False))
    checks = buyer_checks.run_all(31.0, -97.0, None)
    card = buyer_checks.access_answer(
        checks, True, lambda q, status, headline, details=(), **k: {
            "status": status, "headline": headline,
            "details": [d for d in details if d]})
    assert card["status"] == "unknown" and card["failed"]
    assert "being updated" in card["headline"]
    assert "being updated" in card["details"][0]


def test_road_layer_verdict_holds_for_the_hour(tmp_path, monkeypatch):
    """Caught mid-reload once, later lookups in the same hour stay refused
    (they don't compare the stored count with itself)."""
    from matching import land_context as lc
    state = tmp_path / "road_layer.json"
    state.write_text('{"max_count": 76000, "last_count": 76000}')
    monkeypatch.setattr(lc, "ROAD_LAYER_STATE", state)
    monkeypatch.setattr(lc, "_road_layer",
                        {"checked": 0.0, "count": None, "ok": True})
    monkeypatch.setattr(lc, "road_layer_ok",
                        lambda count, path=state: count <= 76000 * 1.02)
    calls = []
    monkeypatch.setattr(lc, "_query",
                        lambda *a, **k: calls.append(1) or {"count": 344000})
    assert not lc.road_layer_trusted()
    assert not lc.road_layer_trusted()
    assert len(calls) == 1


def test_state_highway_frontage_mentions_the_driveway_permit():
    def card(roads):
        return buyer_checks.access_answer(
            {"road": {"fronts_road": True, "roads": roads,
                      "nearest_m": 0}}, True, A)
    for name in ("State Highway 29", "a mapped road (SH 29)",
                 "Farm-to-Market Road 1431", "US Highway 281"):
        assert any("TxDOT driveway permit" in d
                   for d in card([name])["details"]), name
    county = card(["County Road 100"])
    assert not any("driveway permit" in d for d in county["details"])


def test_wildfire_samples_the_whole_tract_not_one_road_cell(monkeypatch):
    # A 53-acre tract whose frontage point lands on a highway cell
    # ("non-burnable", 6) but whose woods are moderate/high.
    from matching import land_context
    pattern = [6, 3, 3, 4, 3, 3, 6, 3, 4, 3, 3, 3]
    monkeypatch.setattr(land_context, "_wildfire_samples",
                        lambda points, timeout: pattern[:len(points)])
    ring = [[-98.28, 30.75], [-98.26, 30.75], [-98.26, 30.77],
            [-98.28, 30.77], [-98.28, 30.75]]
    out = land_context.wildfire_hazard(30.76, -98.27, rings=[ring])
    assert out["samples"] > 1 and out["label"] != "non-burnable"
    assert out["class"] == 4  # high covers >= 20% of burnable samples
    assert out["shares"]["non-burnable"] < 0.5
    card = buyer_checks.nature_answer(
        {"wildfire": out, "habitat": {"on_tract": [], "nearby": [],
                                      "miles": 1}}, False, A)
    assert any("across the tract" in d for d in card["details"])


def test_one_stray_high_cell_does_not_set_the_rating(monkeypatch):
    from matching import land_context
    pattern = [3] * 11 + [4]
    monkeypatch.setattr(land_context, "_wildfire_samples",
                        lambda points, timeout: pattern[:len(points)])
    ring = [[-98.28, 30.75], [-98.26, 30.75], [-98.26, 30.77],
            [-98.28, 30.77], [-98.28, 30.75]]
    out = land_context.wildfire_hazard(30.76, -98.27, rings=[ring])
    assert out["samples"] == 12 and out["class"] == 3


NO_HABITAT = {"on_tract": [], "nearby": [], "miles": 1}
LOW_FIRE = {"class": 2, "label": "low"}


def test_warbler_county_is_flagged_even_without_critical_habitat():
    # Burnet County (FIPS 48053) is on the USFWS list.
    card = buyer_checks.nature_answer(
        {"wildfire": LOW_FIRE, "habitat": NO_HABITAT,
         "geo": {"county": "Burnet", "county_fips": "48053"}}, False, A)
    assert card["status"] == "check"
    assert any("golden-cheeked warbler" in d for d in card["details"])
    assert "No wildfire flags or designated critical habitat" not in \
        card["headline"]
    assert any("ecos.fws.gov" in name for name, _ in card["sources"])


def test_county_outside_warbler_range_is_unchanged():
    card = buyer_checks.nature_answer(
        {"wildfire": LOW_FIRE, "habitat": NO_HABITAT,
         "geo": {"county": "Lubbock", "county_fips": "48303"}}, False, A)
    assert card["status"] == "good"
    assert not any("warbler" in d for d in card["details"])


def test_warbler_county_falls_back_to_the_name_when_geo_is_missing():
    assert buyer_checks.in_warbler_range(None, "Burnet")
    assert buyer_checks.in_warbler_range({"error": "x"}, "Burnet County")
    assert not buyer_checks.in_warbler_range(None, "Lubbock")
    assert not buyer_checks.in_warbler_range(None, None)


def test_wildfire_card_explains_non_burnable_share():
    fire = {"class": 2, "label": "low", "samples": 12,
            "shares": {"low": 0.58, "non-burnable": 0.42}}
    card = buyer_checks.nature_answer(
        {"wildfire": fire, "habitat": NO_HABITAT}, False, A)
    line = next(d for d in card["details"] if d.startswith("Wildfire"))
    assert "58% low, 42% non-burnable" in line
    assert "roads, buildings" in line and line.count("(") == line.count(")")
    # No spread, no explanation to add.
    solo = buyer_checks.nature_answer(
        {"wildfire": {"class": 2, "label": "low"}, "habitat": NO_HABITAT},
        False, A)
    assert any(d == "Wildfire hazard: low." for d in solo["details"])


def test_internet_line_mentions_satellite_when_service_is_shown(monkeypatch):
    summary = {"locations": 10, "served_share": 0.9, "underserved_share": 1,
               "fiber_share": 0, "providers": 2, "provider_names": ["A"],
               "best_wired_down": 100, "best_wired_up": 20,
               "best_fw_down": 0, "best_fw_up": 0}
    monkeypatch.setattr(buyer_checks, "broadband_tables",
                        lambda: ({"480539604013002": summary}, {},
                                 "2026-06-30"))
    card = buyer_checks.utilities_answer(
        {"electric": [{"name": "A COOP", "type": "COOPERATIVE",
                       "source": "puc"}], "block": "480539604013002"}, A)
    assert any("Starlink" in d for d in card["details"])


def test_state_road_frontage_adds_a_driveway_permit_step():
    import land_check
    state = land_check.driveway_step(
        {"county": "Burnet"}, {"fronts_road": True,
                               "roads": ["State Highway 29"]})
    assert state[0] == "Ask TxDOT about a driveway permit"
    assert "Burnet County" in state[2]
    assert land_check.driveway_step(
        {"county": "Burnet"}, {"fronts_road": True,
                               "roads": ["County Road 100"]}) is None
    assert land_check.driveway_step(
        {"county": "Burnet"}, {"fronts_road": False,
                               "roads": ["State Highway 29"]}) is None
    assert land_check.driveway_step({"county": None}, None) is None


def test_wildfire_retries_once_then_falls_back_to_single_points(monkeypatch):
    from matching import land_context
    monkeypatch.setattr(land_context.time, "sleep", lambda s: None)
    calls = {"batch": 0, "single": 0}

    def batch(points, timeout):
        calls["batch"] += 1
        raise TimeoutError("slow")

    def single(lat, lon, timeout):
        calls["single"] += 1
        return 3
    monkeypatch.setattr(land_context, "_wildfire_samples", batch)
    monkeypatch.setattr(land_context, "_wildfire_point", single)
    ring = [[-98.28, 30.75], [-98.26, 30.75], [-98.26, 30.77],
            [-98.28, 30.77], [-98.28, 30.75]]
    out = land_context.wildfire_hazard(30.76, -98.27, rings=[ring])
    assert calls["batch"] == 2 and calls["single"] > 0
    assert out["class"] == 3


def test_wildfire_succeeds_when_the_second_try_answers(monkeypatch):
    from matching import land_context
    monkeypatch.setattr(land_context.time, "sleep", lambda s: None)
    tries = []

    def batch(points, timeout):
        tries.append(1)
        if len(tries) == 1:
            raise TimeoutError("slow")
        return [2] * len(points)
    monkeypatch.setattr(land_context, "_wildfire_samples", batch)
    out = land_context.wildfire_hazard(30.76, -98.27)
    assert len(tries) == 2 and out["class"] == 2


def test_wildfire_fails_only_when_every_attempt_fails(monkeypatch):
    import pytest
    from matching import land_context
    monkeypatch.setattr(land_context.time, "sleep", lambda s: None)

    def down(*a, **k):
        raise TimeoutError("down")
    monkeypatch.setattr(land_context, "_wildfire_samples", down)
    monkeypatch.setattr(land_context, "_wildfire_point", down)
    with pytest.raises(TimeoutError):
        land_context.wildfire_hazard(30.76, -98.27)


def test_confidence_note_names_what_sets_the_total_and_what_is_high():
    from costs.estimate import CostItem
    import land_check
    cost = {"confidence": "Low", "items": [
        CostItem("water", "Water: private well", 1, 2, "High", "x"),
        CostItem("septic", "Septic", 1, 2, "Medium", "x"),
        CostItem("electric", "Electric: line from the road", 1, 2, "Low",
                 "x"),
        CostItem("contingency", "Contingency", 1, 2, "Low", "x")]}
    note = land_check.confidence_note(cost)
    assert "Overall confidence is Low" in note
    assert "Electric: line from the road sets it" in note
    assert "Water: private well is High" in note
    assert "Contingency" not in note and "Septic" not in note
    assert land_check.confidence_note({"confidence": "High",
                                       "items": cost["items"]}) == ""


def test_water_paths_label_says_the_answer_on_one_line():
    from costs.estimate import CostItem
    import land_check
    well = CostItem("water", "Water: private well", 9544, 39780, "High", "x")
    none = land_check.water_paths_label(
        {"system": None, "service_area_checked": True, "well_cost": well})
    assert none == ("Water paths for one home: no public water mapped; "
                    "private well $9.5k–$40k")
    served = land_check.water_paths_label(
        {"system": "LEGGETT WSC", "service_area_checked": True,
         "well_cost": None})
    assert "public water from" in served and "private well not priced" in served
    unchecked = land_check.water_paths_label(
        {"system": None, "service_area_checked": False, "well_cost": well})
    assert "not fully checked" in unchecked
