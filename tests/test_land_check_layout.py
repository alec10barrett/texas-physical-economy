"""Land check presentation: card grouping, tallies, short provider names,
cards that fold long detail under "More"."""

import land_check as lc
from buyer_checks import short_provider


def _a(q, status="good", details=("one", "two", "three")):
    return {"question": q, "status": status, "headline": "H",
            "details": list(details), "tab": None, "sources": None}


def test_cards_group_into_sections_in_order():
    answers = [_a("Power and internet?"), _a("Can I get water?"),
               _a("Oil, gas and mineral rights?"), _a("Something new?")]
    groups = lc.group_answers(answers)
    assert [t for t, _ in groups] == ["Water", "Building a home",
                                      "Land, law and rights"]
    assert groups[-1][1][-1]["question"] == "Something new?"


def test_tally_reads_in_plain_words():
    assert lc.tally_text(["check", "good", "good", "check", "unknown"]) == \
        "2 to look into · 1 not enough data · 2 nothing flagged"
    assert lc.tally_text(["problem"]) == "1 likely problem"


def test_card_folds_extra_details_and_labels_status():
    out = lc.card_html(_a("Can I get water?", "check"))
    assert "More (2)" in out and "Look into this" in out
    assert "<p class='lc-d'>one</p>" in out
    assert "<p class='lc-d'>two</p></details>" not in out
    assert "🟡" not in out


def test_no_lone_card_in_a_row():
    assert lc.grid_class(4) == "c2" and lc.grid_class(3) == "c3"


def test_checklist_progress_is_tract_specific():
    first = lc.todo_key(30.8, -98.3, 1, "Call about water")
    other_tract = lc.todo_key(30.9, -98.3, 1, "Call about water")
    other_action = lc.todo_key(30.8, -98.3, 2, "Call about water")
    assert first != other_tract
    assert first != other_action


def test_checklist_csv_includes_contacts_and_completion_status():
    import csv
    from io import StringIO

    content = lc.checklist_csv([
        ("Call the water utility", "Confirm fees, wait and line access.",
         "Utility office"),
        ("Order a title search", "Check easements, including minerals.",
         "Title company"),
    ], [True, False])
    rows = list(csv.reader(StringIO(content)))
    assert rows == [
        ["Status", "Action", "Why", "Contact"],
        ["Done", "Call the water utility",
         "Confirm fees, wait and line access.", "Utility office"],
        ["To do", "Order a title search",
         "Check easements, including minerals.", "Title company"],
    ]


def _checklist_app():
    import sys
    sys.path[:0] = ["src", "src/visualization"]
    import streamlit as st
    import land_check as land
    items = [
        ("Call the water utility", "Confirm fees and wait.", "Utility office"),
        ("Order a title search", "Check easements.", "Title company"),
    ]
    land.render_checklist(items, 30.8, -98.3)


def test_checklist_progress_updates_and_download_is_rendered():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_function(_checklist_app, default_timeout=30).run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("0 of 2 steps complete" in caption.value
               for caption in at.caption)
    at.checkbox(key=lc.todo_key(
        30.8, -98.3, 1, "Call the water utility")).check().run()
    assert any("1 of 2 steps complete" in caption.value
               for caption in at.caption)
    assert [button.label for button in at.get("download_button")] == [
        "Download due-diligence checklist"]


def _tract_R():
    return {"parcel": {"parcel_id": "49628", "owner_type": "Individual",
                       "appraisal_district": "BURNET APPRAISAL DISTRICT"},
            "parcel_acres": 5.1, "county": "Burnet",
            "district_name": "Central Texas GCD", "lat": 30.8, "lon": -98.3,
            "inputs": {"acres": None}}


def test_owner_type_is_not_shown():
    R = _tract_R()
    assert "owner" not in lc.tract_summary(R, {}).lower()
    rows = dict(lc.summary_rows(R, {}, {}))
    assert not any("owner" in k.lower() for k in rows)


def test_search_radius_is_stated():
    assert "within 5 mi" in lc.radius_note(5)
    assert "picked automatically" in lc.radius_note(7.5)
    assert "7.5 mi" in lc.radius_note(7.5)
    assert lc.radius_note(None) == ""
    rows = dict(lc.summary_rows(_tract_R(), {"radius": 5}, {}))
    assert rows["Well search radius"].startswith("5 mi")


def test_active_drillers_count_only_water_supply_wells():
    import pandas as pd
    reports = pd.DataFrame({
        "company_name": ["Boring Env"] * 5 + ["Home Wells"] * 2
        + ["Old Driller"] * 3,
        "water_supply_use": [False] * 5 + [True] * 2 + [True] * 3,
        "year": [2025] * 7 + [2010] * 3})
    assert lc.active_drillers(reports) == ["Home Wells"]
    assert lc.active_drillers(reports.iloc[:0]) == []


def _terrain(grid, steep15, steep30=0.0):
    import numpy as np
    return {"slope_grid": np.asarray(grid, dtype=float), "cell_dx_m": 4.0,
            "cell_dy_m": 4.0, "relief_ft": 40.0,
            "steep_share": {10: steep15, 15: steep15, 30: steep30}}


def test_steep_side_reads_the_slope_grid():
    import numpy as np
    grid = np.full((20, 20), 3.0)
    grid[:, 14:] = 25.0                       # east side is steep
    assert lc.steep_side(_terrain(grid, 0.3)) == "east"
    grid = np.full((20, 20), 3.0)
    grid[:6, :] = 25.0                        # north edge
    assert lc.steep_side(_terrain(grid, 0.3)) == "north"
    grid = np.full((20, 20), 3.0)
    grid[::2, ::2] = 25.0                     # scattered evenly
    assert lc.steep_side(_terrain(grid, 0.25)) is None
    assert lc.steep_side({"steep_share": {15: 0.3}}) is None


def test_land_card_puts_headline_issues_first():
    import numpy as np
    grid = np.full((20, 20), 3.0)
    grid[:, 11:] = 25.0
    R = {"parcel": {"rings": [[[0, 0], [1, 0], [1, 1]]]},
         "flood": {"mapped": True, "sfha_share": 0.03, "floodway_share": 0},
         "constraints": {"crossing": [], "horizontal_under": 0},
         "terrain": _terrain(grid, 0.45),
         "homesite": {"found": True, "area_acres": 2.1}}
    card = lc.land_risks_answer(R)
    assert "steep ground (45% over 15% slope)" in card["headline"]
    first_two = " ".join(card["details"][:card["shown"]])
    assert "floodplain" in first_two
    assert "45% of the tract is steeper than 15% slope, mostly on the east" \
        in first_two
    assert "2.1 acres" in first_two
    assert card["details"][-1] == "No mapped pipelines cross it."


def test_short_provider_drops_corporate_suffix():
    assert short_provider("Oncor Electric Delivery Company LLC") == \
        "Oncor Electric Delivery"
    assert short_provider("Navasota Valley Electric Cooperative, Inc.") == \
        "Navasota Valley Electric Cooperative"
