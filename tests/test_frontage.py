"""Lots along existing road frontage."""

import pytest

import land_check
from costs.config import ROOT, load_config, validate
from matching.frontage import frontage_ft, lots_by_frontage

# ~100 m x 100 m square lot near 31N
RING = [[-95.700, 31.800], [-95.69895, 31.800], [-95.69895, 31.8009],
        [-95.700, 31.8009], [-95.700, 31.800]]


def test_road_along_one_side_counts_that_side():
    road = [("County Road 1", [[[-95.7001, 31.79], [-95.7001, 31.81]]])]
    f = frontage_ft([RING], road, 30)
    # west side ~100 m = ~328 ft, plus a little of the corners within 30 m
    assert 300 < f["total_ft"] < 600
    assert set(f["by_road"]) == {"County Road 1"}


def test_far_road_gives_no_frontage():
    road = [("Far Rd", [[[-95.72, 31.79], [-95.72, 31.81]]])]
    assert frontage_ft([RING], road, 30)["total_ft"] == 0


def test_no_outline():
    assert frontage_ft(None, [], 30) is None


def test_big_lots_need_more_frontage():
    from matching.frontage import min_frontage_for_area
    # 1.5 acres, at most 3 times as deep as wide: about 148 ft
    assert round(min_frontage_for_area(1.5, 3)) == 148
    assert min_frontage_for_area(0.1, 3) < 50   # town lots: the 50 ft rule wins


def test_lots_by_frontage():
    assert lots_by_frontage(1000, (50, 170)) == (5, 20)
    assert lots_by_frontage(40, (50, 170)) == (0, 0)


def test_card_line_and_opportunity():
    R = {"lots_ready": True, "parcel_acres": 117.0,
         "inputs": {"acres": 117.0}, "buildable": 117.0,
         "district_name": None, "district": None, "utility": {},
         "private": {"max_lots": 81, "lot_acres": 1.0, "binding_text": "x",
                     "binding_cite": ""},
         "public": {"max_lots": 81, "lot_acres": 1.0},
         "frontage": {"total_ft": 1000.0, "lots_fewest": 5, "lots_most": 20,
                      "per_lot_ft": (50, 170), "by_road": {}}}
    card = land_check.lots_answer(R)
    assert any("1,000 ft of road frontage fits 5–20 lots" in d
               for d in card["details"])
    assert "about 20 along existing road frontage" in card["opportunity"]


def test_lots_config_valid_and_cited_sections_exist():
    import re
    cfg = validate(load_config(ROOT / "config/lots.yaml"))
    doc = (ROOT / "docs/METHODOLOGY_COSTS.md").read_text()
    anchors = set(re.findall(r"\{#([a-z-]+)\}", doc))
    for entry in cfg["frontage"].values():
        url = entry["source_url"]
        if not url.startswith("http"):
            assert url.split("#")[1] in anchors


def test_frontage_not_the_limit_wording():
    f = {"total_ft": 1253.0, "lots_fewest": 7, "lots_most": 25,
         "per_lot_ft": (50, 170), "by_road": {}}
    assert land_check.frontage_line(f, 2).endswith(
        "so frontage isn't the limit here.")
    assert land_check.frontage_line(f, 81).endswith("vary).")
