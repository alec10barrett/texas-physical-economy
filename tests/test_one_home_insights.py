"""One-home house-site screening and water-path comparisons."""

import land_check
import feasibility_page
from costs import SiteInputs, estimate_homesite_costs


RINGS = [[[-98.27, 30.76], [-98.269, 30.76], [-98.269, 30.761],
          [-98.27, 30.76]]]


def tract(**overrides):
    result = {
        "parcel": {"rings": RINGS},
        "parcel_error": False,
        "terrain": {"steep_share": {15: 0.1}},
        "terrain_error": False,
        "homesite": {"found": True, "area_acres": 2.1,
                     "road_distance_ft": 220, "road_name": "County Road 1"},
        "flood": {"mapped": True, "flood_rings": []},
        "constraints": {"crossing": [], "error": False},
        "soils": {"summary": {"Not limited": 0.5}},
        "soils_error": False,
        "utility": {},
        "parcel_acres": 5.0,
        "inputs": {"acres": 5.0},
    }
    result.update(overrides)
    return result


def test_candidate_house_area_is_not_presented_as_build_approval():
    screen = land_check.homesite_screen(
        tract(constraints={"crossing": [{}], "error": False}),
        {"road": {"fronts_road": True}})
    details = " ".join(screen["details"])
    assert screen["status"] == "candidate"
    assert "not a build approval" in screen["headline"]
    assert "straight line" in details
    assert "recorded easements are not subtracted" in details
    assert "licensed site evaluator" in details


def test_unmapped_or_failed_flood_data_downgrades_candidate():
    for flood in ({"mapped": False}, {"error": "unavailable"}):
        screen = land_check.homesite_screen(
            tract(flood=flood), {"road": {"fronts_road": True}})
        assert screen["status"] == "partial"
        assert "flood screening is incomplete" in screen["headline"]


def test_missing_outline_or_terrain_stays_unknown():
    missing_parcel = land_check.homesite_screen(
        tract(parcel=None), {})
    assert missing_parcel["status"] == "unknown"
    missing_terrain = land_check.homesite_screen(
        tract(terrain=None, homesite=None), {})
    assert missing_terrain["status"] == "unknown"


def test_no_candidate_is_not_a_claim_that_the_tract_is_unbuildable():
    screen = land_check.homesite_screen(
        tract(homesite={"found": False, "area_acres": 0.1}), {})
    assert screen["status"] == "not_found"
    assert "does not prove the tract is unbuildable" in screen["headline"]


def test_map_marks_the_approximate_point_with_a_nonapproval_tooltip(monkeypatch):
    figures = []
    monkeypatch.setattr(
        feasibility_page.st, "plotly_chart",
        lambda figure, **kwargs: figures.append(figure))
    feasibility_page._outline_map(
        None, 30.0, -98.0, {"mapped": True}, {},
        homesite={"found": True, "lat": 30.01, "lon": -98.01})
    marker = next(trace for trace in figures[0].data
                  if trace.name == "Approximate house-site screen point")
    assert list(marker.lat) == [30.01]
    assert "Not a build approval" in marker.hovertemplate


def test_public_water_path_is_mapped_but_still_requires_provider_confirmation():
    facts = {
        "depth_reports": 30,
        "state_depth_range": (100.0, 300.0),
        "regulation": {
            "systems": ["TEST WATER SYSTEM"],
            "service_area_layers": {"twdb_public_water": True,
                                    "puc_water_ccn": True},
        },
    }
    R = tract()
    base_cost = estimate_homesite_costs(
        SiteInputs(water_utility="TEST WATER SYSTEM",
                   state_depth_range=(100.0, 300.0)))
    paths = land_check.water_path_options(facts, R, {}, base_cost)
    assert paths["public_status"] == "mapped"
    assert paths["system"] == "TEST WATER SYSTEM"
    assert paths["public_cost"].label == "Water: utility connection"
    assert paths["well_cost"].label == "Water: private well"
    assert paths["well_reports"] == 30


def test_unmapped_public_service_area_does_not_get_a_zero_or_fake_quote():
    facts = {
        "depth_reports": 0,
        "regulation": {
            "systems": [],
            "service_area_layers": {"twdb_public_water": True,
                                    "puc_water_ccn": True},
        },
    }
    base_cost = estimate_homesite_costs(
        SiteInputs(state_depth_range=(100.0, 300.0)))
    paths = land_check.water_path_options(facts, tract(), {}, base_cost)
    assert paths["public_status"] == "not_mapped"
    assert paths["public_cost"] is None
    assert paths["well_cost"].label == "Water: private well"


def test_unavailable_service_area_data_is_distinguished_from_not_mapped():
    facts = {"depth_reports": 0, "regulation": {
        "systems": [], "service_area_layers": {
            "twdb_public_water": False, "puc_water_ccn": False}}}
    base_cost = estimate_homesite_costs(
        SiteInputs(state_depth_range=(100.0, 300.0)))
    paths = land_check.water_path_options(facts, tract(), {}, base_cost)
    assert paths["public_status"] == "not_checked"
    assert paths["public_cost"] is None
