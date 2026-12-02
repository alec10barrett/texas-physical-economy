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


# ---- the report: headline depth says which wells and years; one finding

def report_facts(with_trend=True):
    s = water_context.new_well_shift(reports(42, 74, middle_level=53),
                                     (2001, 2026), radius=5)
    t = trend(2.18) if with_trend else None
    return {"lat": 30.8, "lon": -98.3, "radius": 5, "county": "Burnet",
            "reports": 556, "level_reports": 260, "level_ft": 53.0,
            "level_years": (2001, 2026), "report_years": (2001, 2026),
            "depth_ft": 200.0, "yield_gpm": 15.0, "water_column_ft": None,
            "dry_rate": None, "state_dry_rate": 0.02, "margin_years": None,
            "monitored": None, "trend": t, "new_wells": s,
            "new_well_note": water_context.new_well_note(s, t),
            "quality": None, "regulation": None, "parcel": None,
            "oil_gas": None}


def test_verdict_states_basis_of_typical_depth():
    import site_report
    icon, head, detail = site_report.verdict_lines(report_facts())[0]
    assert "53 ft" in head
    assert "finished 260 wells within 5 mi, 2001–2026" in detail
    assert "not a current reading" in detail


def test_verdict_combines_trend_and_new_wells():
    import site_report
    lines = site_report.verdict_lines(report_facts())
    trend_line = [d for _, h, d in lines if "slipping" in h][0]
    assert "2 ft deeper" in trend_line
    assert "doesn't mean the water table dropped 32 ft" in trend_line


def test_verdict_without_trend_still_explains_new_wells():
    import site_report
    lines = site_report.verdict_lines(report_facts(with_trend=False))
    assert any("No monitored-well trend" in h for _, h, _ in lines)


def test_report_rows_label_each_number():
    import site_report
    html = site_report.report_html(report_facts())
    assert "not a current reading" in html
    assert "42 ft (2001–2005) → 74 ft (2022–2026)" in html
    assert "2 ft deeper (2001–2010 → 2017–2026, 5 wells)" in html


# ---- the "Will the water last?" card: one combined finding

def test_card_keeps_monitored_trend_and_explains_new_wells():
    import land_check
    facts = report_facts()
    card = land_check.water_future_answer(facts)
    assert card["headline"] == facts["trend"]["headline"]
    assert card["status"] == facts["trend"]["status"]
    assert card["details"][0] == facts["trend"]["detail"]
    assert facts["new_well_note"] in card["details"]
    assert any("groundwater district" in d for d in card["details"])


def test_card_without_monitoring_mentions_new_wells_honestly():
    import land_check
    facts = report_facts(with_trend=False)
    facts["monitoring"] = {"aquifers": ["Hickory"], "chart_wells": [],
                           "other_wells": 0, "search_mi": 10}
    card = land_check.water_future_answer(facts)
    assert card["status"] == "unknown"
    joined = " ".join(card["details"])
    assert "can't tell which" in joined
    assert "groundwater district" in joined


def test_card_unchanged_without_a_gap():
    import land_check
    facts = report_facts()
    facts["new_well_note"] = None
    card = land_check.water_future_answer(facts)
    assert not any("new well" in d.lower() for d in card["details"])
