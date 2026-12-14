"""Fixes from the 50-tract accuracy audit (docs/accuracy/FIXES.md)."""

import land_check as lc
from matching.parcels import record_problem


def _problem(parcel, mapped):
    return record_problem(parcel, mapped, 3, 5, 1000)


def test_record_problem_acreage_vs_outline():
    assert _problem({"acres": 31139.0, "land_value": 23040}, 0.7)
    assert "outline" in _problem({"acres": 263.5}, 42.5)
    assert _problem({"acres": 640.0}, 673.9) is None
    assert _problem({"acres": 7777.0, "land_value": 4_666_338}, 5008.0) \
        is None


def test_record_problem_value_and_size():
    assert "land value" in _problem({"acres": 5000, "land_value": 100}, None)
    # small tracts aren't judged on value per acre
    assert _problem({"acres": 20, "land_value": 10}, 20) is None
    assert _problem({"acres": None}, 80_000)
    assert _problem(None, None) is None


def _R(**kw):
    base = {"lots_ready": False, "parcel_suspect": None, "no_parcel": False}
    base.update(kw)
    return base


def test_site_blocked_no_parcel_and_bad_record():
    none = lc.site_blocked(_R(no_parcel=True))
    assert none["kind"] == "none" and "isn't inside a parcel" in \
        none["headline"]
    rec = lc.site_blocked(_R(parcel_suspect="the record says 31,139 acres "
                                            "but its mapped outline covers "
                                            "0.7"))
    assert rec["kind"] == "record" and "looks wrong" in rec["headline"]
    # entering acreage clears it: the buyer is naming the tract
    assert lc.site_blocked(_R(no_parcel=True, lots_ready=True)) is None
    assert lc.site_blocked(_R()) is None


# ---- thresholds live in config with a source, and the doc explains them

def test_checks_config_is_valid_and_documented():
    import re
    from costs.config import (CHECKS_PATH, ROOT, checks_table, load_config,
                              public_method_text, validate)
    cfg = validate(load_config(CHECKS_PATH))
    doc = (ROOT / "docs/METHODOLOGY_CHECKS.md").read_text()
    anchors = set(re.findall(r"\{#([a-z-]+)\}", doc))
    for group in ("parcel", "flood", "septic", "county", "wells"):
        for name, entry in cfg[group].items():
            assert entry["kind"] == "method", name
            assert entry["source_url"].split("#", 1)[1] in anchors, name
    rows = checks_table()
    assert len(rows) >= 9
    for row in rows:
        assert "yaml" not in row["Source"] and "docs/" not in row["Source"]
    text = public_method_text(doc)
    for banned in ("yaml", "src/", "`", "{#"):
        assert banned not in text


def test_county_guessed_from_wells_is_labelled_and_snap_is_on_the_tract_line():
    R = {"parcel": None, "parcel_acres": None, "county": "Bell",
         "county_source": "wells", "district_name": None}
    assert "Bell County (unconfirmed: a guess from nearby wells)" in \
        lc.tract_summary(R, {})
    R["county_source"] = "census"
    assert "unconfirmed" not in lc.tract_summary(R, {})
    R = {"parcel": {"match": "nearest", "match_distance_m": 6},
         "parcel_acres": 0.2, "county": "Travis", "county_source": "parcel",
         "district_name": None}
    assert "nearest parcel, 6 m from the point" in lc.tract_summary(R, {})


# ---- smaller items: road names, dry-hole samples

def test_road_names_follow_the_map_never_guess():
    from matching.land_context import GENERIC_ROAD, road_label
    assert road_label({"MAP_LBL": "COUNTY ROAD 690",
                       "RTE_PRFX": "CR"}) == "County Road 690"
    assert road_label({"MAP_LBL": "27", "RTE_PRFX": "SH"}) == \
        "State Highway 27"
    assert road_label({"MAP_LBL": "150", "RTE_PRFX": "CS"}) == GENERIC_ROAD
    assert road_label({"MAP_LBL": "27"}) == GENERIC_ROAD
    assert road_label({"MAP_LBL": "UNKNOWN",
                       "RTE_NM": "CR02000265-KG"}) == GENERIC_ROAD
    assert road_label({"MAP_LBL": "SE 1000", "RTE_PRFX": "CR"}) == \
        "a mapped road (SE 1000)"
    assert road_label({"MAP_LBL": "SUNSET RDG"}) == "Sunset Rdg"


