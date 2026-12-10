"""Buyer's plan: what it reorders and what it must never change."""

import plan as plans
from verdict import opportunities, rating, top_risks


def _card(q, status="check", **extra):
    return {"question": q, "status": status, "headline": q, **extra}


ALL = [plans.Q_WATER, plans.Q_QUALITY, plans.Q_LAST, plans.Q_EDWARDS,
       plans.Q_SEPTIC, plans.Q_LOTS, plans.Q_ACCESS, plans.Q_POWER,
       plans.Q_LAND, plans.Q_CITY, plans.Q_MINERALS, plans.Q_NATURE]


def test_every_plan_places_every_card_once_and_names_valid_tiles():
    from land_check import TILES
    for pid, plan in plans.PLANS.items():
        placed = [q for _, qs in plan["sections"] for q in qs]
        assert sorted(placed) == sorted(ALL), pid
        assert sorted(plan["risk_order"]) == sorted(ALL), pid
        assert len(plan["tiles"]) == 4 and set(plan["tiles"]) <= set(TILES)


def test_plan_changes_what_leads_but_not_the_rating():
    cards = [_card(plans.Q_LOTS), _card(plans.Q_MINERALS),
             _card(plans.Q_SEPTIC), _card(plans.Q_WATER, "good")]
    build = [a["question"] for a in top_risks(
        cards, order=plans.risk_order("build"))]
    split = [a["question"] for a in top_risks(
        cards, order=plans.risk_order("split"))]
    hold = [a["question"] for a in top_risks(
        cards, order=plans.risk_order("hold"))]
    assert build[0] == plans.Q_SEPTIC          # homesites last for a build
    assert split[0] == plans.Q_LOTS
    assert hold[0] == plans.Q_MINERALS
    # The overall rating reads the cards, not the plan.
    assert rating(cards)[0][0] == "check"


def test_lot_upside_only_for_split_and_hold():
    lots = _card(plans.Q_LOTS, "info", opportunity="Room for 40 homesites")
    water = _card(plans.Q_WATER, "good", opportunity="Public water here")
    cards = [lots, water]
    assert opportunities(cards, lambda a: plans.wanted_upside(a, "build")) \
        == ["Public water here"]
    assert len(opportunities(
        cards, lambda a: plans.wanted_upside(a, "split"))) == 2


def test_cards_follow_the_plans_section_order():
    cards = [_card(q) for q in ALL]
    first = [a["question"] for a in plans.ordered_answers(cards, "split")]
    assert first[0] == plans.Q_LOTS and first[-1] == plans.Q_POWER
    assert len(first) == len(ALL)


def test_checklist_reorders_by_plan_and_keeps_the_rest():
    items = [("Get a boundary survey", "", ""),
             ("Ask the county about platting", "", ""),
             ("Have a site evaluator test the soil for septic", "", ""),
             ("Confirm legal access before anything else", "", ""),
             ("Something we don't know about", "", "")]
    build = [i[0] for i in plans.order_checklist(items, "build")]
    split = [i[0] for i in plans.order_checklist(items, "split")]
    assert build[0].startswith("Confirm legal access")
    assert build.index("Have a site evaluator test the soil for septic") < \
        build.index("Ask the county about platting")
    assert split.index("Ask the county about platting") == 1
    assert build[-1] == "Something we don't know about" or \
        build[-1] == "Get a boundary survey"
    assert sorted(build) == sorted(i[0] for i in items)


def test_subdivision_task_is_only_added_for_split_plan(monkeypatch):
    import land_check as lc
    monkeypatch.setattr(lc.site_report, "quality_finding",
                        lambda facts: {"todo": None})
    monkeypatch.setattr(lc, "edwards_finding", lambda R: None)
    monkeypatch.setattr(lc, "failed_lookups", lambda R, facts: [])
    monkeypatch.setattr(lc, "_septic_agent", lambda R: "Septic authority")
    facts = {"regulation": {"systems": ["Test water utility"]}}
    R = {"constraints": {}, "utility": None, "district_name": None,
         "flood": None, "lots_ready": True, "private": {"max_lots": 3},
         "county": "Burnet", "parcel": {}, "septic_rules": {}}
    build = lc.checklist(facts, R, {}, plan="build")
    split = lc.checklist(facts, R, {}, plan="split")
    assert not any("platting" in item[0].lower() for item in build)
    assert any("platting" in item[0].lower() for item in split)


def test_unknown_plan_falls_back_to_build():
    assert plans.get("nope")["label"] == "Build a home"
    assert not plans.valid("nope") and plans.valid("hold")


def test_value_tile_reads_millions_and_per_acre():
    import land_check as lc
    R = {"parcel": {"market_value": 10_003_270, "land_value": 10_003_270},
         "parcel_acres": 325.7}
    label, value, note = lc._tile_value({}, R, {})
    assert value == "$10.0M" and "$30.7k an acre" in note or \
        "$31k an acre" in note
    assert lc._tile_value({}, {"parcel": {}, "parcel_acres": 5}, {})[1] == "—"


def test_zone_plan_item_ranks_with_the_plan():
    items = [("Get a boundary survey", "", ""),
             ("Ask TCEQ whether a Contributing Zone Plan applies", "", "")]
    for pid in plans.PLANS:
        first = plans.order_checklist(items, pid)[0][0]
        assert first.startswith("Ask TCEQ"), pid


def _plan_app():
    import sys
    sys.path[:0] = ["src", "src/visualization"]
    import streamlit as st
    import land_check
    st.write("PLAN=" + land_check.plan_control())


def test_plan_picker_defaults_to_build_and_remembers_the_choice():
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_function(_plan_app, default_timeout=30).run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.markdown[0].value == "PLAN=build" or any(
        m.value == "PLAN=build" for m in at.markdown)
    at.query_params["plan"] = "split"
    at.session_state["_setting_lc_plan"] = "split"
    at.run()
    assert any(m.value == "PLAN=split" for m in at.markdown)
    # a cleared selection (None) keeps the saved plan, not the default
    at.session_state["lc_plan"] = None
    at.run()
    assert any(m.value == "PLAN=split" for m in at.markdown)
