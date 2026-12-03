"""Asking price: price per buildable acre and effective cost per homesite."""

import pytest

import asking_price as ap


@pytest.mark.parametrize("text,expected", [
    ("$1,250,000", 1_250_000), ("1.25M", 1_250_000), ("450k", 450_000),
    (450000, 450_000), ("  ", None), ("abc", None), (0, None), (-5, None),
    (None, None)])
def test_parse_price(text, expected):
    assert ap.parse_price(text) == expected


def test_effective_cost_is_price_over_homesites_plus_build_cost():
    # (asking + cost x homesites) / homesites == asking / homesites + cost
    fig = ap.compute(400_000, 20.0, 15.0, 4, 5, 40_000)
    lo, hi = fig["per_homesite"]
    assert lo == pytest.approx((400_000 + 40_000 * 5) / 5)    # 120,000
    assert hi == pytest.approx((400_000 + 40_000 * 4) / 4)    # 140,000
    assert fig["price_per_acre"] == pytest.approx(20_000)
    assert fig["price_per_buildable_acre"] == pytest.approx(400_000 / 15)
    assert fig["buildable_share"] == pytest.approx(0.75)
    assert fig["one_home"] == 440_000


def test_buildable_acres_show_what_price_per_acre_hides():
    flat = ap.compute(500_000, 10.0, 10.0, 5, 5, 30_000)
    floody = ap.compute(500_000, 10.0, 4.0, 2, 2, 30_000)
    assert flat["price_per_acre"] == floody["price_per_acre"]
    assert floody["price_per_buildable_acre"] > \
        flat["price_per_buildable_acre"]
    assert floody["per_homesite"][0] > flat["per_homesite"][0]


def test_no_price_or_no_homesite_or_existing_buildings():
    assert ap.compute(None, 10, 10, 2, 2, 30_000) is None
    none_fit = ap.compute(200_000, 1.0, 0.5, 0, 0, 30_000)
    assert none_fit["per_homesite"] is None and none_fit["one_home"] is None
    built = ap.compute(1_200_000, 5.1, 5.1, 1, 2, 40_000,
                       buildings_on_record=True)
    assert built["per_homesite"] is None and built["price_per_acre"]


def test_unknown_acres_keeps_the_homesite_figure():
    fig = ap.compute(300_000, None, None, 2, 3, 30_000)
    assert fig["price_per_acre"] is None
    assert fig["price_per_buildable_acre"] is None
    assert fig["per_homesite"] is not None


def test_batch_columns_and_csv_price_column():
    import batch_page
    import land_check
    import pandas as pd
    fig = ap.compute(400_000, 20.0, 15.0, 4, 5, 40_000)
    cols = land_check.price_columns(fig)
    assert cols["asking_price"] == 400_000
    assert cols["price_per_buildable_acre"] == round(400_000 / 15)
    assert cols["effective_cost_per_homesite_low"] == 120_000
    assert all(v is None for v in land_check.price_columns(None).values())
    df = pd.DataFrame({"label": ["A"], "lat": ["30.1"], "lon": ["-98.2"],
                       "Asking Price": ["$450,000"]})
    mapped = batch_page._columns(df)
    assert ap.parse_price(batch_page._get(df.iloc[0], mapped, "price")) == \
        450_000


def test_buildable_note_admits_an_unmapped_flood_layer():
    import land_check
    fig = ap.compute(400_000, 20.0, 20.0, 4, 5, 40_000)
    R = {"lots_ready": True, "private": {"max_lots": 5},
         "district_name": None, "district": True,
         "flood": {"mapped": False}, "constraints": {}, "terrain_error": False,
         "parcel_error": False}
    note = dict((l, n) for l, _, n in land_check.price_tiles(fig, R, "build"))
    assert "no FEMA flood map" in note["Price per buildable acre"]
    assert "nearly all" not in note["Price per buildable acre"]
    R["flood"] = {"mapped": True}
    note = dict((l, n) for l, _, n in land_check.price_tiles(fig, R, "build"))
    assert "nearly all of the tract is buildable" in note[
        "Price per buildable acre"]