def test_road_card_doesnt_print_a_generic_name_as_a_road():
    import buyer_checks
    from matching.land_context import GENERIC_ROAD
    card = buyer_checks.access_answer(
        {"road": {"fronts_road": True, "roads": [GENERIC_ROAD],
                  "nearest_m": 0}}, True, lc._answer)
    assert "a mapped road" not in card["headline"]
    assert "no name" in card["headline"]
    assert lc._tile_access({}, {"checks": {"road": {
        "fronts_road": True, "roads": [GENERIC_ROAD]}}}, {})[2] == \
        "a road with no name on the map"


def test_dry_holes_flagged_only_when_the_interval_clears_the_state_rate():
    # 3% vs 2% with a modest sample: not clearly different
    assert not lc.dry_more_common(3, 100, 0.02)
    assert not lc.dry_more_common(2, 100, 0.02)
    # a rate several times the state's from a big sample is flagged
    assert lc.dry_more_common(60, 300, 0.02)
    # a high-looking rate from a tiny sample isn't
    assert not lc.dry_more_common(1, 12, 0.02)
    assert not lc.dry_more_common(0, 0, 0.02)


# ---- homesite counts carry their caveat in the headline

def test_homesite_headline_names_unconfirmed_water_and_missing_rules():
    from test_verdict import lots_R
    R = lots_R(5000)
    R["water_unknown"] = True
    card = lc.lots_answer(R)
    assert card["status"] == "check"
    assert "a ceiling" in card["headline"]
    assert "too few nearby wells" in card["headline"]
    tile = lc._tile_lots({}, R, {})
    assert "ceiling" in tile[2]
    R = lots_R(300, "Mesa UWCD", None)
    card = lc.lots_answer(R)
    assert "Mesa UWCD's well rules aren't in our data" in card["headline"]
    # nothing unconfirmed: still a neutral estimate
    assert lc.lots_answer(lots_R(300))["status"] == "info"
    assert lc.water_unknown({"regulation": {}, "reports": 3,
                             "level_ft": None}, {"utility": {}})
    assert not lc.water_unknown({"regulation": {"systems": ["X WSC"]},
                                 "reports": 3, "level_ft": None},
                                {"utility": {}})


# ---- public water: a service area isn't a connection

def test_institutional_systems_are_set_aside_conservatively():
    from utilities import split_systems
    ok, inst = split_systems(["TDCJ RAMSEY AREA", "CITY OF FORT WORTH",
                              "CAMP WOOD WSC", "LAKE JACKSON",
                              "GATESVILLE STATE SCHOOL", "LEGGETT WSC",
                              "SUNSET MOBILE HOME PARK"])
    assert inst == ["TDCJ RAMSEY AREA", "GATESVILLE STATE SCHOOL",
                    "SUNSET MOBILE HOME PARK"]
    assert "CITY OF FORT WORTH" in ok and "CAMP WOOD WSC" in ok


def _water_facts(systems=(), institutional=()):
    return {"regulation": {"systems": list(systems),
                           "institutional_systems": list(institutional)},
            "reports": 50, "level_ft": 40.0, "depth_ft": 120.0,
            "yield_gpm": 20.0, "depth_range": None, "dry_rate": None,
            "state_dry_rate": 0.02, "report_years": (2001, 2025),
            "supply_reports": 50, "dry_holes": 0}


def test_service_area_is_softened_and_checked_without_a_road():
    facts = _water_facts(["LEGGETT WSC"])
    ok = lc.water_source_answer(facts, {"utility": {}, "checks": {
        "road": {"fronts_road": True}}})
    assert "service area covers this point" in ok["headline"]
    assert "ask whether a line reaches the tract" in ok["headline"]
    assert "serves this area" not in ok["headline"]
    assert ok["status"] == "check"  # a service area isn't a connection
    no_road = lc.water_source_answer(facts, {"utility": {}, "checks": {
        "road": {"fronts_road": False}}})
    assert no_road["status"] == "check"
    assert "extended" in no_road["details"][0]


