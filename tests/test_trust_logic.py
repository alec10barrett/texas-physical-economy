"""Unit tests for the P0 trust fixes: one water-trend result, cited lot
limits, no invented acreage, Edwards zone findings, parcel matching."""

import pytest

import edwards
import feasibility as fz
import land_check
import water_context
from matching import parcels


def summary(change, share, wells=7):
    return {"wells": wells, "median_change_ft": change,
            "rate_ft_per_year": change / 16, "declined_share": share,
            "search_mi": 10}


# ---- water-level trend: one classifier, both numbers, disagreement = 🟡

@pytest.mark.parametrize("change,share,kind,status", [
    (12, 0.9, "falling", "check"),
    (-12, 0.1, "rising", "good"),
    (1, 0.5, "steady", "good"),
    (-1, 0.2, "steady", "good"),
    (2, 0.86, "mixed", "check"),    # the Burnet case: small change, most fell
    (8, 0.4, "mixed", "check"),     # big median drop, but most wells rose
    (-8, 0.7, "mixed", "check"),
])
def test_trend_classes(change, share, kind, status):
    trend = water_context.water_level_trend(summary(change, share))
    assert trend["kind"] == kind
    assert trend["status"] == status


def test_trend_detail_shows_both_numbers():
    trend = water_context.water_level_trend(summary(2, 0.86))
    assert "2 ft deeper" in trend["detail"]
    assert "86%" in trend["detail"]


def test_falling_with_short_margin_is_red():
    trend = water_context.water_level_trend(summary(20, 0.9), margin_years=20)
    assert trend["status"] == "problem"


def test_card_and_verdict_use_same_trend():
    trend = water_context.water_level_trend(summary(2, 0.86))
    facts = {"trend": trend, "monitored": summary(2, 0.86),
             "margin_years": None}
    card = land_check.water_future_answer(facts)
    assert card["headline"] == trend["headline"]
    assert card["status"] == "check"
    assert trend["detail"] in card["details"]


# ---- lot yield: say which rule binds, with its citation

STATE = {"private_well_property_line_ft": 50,
         "private_well_cite": "16 TAC §76.100(a)-(b)"}
CTGCD = {"min_lot_acres": 2, "property_line_setback_ft": 50,
         "well_spacing_ft": 100,
         "sources": {"tract": "tract_size_rules / §3.67(b), Appendix A"}}
SEPTIC = {"min_lot_private_well": 1.0, "min_lot_public_water": 0.5,
          "min_lot_private_source": "30 TAC §285.4(a)(1)",
          "min_lot_public_source": "30 TAC §285.4(a)(1)",
          "drainfield_to_private_well_ft": 100}


def test_district_minimum_is_named_and_cited():
    private, _, _ = fz.evaluate(5.0, 1.0, CTGCD, STATE, {}, {},
                                fz.Assumptions(), 4, "Central Texas GCD",
                                SEPTIC)
    assert private["binding"] == "district minimum lot size"
    assert "Central Texas GCD requires at least 2 acres" in \
        private["binding_text"]
    assert "§3.67(b)" in private["binding_cite"]


def test_septic_minimum_is_named_and_cited():
    septic = {**SEPTIC, "min_lot_private_well": 2.0,
              "min_lot_private_source": "Williamson County OSSF Order"}
    private, _, _ = fz.evaluate(10.0, 1.0, None, STATE, {}, {},
                                fz.Assumptions(), 4, None, septic)
    assert private["binding"] == "septic minimum lot size"
    assert "Williamson County OSSF Order" in private["binding_cite"]


# ---- no parcel: never invent acreage

def test_no_parcel_lots_answer_asks_for_acreage():
    R = {"lots_ready": False, "private": None, "public": None,
         "parcel_acres": None}
    answer = land_check.lots_answer(R)
    assert answer["status"] == "unknown"
    assert answer["acres_input"] is True
    assert "Enter acreage" in answer["headline"]


# ---- Edwards Aquifer zones

def test_edwards_recharge_finding():
    finding = edwards.assess({edwards.RECHARGE: 1.0}, 1.7, 0, "Williamson")
    assert finding["status"] == "check"
    assert "recharge zone" in finding["headline"]
    cites = " ".join(c for _, c in finding["lines"])
    assert "213.4(a)(1)" in cites and "285.40(c)(1)" in cites
    assert "(512) 339-2929" in finding["todo"][2]


def test_edwards_large_single_lot_exception_mentioned():
    finding = edwards.assess({edwards.RECHARGE: 1.0}, 12.0, 1, "Hays")
    assert any("qualifies for a single home" in t for t, _ in
               finding["lines"])


def test_edwards_outside_zones():
    assert edwards.assess({}, 10, 1, "Harris") is None


def test_edwards_zone_lookup_georgetown_point():
    shares = edwards.zones_at(30.66239, -97.76041)
    assert shares.get(edwards.RECHARGE) == 1.0


def test_edwards_rule_quotes_verified():
    rules = edwards.load_rules()["rules"]
    assert all(rule.get("verified") for rule in rules.values())


# ---- parcel matching helpers

def test_address_key():
    assert parcels._address_key("108 JIM BOWIE DR, GEORGETOWN, TX") == \
        ("108", "JIM")
    assert parcels._address_key("1200 N CO RD 140") == ("1200", "CO")
    assert parcels._address_key("Hays County") is None


def test_distance_to_square():
    ring = [[0.0, 0.0], [0.001, 0.0], [0.001, 0.001], [0.0, 0.001]]
    assert parcels.distance_to_rings_m([ring], 0.0005, 0.0005) == 0
    d = parcels.distance_to_rings_m([ring], 0.0005, 0.0012)
    assert 20 < d < 25  # 0.0002 deg of latitude ≈ 22 m


def test_interior_point_of_l_shape():
    ring = [[0, 0], [3, 0], [3, 1], [1, 1], [1, 3], [0, 3]]
    lat, lon = parcels.interior_point([ring])
    assert parcels._contains([ring], lon, lat)
