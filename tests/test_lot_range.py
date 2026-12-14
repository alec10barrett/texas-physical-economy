"""Homesite range: engineered-septic lot size and the low-end count."""

import math

import pytest

import lot_range
from costs.config import load_config

CFG = load_config("config/lots.yaml")


def test_spray_area_uses_most_flow_and_lowest_rate():
    # 300 gpd / 0.035 gal/sq ft/day (30 TAC §285.91(3); §285.90(1))
    assert lot_range.spray_area_sqft(CFG) == pytest.approx(8571.4, abs=0.1)


def test_engineered_lot_geometry():
    side = 50 + 20 + math.sqrt(300 / 0.035) + 100 / math.sqrt(2)
    assert lot_range.engineered_lot_acres(CFG, 50) == \
        pytest.approx(side * side / 43_560)
    assert 1.2 < lot_range.engineered_lot_acres(CFG, 50) < 1.3


def test_needs_engineered():
    assert lot_range.needs_engineered(0.6, 0.5) is True
    assert lot_range.needs_engineered(0.2, 0.5) is False
    assert lot_range.needs_engineered(None, 0.5) is None
    assert lot_range.needs_engineered(0.0, 0.5, edwards_recharge=True)


def test_low_end_settings():
    lot, usable = lot_range.low_end_settings(CFG, True, 50, 1.0)
    assert lot == pytest.approx(lot_range.engineered_lot_acres(CFG, 50))
    assert usable == pytest.approx(0.75)
    # conventional soils: target lot kept, only more land for roads
    lot, usable = lot_range.low_end_settings(CFG, False, 50, 1.0)
    assert lot == 1.0 and usable == pytest.approx(0.75)
    # unknown soils: the range covers an engineered system
    lot, _ = lot_range.low_end_settings(CFG, None, 50, 1.0)
    assert lot > 1.2


def test_falls_tract_range():
    """5.54 ac, 1-acre rule minimum, engineered soils: 3-4 homesites."""
    import feasibility as fz
    state = {"private_well_property_line_ft": 50,
             "private_well_septic_field_ft": 100}
    high = fz.lot_yield(5.54, 1.0, None, state, fz.Assumptions(), "private",
                        {"min_lot_private_well": 1.0})
    lot, usable = lot_range.low_end_settings(CFG, True, 50, 1.0)
    low = fz.lot_yield(5.54, lot, None, state,
                       fz.Assumptions(usable_share=usable), "private",
                       {"min_lot_private_well": 1.0})
    assert (low["max_lots"], high["max_lots"]) == (3, 4)


def test_lot_count_text():
    import land_check
    assert land_check.lot_count_text(3, 4) == "about 3–4"
    assert land_check.lot_count_text(4, 4) == "up to 4"


def _low(lot_acres, engineered=True):
    return {"roads_share": 0.25, "engineered": engineered,
            "lot_acres": lot_acres, "engineered_lot_acres": 1.25,
            "spray_area_sqft": 8571, "well_to_line_ft": 50,
            "cfg": {"spray_to_private_well_ft": {"value": 100},
                    "spray_to_property_line_ft": {"value": 20}}}


def test_assumptions_name_spray_lot_only_when_it_binds():
    import land_check
    private = {"gross_acres": 80, "usable_acres": 68, "lot_acres": 2.0}
    text = land_check.lot_assumptions_text(private, _low(2.0))
    assert "already has room" in text and "uses 1.25-acre" not in text
    private = {"gross_acres": 5.5, "usable_acres": 4.7, "lot_acres": 1.0}
    text = land_check.lot_assumptions_text(private, _low(1.25))
    assert "uses 1.25-acre lots" in text and "Table X" in text
    text = land_check.lot_assumptions_text(private, _low(1.0, False))
    assert "spray" not in text


def test_lot_count_capped_on_large_tracts():
    from src.visualization import land_check
    assert land_check.lot_count_text(1258, 1781) == "more than 100"
    assert land_check.lot_count_text(99, 100) == "about 99–100"
