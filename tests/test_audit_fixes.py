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