def test_a_prison_system_isnt_public_water():
    facts = _water_facts([], ["TDCJ RAMSEY AREA"])
    card = lc.water_source_answer(facts, {"utility": {}})
    assert "public water system" not in card["headline"] or "no public" in \
        card["headline"]
    assert any("institution's own system" in d for d in card["details"] if d)
    assert "opportunity" not in card


def test_private_well_results_arent_a_problem_on_public_water():
    quality = {"status": "problem", "level": "often", "todo": None,
               "headline": "Plan on treatment for dissolved solids.",
               "details": ["10 of 10 wells over the limit."]}
    import site_report
    orig = site_report.quality_finding
    site_report.quality_finding = lambda facts: quality
    try:
        on_city = lc.water_quality_answer(
            _water_facts(["CITY OF LUBBOCK"]), None)
        well = lc.water_quality_answer(_water_facts(), None)
    finally:
        site_report.quality_finding = orig
    assert on_city["status"] == "check"
    assert on_city["headline"].startswith("Nearby private wells:")
    assert "annual water quality report" in on_city["details"][0]
    assert well["status"] == "problem"


def test_water_line_extension_isnt_priced_without_a_mapped_road():
    from costs import estimate as est
    from test_costs import site
    far = est.estimate_homesite_costs(
        site(water_utility="LEGGETT WSC", fronts_road=False))
    assert any(t.startswith("Water line extension") for t in
               far["not_priced"])
    near = est.estimate_homesite_costs(site(water_utility="LEGGETT WSC"))
    assert not any(t.startswith("Water line extension") for t in
                   near["not_priced"])


# ---- county and city identity

def _city_card(city, geo, parcel=None):
    import buyer_checks
    return buyer_checks.city_tax_answer(
        {"city": city, "geo": geo}, parcel, lc._answer)


def _geo(**kw):
    base = {"county": "Coryell", "county_fips": "48099", "place": None,
            "other_county": None, "near_m": 300}
    base.update(kw)
    return base


def test_county_line_is_said_on_the_city_card():
    card = _city_card({"inside_city": None, "etj_city": None},
                      _geo(other_county="Bell"))
    text = " ".join(card["details"])
    assert card["status"] == "check"
    assert "Near the Coryell/Bell County line" in text
    assert "may continue into Bell County" in text
    assert "own appraisal district" in text


def test_census_and_txdot_city_disagreement_is_said():
    # Galveston: TxDOT's polygons lag, Census says inside the city
    card = _city_card({"inside_city": None, "etj_city": "Galveston",
                       "etj_reach_mi": 3.5, "city_distance_mi": 0.1},
                      _geo(county="Galveston", place="Galveston"))
    assert card["headline"].startswith("Sources disagree")
    assert "Census says this point is inside Galveston" in card["details"][0]
    assert not any("ETJ estimate" in d for d in card["details"][1:])
    agree = _city_card({"inside_city": "Galveston", "etj_city": None},
                       _geo(county="Galveston", place="Galveston City"))
    assert not agree["headline"].startswith("Sources disagree")


def test_nearest_parcel_snap_is_disclosed_and_county_conflict_flagged():
    parcel = {"match": "nearest", "match_distance_m": 6, "county": "Bell"}
    card = _city_card({"inside_city": None, "etj_city": None}, _geo(),
                      parcel)
    text = " ".join(card["details"])
    assert "nearest parcel, 6 m away" in text
    assert "parcel record says Bell County but the Census puts this point "\
        "in Coryell County" in text


def test_failed_census_lookup_is_never_a_quiet_pass():
    card = _city_card({"inside_city": None, "etj_city": None},
                      {"error": "timed out", "failed": True,
                       "kind": "timed out"})
    assert card["failed"] is True
    assert card["headline"].startswith("Couldn't check")


def test_acreage_origin_words():
    assert lc.acreage_origin({"parcel": {"acres": 5.0,
                                         "acres_source": "legal"}}) == \
        "appraisal roll"
    assert lc.acreage_origin({"parcel": {"acres": 5.0,
                                         "acres_source": "gis"}}) == \
        "parcel map area"
    assert lc.acreage_origin({"parcel": {"acres": None}}) == \
        "area of the mapped outline"


