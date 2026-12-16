import csv

import county_contacts
from contacts import build_cad_contacts as build

PAGE = (
    "county directory Travis - 227 Travis County Tax Notices Translation: "
    "Appraisal District Last Updated: 08/19/2026 Chief Appraiser: A B "
    "Taxpayer Liaison: C D Phone: 512-834-9317 Toll Free: Fax: "
    "Email: info@example.org Website: www.traviscad.org Mailing Address "
    "P.O. Box 1 Austin, TX 78714 Street Address 850 E. Anderson Ln. "
    "Austin, TX 78752 Active Taxing Units 227-000-00 Travis County "
    "Tax Assessor/Collector Last Updated: 04/29/2025 Tax "
    "Assessor-Collector: E F Phone: 512-854-9473 Website: www.tax.gov "
    "Mailing Address P.O. Box 2 Street Address 2433 Ridgepoint Dr. "
    "Collecting Unit Travis County Footer text")


def test_parses_appraisal_block_and_stops_at_taxing_units():
    f = build.parse_section(PAGE, "Appraisal District")
    rec = build.record("Travis", "227", "appraisal_district", f, "u")
    assert rec["phone"] == "512-834-9317"
    assert rec["website"] == "https://www.traviscad.org"
    assert rec["street_address"] == "850 E. Anderson Ln. Austin, TX 78752"
    assert rec["last_updated"] == "08/19/2026"
    assert "Chief" not in str(rec.values())


def test_tax_office_block_stops_at_collecting_unit():
    f = build.parse_section(PAGE, "Tax Assessor/Collector")
    rec = build.record("Travis", "227", "tax_office", f, "u")
    assert rec["street_address"] == "2433 Ridgepoint Dr."
    assert rec["phone"] == "512-854-9473"


def test_untitled_first_block_is_the_appraisal_district():
    text = ("Translation: Last Updated:08/15/2023 Chief Appraiser: X "
            "Phone: 254-897-4094 Website: www.somervellcad.net Mailing "
            "Address 1 Main St. Active Taxing Units Tax Assessor/Collector "
            "Last Updated: 02/21/2025")
    f = build.parse_section(text, "Appraisal District")
    assert f["Phone"] == "254-897-4094"


def test_shipped_directory_covers_every_county():
    with open(county_contacts.PATH, newline="") as handle:
        rows = list(csv.DictReader(handle))
    appraisal = [r for r in rows if r["office"] == "appraisal_district"]
    assert len(appraisal) == 254
    assert all(r["phone"] and r["source_url"] for r in appraisal)


def test_contact_text_handles_county_suffix_and_unknowns():
    assert county_contacts.contact_text("Burnet County") == \
        county_contacts.contact_text("burnet")
    assert county_contacts.contact_text("Burnet").startswith("512-")
    assert county_contacts.contact_text("Nowhere") == ""
    assert county_contacts.contact_text(None) == ""


def test_txdot_district_for_a_county():
    d = county_contacts.txdot_district("Burnet County")
    assert d["district_name"] == "Austin"
    assert d["district_phone"].startswith("512-")
    assert county_contacts.txdot_district("Nowhere") == {}


