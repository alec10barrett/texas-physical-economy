"""Risks vs opportunities: lot potential is upside, not a risk, unless a
real limit applies."""

import land_check
import plan as plans
import verdict

A = land_check._answer


def lots_R(max_lots, district_name=None, district=None, public_lots=None,
           inside=None):
    lot = {"max_lots": max_lots, "lot_acres": 1.0,
           "binding_text": "Your target lot size of 1 acre is above every "
                           "rule minimum.", "binding_cite": ""}
    pub = {**lot, "max_lots": public_lots if public_lots is not None
           else max_lots}
    return {"lots_ready": True, "private": lot, "public": pub,
            "parcel_acres": 117.0, "inputs": {"acres": 117.0},
            "buildable": 117.0, "district_name": district_name,
            "district": district,
            "utility": {"inside": inside or []}}


def test_lot_potential_is_an_opportunity_not_a_risk():
    card = land_check.lots_answer(lots_R(81, "Some GCD", {"min_lot_acres": 2}))
    # A count is an estimate, not a pass: neutral "info", not "good".
    assert card["status"] == "info"
    assert land_check.STATUS["info"][1] == "Estimate"
    assert "81 homesites" in card["opportunity"]
    assert card not in verdict.top_risks([card])


def test_unknown_district_rules_make_it_a_risk_that_names_the_limit():
    card = land_check.lots_answer(
        lots_R(81, "Neches & Trinity Valleys GCD", None))
    assert card["status"] == "check"
    # The upside still shows, with the card's caveat attached.
    assert card["opportunity"].startswith("Room for up to 81 homesites")
    assert ("Neches & Trinity Valleys GCD's well rules aren't in our data, "
            "so it may be high") in card["opportunity"]
    text = verdict.risk_text(card)
    assert text.startswith("Homesites: Neches & Trinity Valleys GCD's well "
                           "rules aren't in our dataset")
    assert "81" not in text


def test_upside_never_says_about_0_along_the_road():
    R = lots_R(4)
    R["frontage"] = {"total_ft": 0.0, "lots_fewest": 0, "lots_most": 0,
                     "per_lot_ft": (50, 170)}
    card = land_check.lots_answer(R)
    assert "about 0" not in card["opportunity"]
    R["frontage"] = {**R["frontage"], "total_ft": 200.0, "lots_most": 2}
    assert "about 2 along existing road frontage" in \
        land_check.lots_answer(R)["opportunity"]


def test_single_homesite_is_not_an_opportunity():
    card = land_check.lots_answer(lots_R(1))
    assert "opportunity" not in card


def test_public_water_is_an_opportunity():
    facts = {"regulation": {"systems": ["CITY OF SEGUIN"]}, "reports": 50,
             "level_ft": 40.0, "depth_ft": 120.0, "yield_gpm": 20.0,
             "depth_range": None, "dry_rate": None, "state_dry_rate": 0.02}
    card = land_check.water_source_answer(facts, {"utility": {}})
    assert "City of Seguin" in card["opportunity"]
    assert verdict.opportunities([card]) == [card["opportunity"]]
    assert card["status"] == "check"
    assert "service area covers this point" in card["headline"]


def test_missing_water_service_area_data_is_not_treated_as_no_public_water():
    facts = {"regulation": {"service_area_layers": {
        "twdb_public_water": False, "puc_water_ccn": False}},
        "reports": 50, "level_ft": 40.0, "depth_ft": 120.0,
        "yield_gpm": 20.0, "depth_range": None, "dry_rate": None,
        "state_dry_rate": 0.02}
    card = land_check.water_source_answer(facts, {"utility": {}})
    assert card["status"] == "unknown"
    assert "wasn't available to check" in card["headline"]
    assert "No public water here" not in card["headline"]


def test_absent_water_boundary_is_a_follow_up_not_a_clear():
    facts = {"regulation": {"systems": [], "service_area_layers": {
        "twdb_public_water": True, "puc_water_ccn": True}},
        "reports": 50, "level_ft": 40.0, "depth_ft": 120.0,
        "yield_gpm": 20.0, "depth_range": None, "dry_rate": None,
        "state_dry_rate": 0.02}
    card = land_check.water_source_answer(facts, {"utility": {}})
    assert card["status"] == "check"
    assert "service area is mapped here" in card["headline"]
    assert "does not prove that no utility can serve" in card["details"][0]