def test_survey_line_says_where_the_acres_came_from():
    from costs import estimate as est
    from test_costs import site
    for source, words in (("parcel", "from the appraisal roll"),
                          ("outline", "area of the mapped outline"),
                          ("map", "parcel map's own area"),
                          ("entered", "as entered")):
        item = est.survey_item(site(acres_source=source), est.load_config())
        assert words in item.based_on


# ---- septic: unrated soils are unknown, in-city lots ask about sewer

def _septic_R(summary, city=None):
    return {"soils": {"summary": summary, "reasons": []},
            "septic_rules": {"min_lot_private_well": 1.0},
            "parcel": {"rings": [1]}, "soils_error": False,
            "parcel_error": False, "county": "Galveston", "local": {},
            "checks": {"city": {"inside_city": city}}}


def test_septic_never_workable_on_unrated_soils():
    card = lc.septic_answer(_septic_R(
        {"Not limited": 0.0, "Somewhat limited": 0.0, "Very limited": 0.46,
         "Not rated": 0.54}))
    assert card["status"] == "unknown" and "workable" not in \
        card["headline"].lower()
    assert any("54% of the tract has no septic rating" in d
               for d in card["details"] if d)
    # rated, but little of it fair or good: unclear, not workable
    card = lc.septic_answer(_septic_R(
        {"Not limited": 0.0, "Somewhat limited": 0.3, "Very limited": 0.4,
         "Not rated": 0.3}))
    assert card["status"] == "check" and "unclear" in card["headline"]
    card = lc.septic_answer(_septic_R(
        {"Not limited": 0.5, "Somewhat limited": 0.4, "Very limited": 0.1,
         "Not rated": 0.0}))
    assert card["status"] == "good"


def test_in_city_lot_asks_about_sewer_and_isnt_priced_as_septic():
    from costs import estimate as est
    card = lc.septic_answer(_septic_R(
        {"Not limited": 0.0, "Somewhat limited": 0.0, "Very limited": 1.0,
         "Not rated": 0.0}, city="Austin"))
    assert "Ask the city whether sewer serves this lot" in card["headline"]
    assert "engineered septic likely" not in card["headline"].lower()
    from test_costs import site
    result = est.estimate_homesite_costs(site(inside_city="Austin"))
    assert not any(i.key == "septic" for i in result["items"])
    assert any("city sewer" in t for t in result["not_priced"])
    assert not any(i.key == "septic_maintenance"
                   for i in result["annual"])
    # outside a city nothing changes
    out = est.estimate_homesite_costs(site())
    assert any(i.key == "septic" for i in out["items"])


# ---- "too small" is three different things

def _lots_R(acres, buildable, **kw):
    R = {"inputs": {"acres": acres}, "parcel_acres": acres,
         "buildable": buildable, "parcel": {}, "sfha_used": 0.0,
         "easement_acres": 0.0, "steep_used": 0.0}
    R.update(kw)
    return R


def test_no_buildable_ground_names_the_cause():
    R = _lots_R(1872.0, 0.0, sfha_used=0.996, easement_acres=12.3)
    head, status, why = lc.no_lots_reason(R, {"lot_acres": 1.0}, False)
    assert head.startswith("No buildable ground is left")
    assert "100-year floodplain" in why and "pipeline easements" in why
    assert status == "problem"
    # public water or buildings on record: never "problem"
    assert lc.no_lots_reason(R, {"lot_acres": 1.0}, True)[1] == "check"
    R["parcel"] = {"improvement_value": 17_000_000}
    assert lc.no_lots_reason(R, {"lot_acres": 1.0}, False)[1] == "check"


def test_single_small_lot_is_factual_and_never_a_problem():
    R = _lots_R(0.26, 0.26)
    head, status, why = lc.no_lots_reason(R, {"lot_acres": 1.0}, True)
    assert status == "check" and "single lot" in head
    assert "need 1.0 acres with a well and septic" in why
    assert "matters mainly if you want to divide it" in why
    R = _lots_R(5.01, 5.01)
    head, status, _ = lc.no_lots_reason(R, {"lot_acres": 5.0}, False)
    assert status == "check" and "right at the minimum" in head


