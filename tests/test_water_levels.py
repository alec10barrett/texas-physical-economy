"""New-well reports vs monitored wells: one combined water-level finding."""

import pandas as pd

import water_context
import water_rules


def reports(early_level, recent_level, n=12, early_depth=180,
            recent_depth=245, middle_level=None):
    rows = []
    for i in range(n):
        rows.append({"year": 2001 + i % 5, "static_level_ft": early_level,
                     "total_depth_ft": early_depth, "artesian": False})
        rows.append({"year": 2022 + i % 5, "static_level_ft": recent_level,
                     "total_depth_ft": recent_depth, "artesian": False})
    for i in range(n):
        rows.append({"year": 2010 + i % 8,
                     "static_level_ft": middle_level or early_level,
                     "total_depth_ft": early_depth, "artesian": False})
    return pd.DataFrame(rows)


def trend(change, share=0.8):
    return water_context.water_level_trend({
        "wells": 5, "median_change_ft": change,
        "rate_ft_per_year": change / 16, "declined_share": share,
        "search_mi": 10, "aquifers": ["Hickory"]})


def test_thresholds_live_in_config():
    cfg = water_rules.load_config()
    for key in ("window_years", "min_reports", "big_shift_ft"):
        entry = cfg["new_wells"][key]
        assert entry["kind"] == "assumption"
        assert "METHODOLOGY_WATER.md#new-well-reports" in entry["source_url"]


def test_shift_matches_chart_windows():
    s = water_context.new_well_shift(reports(42, 74, middle_level=53),
                                     (2001, 2026), radius=5)
    assert s["early_years"] == (2001, 2005)
    assert s["recent_years"] == (2022, 2026)
    assert (s["early_ft"], s["recent_ft"], s["shift_ft"]) == (42, 74, 32)
    assert s["early_depth_ft"] == 180 and s["recent_depth_ft"] == 245


def test_shift_needs_enough_reports_and_years():
    assert water_context.new_well_shift(reports(42, 74, n=9),
                                        (2001, 2026)) is None
    assert water_context.new_well_shift(reports(42, 74), (2001, 2010)) is None


def test_big_new_well_shift_with_small_monitored_change_is_explained():
    s = water_context.new_well_shift(reports(42, 74, middle_level=53),
                                     (2001, 2026), radius=5)
    note = water_context.new_well_note(s, trend(2.18))
    assert "within 5 mi in 2022–2026" in note
    assert "doesn't mean the water table dropped 32 ft" in note
    assert "different well" in note
    assert "drilled deeper: typically 245 ft, versus 180 ft" in note
    assert "don't show that change" in note
    assert "better guide" in note
    assert "sits between the two" in note


def test_monitored_and_new_wells_agree_no_note():
    s = water_context.new_well_shift(reports(42, 74), (2001, 2026))
    assert water_context.new_well_note(s, trend(25, 0.9)) is None


def test_small_new_well_shift_no_note():
    s = water_context.new_well_shift(reports(42, 50), (2001, 2026))
    assert water_context.new_well_note(s, trend(2)) is None


def test_no_monitoring_is_honest_both_ways():
    s = water_context.new_well_shift(reports(42, 74), (2001, 2026))
    note = water_context.new_well_note(s, None)
    assert "not only when water levels fall" in note
    assert "can't tell which" in note
    assert "doesn't mean" not in note


def test_shallower_shift_is_worded_as_rise():
    s = water_context.new_well_shift(
        reports(80, 40, early_depth=300, recent_depth=200), (2001, 2026))
    note = water_context.new_well_note(s, trend(1, 0.5))
    assert "doesn't mean the water table rose 40 ft" in note
    assert "drilled shallower" in note