def test_water_boundary_status_and_vintage_are_exposed():
    facts = {"regulation": {
        "systems": ["CITY OF SEGUIN"],
        "service_area_layers": {"twdb_public_water": True,
                                "puc_water_ccn": True},
        "pws_service_areas": [{"name": "CITY OF SEGUIN",
                               "status": "Not Started",
                               "survey_year": 2026,
                               "source": "System"}]},
        "reports": 50, "level_ft": 40.0, "depth_ft": 120.0,
        "yield_gpm": 20.0, "depth_range": None, "dry_rate": None,
        "state_dry_rate": 0.02}
    card = land_check.water_source_answer(facts, {"utility": {}})
    details = " ".join(card["details"])
    assert "system-reported" in details
    assert "TWDB boundary status: Not Started" in " ".join(card["details"])
    assert "Last reported survey: 2026" in " ".join(card["details"])


def test_rating_pluralizes():
    rated, counts = verdict.rating([A("q", "problem", "h")])
    assert rated[1].startswith("1 possible deal-killer —")
    rated, _ = verdict.rating([A("q", "problem", "h"), A("r", "problem", "h")])
    assert rated[1].startswith("2 possible deal-killers")


def test_single_lot_unknown_rules_wording():
    card = land_check.lots_answer(lots_R(1, "Mesa UWCD", None))
    assert "confirm a new home well is allowed" in verdict.risk_text(card)


def test_failed_checks_qualify_the_verdict():
    answers = [A("q", "check", "h"), A("r", "unknown", "Partly checked.")]
    rated, _ = verdict.rating(answers, failed=1)
    assert rated[1].startswith("No deal-killers found in the checks that completed")
    assert "1 check has no data" in rated[1]
    assert "1 check couldn't run" in rated[1]
    rated, _ = verdict.rating([A("q", "good", "h")], failed=2)
    assert rated[0] == "unknown"
    rated, _ = verdict.rating([A("q", "good", "h")])
    assert rated == ("good", "No red flags in the public records we checked. This is a screening, not a clearance.")


def test_unknown_checks_prevent_an_all_clear():
    rated, counts = verdict.rating([
        A("Is there road access?", "good", "Touches a mapped road."),
        A("Can I get water?", "unknown", "Not enough nearby well data."),
    ])
    assert rated[0] == "unknown"
    assert "1 check has no data" in rated[1]
    assert counts["unknown"] == 1


def test_known_risk_verdict_also_discloses_unknown_checks():
    rated, _ = verdict.rating([
        A("Is there road access?", "problem", "No mapped access."),
        A("Can I get water?", "unknown", "Not enough nearby well data."),
    ])
    assert rated[0] == "problem"
    assert "1 check has no data" in rated[1]


def test_uncertainty_items_follow_plan_priority_and_include_partial_failures():
    answers = [
        A("Can I get water?", "unknown", "Sparse data."),
        {**A("Power and internet?", "check", "Provider found."),
         "failed": True},
        A("Is there road access?", "unknown", "Road lookup absent."),
    ]
    ordered = verdict.uncertainty_items(answers, plans.risk_order("build"))
    assert [a["question"] for a in ordered] == [
        "Is there road access?", "Can I get water?", "Power and internet?"]


def test_estimate_status_is_neutral_everywhere():
    import pdf_report
    answers = [A("q", "info", "h"), A("r", "good", "h")]
    rated, counts = verdict.rating(answers)
    assert rated[0] == "good" and counts["info"] == 1
    assert verdict.top_risks(answers) == []
    assert land_check.tally_text(["info", "good", "info"]) == \
        "1 nothing flagged · 2 estimates"
    for status in land_check.STATUS:
        assert status in pdf_report.STATUS_COLOR
        assert status in pdf_report.STATUS_WORD
        assert status in land_check.TALLY_WORDS
        for cls in ("lc-card", "lc-pill", "lc-dot"):
            assert f".{cls}.{status}" in land_check.CARD_CSS
    out = land_check.card_html({**A("How many homesites could it hold?",
                                     "info", "About 1–2 homesites."),
                                "sources": None})
    assert "lc-card info" in out and "Estimate" in out


def test_verdict_headline_counts_the_items_to_check():
    from verdict import rating
    def cards(n):
        return [{"question": f"Q{i}", "status": "check", "headline": "x"}
                for i in range(n)]
    one = rating(cards(1))[0][1]
    seven = rating(cards(7))[0][1]
    assert one == ("No deal-killers found in the records we checked, but "
                   "1 item to look into.")
    assert seven == ("No deal-killers found in the records we checked, but "
                     "7 items to look into.")