# ---- verdict: unknowns in the headline, floodplain judged by building site

def test_verdict_names_cards_with_no_data():
    import verdict
    from land_check import _answer as A
    rated, _ = verdict.rating([A("q", "good", "h"), A("w", "unknown", "x")])
    assert rated[0] == "unknown"
    assert "1 check has no data" in rated[1]
    rated, _ = verdict.rating([A("q", "check", "h")] + [
        A(f"u{i}", "unknown", "x") for i in range(3)])
    assert rated[0] == "check" and "3 checks have no data" in rated[1]
    rated, _ = verdict.rating([A("q", "problem", "h"),
                               A("u", "unknown", "x")])
    assert rated[0] == "problem" and "1 check has no data" in rated[1]
    # nothing unknown: unchanged
    assert verdict.rating([A("q", "good", "h")])[0][0] == "good"


def test_floodplain_is_a_problem_only_without_a_building_site():
    assert lc.flood_level(0.14, 0.0) == "check"          # Driftwood-like
    assert lc.flood_level(0.14, 264.0) == "check"
    assert lc.flood_level(0.9, 12.0) == "check"
    assert lc.flood_level(0.9, 0.0) == "problem"
    assert lc.flood_level(0.9, 0.0, site_known=False) == "check"
    assert lc.pct_text(0.0017) == "less than 1%"
    assert lc.pct_text(0.14) == "14%"


def test_flood_free_site_needs_house_size_area():
    R = {"homesite": {"found": True, "area_acres": 3.0},
         "parcel_acres": 80.0}
    assert lc.flood_free_site(R) == 3.0
    R["homesite"]["area_acres"] = 0.4
    assert lc.flood_free_site(R) == 0.0
    # a 0.34-acre lot only needs half its area
    R = {"homesite": {"found": True, "area_acres": 0.2},
         "parcel_acres": 0.34}
    assert lc.flood_free_site(R) == 0.2
    assert lc.flood_free_site({"homesite": None}) == 0.0


# ---- the parcel service's intermittent empty answers

def _asks(monkeypatch, answers):
    """Make parcels._ask return the given answers in order (then empty);
    the canary point uses the same queue. Returns the calls made."""
    from matching import parcels
    calls = []

    def fake(lat, lon, tol, session, timeout, geometry=True):
        calls.append((round(lat, 2), round(lon, 2)))
        return answers.pop(0) if answers else []
    monkeypatch.setattr(parcels, "_ask", fake)
    monkeypatch.setattr(parcels.time, "sleep", lambda s: None)
    monkeypatch.setitem(parcels._canary, "ok", None)
    return calls


def test_one_empty_parcel_answer_is_asked_again(monkeypatch):
    from matching import parcels
    calls = _asks(monkeypatch, [[], [{"attributes": {"x": 1}}]])
    assert parcels._identify(30.1, -98.0, 40, None, 5) == [
        {"attributes": {"x": 1}}]
    assert len(calls) == 2                      # no canary needed


def test_a_genuinely_empty_point_is_believed_when_the_canary_is_fine(
        monkeypatch):
    from matching import parcels
    # three empty answers for the lake, then the check point answers 3 times
    ok = [{"attributes": {"ok": 1}}]
    calls = _asks(monkeypatch, [[], [], [], ok, ok, ok])
    assert parcels._identify(30.5, -95.0, 40, None, 5) == []
    assert calls[-1] == parcels.CANARY_POINT and len(calls) == 6


def test_empty_everywhere_is_a_failed_service_not_no_parcel(monkeypatch):
    import pytest
    from matching import parcels
    from matching.service_guard import BadServiceReply
    _asks(monkeypatch, [])
    with pytest.raises(BadServiceReply, match="empty answers"):
        parcels._identify(30.5, -95.0, 40, None, 5)


