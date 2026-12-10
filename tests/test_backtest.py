"""Core functions of the well-prediction back-test (tests/accuracy/backtest.py)
on a tiny synthetic well table, so they run offline and fast."""

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent / "accuracy"))
import backtest as bt  # noqa: E402


def make_wells():
    """Two counties, wells on a small grid. Depth is 100 in Hays and 300 in
    Gillespie; finish dates straddle a 2020-06-30 cutoff."""
    rows, rid = [], 0
    rng = np.random.default_rng(0)
    for county, lat0, depth in (("Hays", 30.0, 100), ("Gillespie", 30.5, 300)):
        for i in range(60):
            rid += 1
            after = i >= 50
            rows.append({
                "report_id": rid, "latitude": lat0 + rng.uniform(0, .02),
                "longitude": -98.0 + rng.uniform(0, .02), "county": county,
                "year": 2021 if after else 2010,
                "location_error": 0,
                "done": pd.Timestamp("2021-03-01" if after else "2010-05-01"),
                "total_depth_ft": depth + rng.integers(-10, 10),
                "static_level_ft": depth / 2.0, "artesian": False,
                "yield_gpm": 10.0, "water_supply_use": True,
                "plugged_within_48h": False, "company_name": "X"})
    w = pd.DataFrame(rows)
    w["year"] = w["year"].astype("Int64")
    return w


def test_split_is_strictly_leave_future_out():
    w = make_wells()
    w.loc[0, "location_error"] = 1          # untrusted location: in neither
    w.loc[1, "water_supply_use"] = False    # not water supply: in neither
    train, test = bt.split(w, "2020-06-30")
    assert train["done"].max() <= pd.Timestamp("2020-06-30")
    assert test["done"].min() > pd.Timestamp("2020-06-30")
    assert 1 not in set(train.report_id) | set(test.report_id)
    assert 2 not in set(train.report_id) | set(test.report_id)
    assert len(train) + len(test) == len(w) - 2
    assert train["latitude"].is_monotonic_increasing


def test_neighbors_and_medians_match_a_direct_computation():
    w = make_wells()
    train, _ = bt.split(w, "2020-06-30")
    lat, lon = 30.01, -97.99
    near = bt.neighbors(train, lat, lon)
    # direct great-circle check
    from groundwater_page import haversine_mi
    d = haversine_mi(lat, lon, train["latitude"].to_numpy(),
                     train["longitude"].to_numpy())
    expected = train[d <= bt.RADIUS_MI]
    assert set(near.report_id) == set(expected.report_id)
    f = bt.app_facts(near)
    assert f["reports"] == len(expected)
    assert f["depth"].median() == expected["total_depth_ft"].median()
    assert abs(f["depth"].median() - 100) < 12     # the Hays wells only


def test_sample_is_stratified_seeded_and_weighted():
    w = make_wells()
    _, pool = bt.split(w, "2020-06-30")
    a = bt.sample_test(pool, 12, seed=3)
    b = bt.sample_test(pool, 12, seed=3)
    assert list(a.report_id) == list(b.report_id)          # fixed seed
    assert set(a.region) == set(pool["county"].map(bt.region_of))
    # weights rebuild each region's pool size
    for r, g in a.groupby("region"):
        pool_n = (pool["county"].map(bt.region_of) == r).sum()
        assert g["weight"].sum() == pytest.approx(pool_n)


def test_regions():
    assert bt.region_of("Kerr") == "Hill Country"
    assert bt.region_of("Deaf Smith") == "Panhandle / High Plains"
    assert bt.region_of("Nowhereville") == bt.OTHER_REGION


def test_weighted_quantile_and_share():
    v = np.array([1., 2., 3., 4.])
    assert bt.wq(v, np.ones(4), .5) == 2.0
    assert bt.wq(v, np.array([1., 1., 1., 10.]), .5) == 4.0   # weight moves it
    assert bt.wshare(np.array([1, 0, 0, 1]), np.ones(4)) == .5
    assert np.isnan(bt.wq(np.array([]), np.array([]), .5))


def test_stats_depth_known_answer():
    act = np.array([100., 100., 100., 100.])
    pred = np.array([110., 160., 100., 90.])     # errors 10, 60, 0, 10
    d = {"act": act, "pred": pred, "state": np.full(4, 200.),
         "county": np.full(4, 130.), "w": np.ones(4),
         "p10": np.array([80., 80, 80, 80]), "p25": np.array([90., 90, 90, 90]),
         "p75": np.array([120., 120, 120, 120]),
         "p90": np.array([150., 150, 150, 150])}
    s = bt.stats(d, "ft")
    assert s["mae"] == 10.0
    assert s["within25ft"] == .75 and s["within50ft"] == .75
    assert s["within100ft"] == 1.0
    assert s["x80"] == 60.0
    assert s["mae_state"] == 100.0 and s["mae_county"] == 30.0
    assert s["skill_county"] == pytest.approx(1 - 10 / 30)
    # actual 100 is inside P25-P75 and P10-P90 for every row
    assert s["cover50"] == 1.0 and s["cover80"] == 1.0


def test_stats_yield_uses_ratios():
    d = {"act": np.array([10., 10., 10.]), "pred": np.array([20., 5., 40.]),
         "state": np.full(3, 10.), "county": np.full(3, 10.), "w": np.ones(3),
         "p10": np.full(3, np.nan), "p25": np.full(3, np.nan),
         "p75": np.full(3, np.nan), "p90": np.full(3, np.nan)}
    s = bt.stats(d, "gpm")
    assert s["within_factor2"] == pytest.approx(2 / 3)   # 2x and 0.5x, not 4x
    assert "cover50" not in s                            # no spread, no claim


def test_bootstrap_draws_resample_whole_counties():
    D = pd.DataFrame({"region": ["A"] * 6, "county": list("xxyyzz")})
    draws = bt.make_draws(D, 20, seed=1)
    assert len(draws) == 20
    for ix in draws:
        # a county enters in whole pairs: indices come in matched blocks
        assert len(ix) == 6
        assert all(list(ix).count(i) == list(ix).count(i ^ 1) for i in ix)


def test_evaluate_and_analyse_on_synthetic_data():
    w = make_wells()
    train, pool = bt.split(w, "2020-06-30")
    sample = bt.sample_test(pool, 20, seed=1)
    D = bt.evaluate_wells(train, sample)
    assert len(D) == len(sample)
    # Hays test wells are predicted ~100 ft, Gillespie ~300 ft
    hays = D[D["county"] == "Hays"]
    assert (hays["depth_pred"].between(85, 115)).all()
    assert (D[D["county"] == "Gillespie"]["depth_pred"].between(285, 315)).all()
    assert (D["depth_cnt"] >= 10).all()
    res = bt.analyse_measure(D, "depth", bt.make_draws(D, 60, 2), 30)
    assert res["estimate_shown"]["mae"]["value"] < 15
    # beats the statewide guess (200 ft) by a wide margin
    assert res["estimate_shown"]["skill_state"]["value"] > .8


def test_missing_values_are_not_scored():
    w = make_wells()
    w.loc[w["done"] > "2020-06-30", "yield_gpm"] = np.nan
    train, pool = bt.split(w, "2020-06-30")
    D = bt.evaluate_wells(train, bt.sample_test(pool, 20, seed=1))
    res = bt.analyse_measure(D, "yield", bt.make_draws(D, 10, 2), 5)
    assert res["all_with_neighbors"]["n"] == 0
