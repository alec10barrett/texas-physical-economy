"""Best building spot: largest flat, flood-free area, nearest a road."""

import numpy as np
import pytest

from costs import estimate as est
from costs.config import load_config
from costs.inputs import SiteInputs
from matching.homesite import best_homesite

CFG = load_config()
# a 100 x 100 grid of 10 m cells over ~0.009 deg square near 31N
BBOX = (-95.7, 31.8, -95.6895, 31.809)


def terrain(grid):
    return {"slope_grid": np.asarray(grid, dtype=np.float32), "bbox": BBOX,
            "cell_dx_m": 10.0, "cell_dy_m": 10.0}


def road_along_west_edge():
    return [("County Road 1", [[[-95.7005, 31.80], [-95.7005, 31.81]]])]


def test_flat_tract_spot_is_next_to_the_road():
    spot = best_homesite(terrain(np.full((100, 100), 2.0)), None,
                         road_along_west_edge(), 15, 0.25)
    assert spot["found"]
    assert spot["road_name"] == "County Road 1"
    # road is 0.0005 deg (~47 m) west of the grid; first cell center ~52 m
    assert spot["road_distance_ft"] == pytest.approx(171, abs=5)
    assert spot["area_acres"] == pytest.approx(100 * 100 * 100 / 4046.86)


def test_steep_near_road_pushes_spot_back():
    grid = np.full((100, 100), 2.0)
    grid[:, :40] = 40.0                          # steep strip by the road
    spot = best_homesite(terrain(grid), None, road_along_west_edge(), 15,
                         0.25)
    assert spot["found"]
    assert spot["road_distance_ft"] > 39 * 10 * 3.28


def test_floodplain_is_excluded():
    grid = np.full((100, 100), 2.0)
    # flood polygon covering the whole west half
    flood = [[[[-95.701, 31.799], [-95.69475, 31.799], [-95.69475, 31.81],
               [-95.701, 31.81], [-95.701, 31.799]]]]
    spot = best_homesite(terrain(grid), flood, road_along_west_edge(), 15,
                         0.25)
    assert spot["found"]
    assert spot["lon"] > -95.69475


def test_no_flat_area_means_not_found():
    spot = best_homesite(terrain(np.full((100, 100), 40.0)), None,
                         road_along_west_edge(), 15, 0.25)
    assert spot["found"] is False


def test_no_slope_data():
    assert best_homesite(None, None, [], 15, 0.25) is None


def base(**kw):
    values = dict(acres=117.0, acres_source="parcel", well_reports=200,
                  depth_range=(150.0, 400.0), level_ft=80.0,
                  column_q25_ft=60.0, state_depth_range=(100.0, 500.0),
                  soils_checked=True, soils_very_limited=0.1,
                  road_checked=True, fronts_road=True, flood_checked=True,
                  flood_mapped=True, sfha_share=0.0, steep_share_15=0.3,
                  steep_share_30=0.0)
    values.update(kw)
    return SiteInputs(**values)


def items(result):
    return {i.key: i for i in result["items"]}


def test_spot_near_road_narrows_driveway_and_power():
    wide = items(est.estimate_homesite_costs(base(), CFG))
    near = items(est.estimate_homesite_costs(base(
        homesite_found=True, homesite_area_acres=40.0,
        homesite_road_ft=120.0, homesite_road_name="County Road 1"), CFG))
    assert near["driveway"].high < wide["driveway"].high / 5
    assert near["electric"].high < wide["electric"].high / 5
    assert "County Road 1" in near["driveway"].based_on
    assert "40.0-acre area" in near["driveway"].based_on


def test_flat_spot_means_basic_grading_even_on_a_steep_tract():
    by = items(est.estimate_homesite_costs(base(
        steep_share_15=0.5, homesite_found=True, homesite_area_acres=5.0,
        homesite_road_ft=300.0), CFG))
    assert by["slopes"].label == "Site grading"
    assert "5.0-acre area under 15% slope" in by["slopes"].based_on


def test_no_flat_spot_on_steep_tract_means_steep_work():
    by = items(est.estimate_homesite_costs(base(
        steep_share_15=0.6, homesite_found=False), CFG))
    assert by["slopes"].label == "Steep-site work"


def test_flood_free_spot_avoids_fill_and_insurance():
    result = est.estimate_homesite_costs(base(
        sfha_share=0.8, homesite_found=True, homesite_area_acres=3.0,
        homesite_road_ft=200.0), CFG)
    assert items(result)["flood"].label == "Flood: elevation certificate"
    assert not any(a.key == "flood_insurance" for a in result["annual"])


def test_headline_is_deterministic():
    a = est.estimate_homesite_costs(base(), CFG)
    b = est.estimate_homesite_costs(base(), CFG)
    assert (a["p10"], a["typical"], a["p90"]) == (b["p10"], b["typical"],
                                                  b["p90"])