def test_txdot_table_covers_every_county_and_district():
    with open(county_contacts.TXDOT_PATH, newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 254
    assert len({r["district_number"] for r in rows}) == 25
    assert all(r["district_phone"] and r["district_address"] for r in rows)


def test_parses_district_page_phone_and_address():
    from contacts import build_txdot_contacts as t
    text = ("Contact us Email Austin District --> --> call 512-832-7000 "
            "7901 N. I-35 Austin , TX 78753 --> --> See what TxDOT is")
    assert t.parse_district_page(text, "Austin") == (
        "512-832-7000", "7901 N. I-35 Austin, TX 78753")


def test_driveway_step_names_the_district_office():
    import land_check
    road = {"fronts_road": True, "roads": ["SH 29"]}
    step = land_check.driveway_step({"county": "Burnet"}, road)
    assert "Austin District" in step[2] and "512-832-7000" in step[2]


def test_electric_step_has_provider_phone_and_website():
    import land_check
    checks = {"electric": [{"name": "Bartlett Electric Cooperative, Inc.",
                            "phone": "254-527-3000",
                            "website": "https://www.bartlettelectric.com/"}]}
    task, why, who = land_check.electric_step(checks)
    assert "Bartlett Electric Cooperative" in task and "power line" in task
    assert "254-527-3000" in who and "bartlettelectric.com" in who


def test_electric_step_skipped_when_unknown_or_failed():
    import land_check
    assert land_check.electric_step(None) is None
    assert land_check.electric_step({"electric": []}) is None
    assert land_check.electric_step({"electric": {"error": "x"}}) is None
    assert land_check.electric_step(
        {"electric": [{"name": None, "phone": "1"}]}) is None


def test_tax_record_step_has_the_appraisal_district_contact():
    import land_check
    task, why, who = land_check.tax_record_step({"county": "Burnet"})
    assert "tax record" in task
    assert "Burnet County appraisal district" in who
    assert "512-756-8291" in who


def test_falling_water_levels_say_how_far_in_the_risk_line():
    import land_check
    trend = {"kind": "falling", "status": "check", "headline":
             "Water levels are falling here.", "detail": "d",
             "change_ft": 5.2, "declined_share": 0.89, "wells": 9}
    a = land_check.water_future_answer({"trend": trend, "margin_years": None})
    assert "5 ft deeper than in 2001–2010" in a["risk_text"]
    assert "89% of 9 declined" in a["risk_text"]
    steady = dict(trend, kind="steady")
    assert "risk_text" not in land_check.water_future_answer(
        {"trend": steady, "margin_years": None})


def test_septic_risk_line_carries_the_cost_models_range_once(monkeypatch):
    import land_check
    from costs.estimate import CostItem
    item = CostItem("septic", "Septic: engineered system", 10000, 20000,
                    "Medium", "x")
    monkeypatch.setattr(land_check, "homesite_costs",
                        lambda f, R, c: {"items": [item]})
    monkeypatch.setattr(land_check, "site_blocked", lambda R: None)
    monkeypatch.setattr(land_check, "failed_lookups", lambda R, f=None: [])
    a = {"question": "Will it take a septic system?", "status": "check",
         "headline": "h", "details": [], "sources": [],
         "risk_text": "Probably an engineered septic system: 100% poor"}
    R = {"parcel_acres": 5, "inputs": {"acres": 5}}
    land_check.verdict([a], {}, R, {})
    land_check.verdict([a], {}, R, {})
    assert a["risk_text"].count("installed") == 1
    assert "$10k–$20k installed" in a["risk_text"]


def test_well_only_cards_stop_counting_as_no_data_on_public_water():
    import land_check
    from verdict import rating

    def card(q, status, failed=False):
        a = {"question": q, "status": status, "headline": "No data here.",
             "details": ["d"], "sources": []}
        if failed:
            a["failed"] = True
        return a
    answers = [card("Is the water safe to drink?", "unknown"),
               card("Will the water last?", "unknown"),
               card("Can I get water?", "check"),
               card("Is there road access?", "good")]
    facts = {"regulation": {"systems": ["WEST CEDAR CREEK MUD"]}}
    land_check.demote_well_cards(answers, facts, {})
    assert [a["status"] for a in answers] == ["info", "info", "check", "good"]
    assert answers[0]["headline"].startswith("Only matters if you end up on")
    assert answers[0]["details"][0] == "No data here."
    text = rating(answers)[0]
    assert "no data" not in text[1]


def test_well_cards_untouched_without_a_service_area_or_when_failed():
    import land_check
    a = {"question": "Will the water last?", "status": "unknown",
         "headline": "h", "details": []}
    land_check.demote_well_cards([a], {}, {"utility": {}})
    assert a["status"] == "unknown"
    b = dict(a, failed=True)
    land_check.demote_well_cards([b], {"regulation": {"systems": ["X"]}}, {})
    assert b["status"] == "unknown"


def _start_app():
    import sys
    sys.path[:0] = ["src", "src/visualization"]
    import land_check
    land_check.render_start()


def test_start_page_offers_three_real_examples_and_each_loads_its_tract():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_function(_start_app, default_timeout=30).run()
    assert not at.exception, [e.value for e in at.exception]
    labels = [b.label for b in at.button]
    assert len(labels) == 3 and "Hill Country" in labels[0]
    at.button(key="lc_example_1").click().run()
    assert at.session_state["gw_lat"] == 32.3
    assert at.session_state["gw_lon"] == -101.5


def test_counties_to_watch_links_into_land_check_and_marks_confirmed():
    import pandas as pd
    import groundwater_page as gw
    change = pd.DataFrame({
        "county": ["Hays", "Bell", "Rusk"],
        "change_ft": [34.2, 12.0, -5.0],
        "monitoring_confirms": ["Yes", "No", "Yes"]})
    text = gw.counties_to_watch(change)
    assert "[Hays](?page=Land+check&county=Hays) +34 ft ✓" in text
    assert "[Bell](?page=Land+check&county=Bell) +12 ft" in text
    assert "Rusk" not in text                     # not deepening
    assert gw.counties_to_watch(change.iloc[0:0]) == ""


def test_water_utility_step_carries_the_phone_by_id_or_name():
    import land_check
    facts = {"regulation": {"pws_service_areas": [
        {"name": "WEST CEDAR CREEK MUD", "id": "TX1070190"}]}}
    assert land_check.water_utility_who(facts, "WEST CEDAR CREEK MUD") == \
        "West Cedar Creek MUD, 903-432-3704"
    # no ID in the facts: falls back to a unique name match
    assert land_check.water_utility_who({}, "CITY OF BURNET") == \
        "City of Burnet, 512-756-2402"
    # unknown system: just the name, as before
    assert land_check.water_utility_who({}, "NO SUCH WATER CO") == \
        "No Such Water Co"


def test_water_contacts_hold_phones_only():
    import csv
    with open(county_contacts.WATER_PATH, newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) > 3000
    assert set(rows[0]) == {"pwsid", "pws_name", "owner_type",
                            "population_served", "phone", "phone_ext",
                            "source_url"}
    assert all(r["pwsid"].startswith("TX") and r["phone"] for r in rows)


def test_water_name_match_ignores_punctuation():
    assert county_contacts.water_system_phone(name="Pollok Redtown WSC") == \
        "936-853-2611"


def test_run_in_threads_deadline_returns_timeout():
    import time
    from visualization.common import run_in_threads
    out = run_in_threads({"fast": lambda: 1,
                          "slow": lambda: time.sleep(3) or 2}, deadline=0.5)
    assert out["fast"] == 1
    assert isinstance(out["slow"], TimeoutError)


def test_public_text_hides_internals():
    from costs.config import public_sources_text, public_method_text
    raw = open("docs/DATA_SOURCES.md").read()
    pub = public_sources_text(raw)
    assert "src/" not in pub and "data/processed" not in pub
    assert "before redistribution or commercial use" not in pub
    method = public_method_text(open("docs/METHODOLOGY_COSTS.md").read())
    assert "steep side share of it" not in method
    assert "improvement value min" not in method


def test_rules_coverage_line_and_counts():
    from visualization import land_check
    ok = land_check.rules_coverage_line({
        "district_name": "Hill Country UWCD", "district": {"x": 1},
        "county": "Burnet", "septic_rules": {"local": {"params": {}}}})
    assert "✓ Hill Country UWCD well rules" in ok
    assert "✓ Burnet County septic order" in ok
    miss = land_check.rules_coverage_line({
        "district_name": "Some GCD", "district": None, "county": "Loving",
        "septic_rules": {"local": None}})
    assert "aren't in our data yet" in miss and "state minimums" in miss
    none = land_check.rules_coverage_line({
        "county": "Loving", "septic_rules": {}, "regulation": {"gcds": []}})
    assert "Not in a groundwater district" in none
    unknown = land_check.rules_coverage_line({"county": "Loving",
                                              "septic_rules": {}})
    assert "groundwater district" not in unknown
    districts, orders = land_check.coverage_counts()
    assert orders == 26


def test_county_districts_ignores_stray_wells():
    """Williamson County has ~0.5% of its wells (mislocated in the driller
    reports) inside Central Texas GCD, which lies in Burnet County. The
    county view must not list it; Burnet's own wells still do."""
    import pytest
    from visualization import land_check
    try:
        land_check.water_context.load_boundaries()
    except FileNotFoundError:
        pytest.skip("boundaries not built")
    stray = (30.679, -98.031)          # inside Central Texas GCD
    outside = (30.66, -97.9)           # Liberty Hill area: no district
    mostly_outside = tuple([stray] + [outside] * 149)
    assert land_check.county_districts("Williamson", mostly_outside) == []
    inside = tuple([stray] * 150)
    got = land_check.county_districts("Burnet", inside)
    assert got and got[0][0] == "Central Texas GCD"


def test_cost_tile_names_what_is_not_priced():
    from visualization import land_check
    cost = {"typical": 12000, "p10": 9000, "p90": 16000,
            "not_priced": [
                "Sewer or septic: inside Liberty Hill's city limits ...",
                "Power line extension: if the provider has to extend ...",
                "Couldn't check the wildfire map, so ..."]}
    title, value, note = land_check._tile_cost({}, {}, {"cost": cost})
    assert value.endswith("+")
    assert "sewer or septic and power line extension" in note
    cost["not_priced"] = []
    assert not land_check._tile_cost({}, {}, {"cost": cost})[1].endswith("+")