def test_a_check_point_that_misses_once_means_the_service_is_failing(
        monkeypatch):
    """A healthy service never misses the check point; one miss in three is
    the degraded pattern, so an empty answer is not believed."""
    import pytest
    from matching import parcels
    from matching.service_guard import BadServiceReply
    ok = [{"attributes": {"ok": 1}}]
    _asks(monkeypatch, [[], [], [], ok, [], ok])
    with pytest.raises(BadServiceReply):
        parcels._identify(30.5, -95.0, 40, None, 5)
    # and the failing verdict is remembered briefly (no more asks)
    calls = _asks(monkeypatch, [])
    monkeypatch.setitem(parcels._canary, "ok", False)
    monkeypatch.setitem(parcels._canary, "checked", parcels.time.time())
    with pytest.raises(BadServiceReply):
        parcels._identify(30.5, -95.0, 40, None, 5)
    assert len(calls) == 3        # only the target's own 3 asks


def test_empty_retries_can_be_raised_for_batch_work(monkeypatch):
    """The audit raises the retry count so a flaky service can't hide a
    real parcel: 8 empty answers then a parcel is still found."""
    import importlib
    from matching import parcels
    monkeypatch.setenv("TPEO_PARCEL_EMPTY_RETRIES", "8")
    importlib.reload(parcels)
    try:
        assert parcels.EMPTY_RETRIES == 8
        ok = [{"attributes": {"x": 1}}]
        calls = []
        monkeypatch.setattr(parcels.time, "sleep", lambda s: None)
        answers = [[]] * 8 + [ok]
        monkeypatch.setattr(parcels, "_ask", lambda *a, **k: (
            calls.append(1) or (answers.pop(0) if answers else [])))
        assert parcels._identify(30.1, -98.0, 40, None, 5) == ok
        assert len(calls) == 9
    finally:
        monkeypatch.delenv("TPEO_PARCEL_EMPTY_RETRIES")
        importlib.reload(parcels)


def test_open_water_lookup_runs_only_for_a_point_with_no_outline(monkeypatch):
    """USGS's water map is slow and its failure is irrelevant for a real
    parcel, so it is only asked when there is no tract outline."""
    import buyer_checks
    asked = []

    def stub(name):
        def fn(*args):
            asked.append(name)
            return {}
        return fn
    stubs = {n: (n, stub(n), uses) for n, (_, _, uses) in
             buyer_checks.LOOKUPS.items()}
    monkeypatch.setattr(buyer_checks, "LOOKUPS", stubs)
    monkeypatch.setattr(buyer_checks, "broadband_tables", lambda: None)
    buyer_checks.run_all(30.76, -98.27, "some-rings-key")
    assert "water" not in asked and "road" in asked
    asked.clear()
    buyer_checks.run_all(30.5, -95.0, None)
    assert "water" in asked


def test_a_failed_parcel_lookup_hides_the_cost_like_a_missing_parcel():
    """With the parcel service down the tract's size and outline are
    unknown; a cost priced from a bare point would read as a tract
    estimate. Entering the acreage by hand clears it."""
    import land_check
    blocked = land_check.site_blocked({"parcel_error": True,
                                       "lots_ready": False})
    assert blocked["kind"] == "service"
    assert blocked["headline"].startswith("Couldn't check the parcel")
    assert "no cost is shown" in blocked["text"]
    assert land_check.site_blocked({"parcel_error": True,
                                    "lots_ready": True}) is None


def test_statistically_high_dry_rate_reaches_the_verdict_risk_text():
    facts = {**_water_facts(), "supply_reports": 300, "dry_holes": 60,
             "dry_rate": 0.2, "state_dry_rate": 0.02, "yield_gpm": 20.0}
    card = lc.water_source_answer(facts, {"utility": {}, "county": "X"})
    assert "Dry holes run about 20.0%" in card["risk_text"]
    assert "2.0% statewide" in card["risk_text"]
    assert "about 1 well in 5" in card["risk_text"]
    detail = " ".join(d for d in card["details"] if d)
    assert "More dry holes than usual: about 1 in 5 nearby wells" in detail
    assert "Statewide it's about 1 in 50" in detail


def test_dry_rate_that_fails_the_interval_test_is_not_a_risk():
    facts = {**_water_facts(), "supply_reports": 12, "dry_holes": 1,
             "dry_rate": 1 / 12, "state_dry_rate": 0.02}
    card = lc.water_source_answer(facts, {"utility": {}, "county": "X"})
    assert "risk_text" not in card
