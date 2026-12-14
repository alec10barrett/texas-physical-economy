"""Cost to make it buildable: pure logic tests (no network, no Streamlit)."""

import copy
import math

import pytest

from costs import estimate as est
from costs.config import CostConfigError, load_config, validate
from costs.inputs import SiteInputs, inputs_from_results

CFG = load_config()


def site(**kw):
    base = dict(acres=5.0, acres_source="parcel", well_reports=200,
                depth_range=(150.0, 400.0), level_ft=80.0,
                column_q25_ft=60.0, state_depth_range=(100.0, 500.0),
                soils_checked=True, soils_very_limited=0.1,
                electric_providers=["PEDERNALES ELECTRIC COOP"],
                electric_checked=True, road_checked=True, fronts_road=True,
                flood_checked=True, flood_mapped=True, sfha_share=0.0,
                steep_share_15=0.05)
    base.update(kw)
    return SiteInputs(**base)


def items(result):
    return {i.key: i for i in result["items"]}


# ---- electric: the cost line and the Power card tell the same story

def test_line_extension_is_listed_not_priced_and_card_agrees():
    import buyer_checks
    result = est.estimate_homesite_costs(site())
    line = items(result)["electric"]
    assert line.label == "Electric: line from the road"
    assert "not priced here" in line.based_on
    assert any(t.startswith("Power line extension:")
               for t in result["not_priced"])
    card = buyer_checks.utilities_answer(
        {"electric": [{"name": "PEDERNALES ELECTRIC COOP",
                       "type": "cooperative", "source": "puc"}]},
        lambda q, s, h, d, sources=None: {"details": d})
    text = " ".join(card["details"])
    assert "thousands" not in text      # no unpriced figure that the
    assert "not priced" in text         # cost line contradicts


# ---- existing buildings: from the appraisal roll's improvement value

def test_parcel_summary_keeps_land_and_improvement_values():
    from matching.parcels import summarize
    p = summarize({"LAND_VALUE": "687360", "IMP_VALUE": "545298",
                   "MKT_VALUE": "1232658", "YEAR_BUILT": "2024",
                   "OWNER_NAME": "JANE DOE", "MAIL_ADDR": "1 MAIN ST"})
    assert p["land_value"] == 687360 and p["improvement_value"] == 545298
    assert "JANE" not in str(p) and "MAIN" not in str(p)


def test_material_improvement_value_flags_existing_buildings():
    result = est.estimate_homesite_costs(
        site(improvement_value=545298.0, year_built=2024))
    note = result["existing_buildings"]
    assert note.startswith("Looks like this tract already has buildings:")
    assert "$545k, built 2024" in note and "new home" in note
    assert est.estimate_homesite_costs(
        site(improvement_value=8000.0))["existing_buildings"] is None
    # Market value alone never implies buildings.
    assert est.estimate_homesite_costs(site())["existing_buildings"] is None


def test_city_card_splits_land_and_improvement_value():
    import buyer_checks
    card = buyer_checks.city_tax_answer(
        {"city": {}}, {"appraisal_district": "BURNET APPRAISAL DISTRICT",
                       "market_value": 1232658.0, "land_value": 687360.0,
                       "improvement_value": 545298.0, "year_built": 2024,
                       "tax_year": "2026"},
        lambda q, s, h, d, sources=None: {"details": d})
    assert ("values the tract at $1,232,658 for tax year 2026 (land "
            "$687,360; buildings and other improvements $545,298, built "
            "2024)") in \
        " ".join(card["details"])


# ---- config: every default sourced, no silent numbers

def test_config_every_entry_has_source_and_basis():
    validate(CFG)  # raises on any missing field


def test_config_missing_source_is_rejected():
    bad = copy.deepcopy(CFG)
    del bad["septic"]["conventional"]["source_url"]
    with pytest.raises(CostConfigError, match="septic.conventional"):
        validate(bad)


def test_config_low_above_high_is_rejected():
    bad = copy.deepcopy(CFG)
    bad["water"]["drill_per_ft"]["low"] = 999
    with pytest.raises(CostConfigError, match="low > high"):
        validate(bad)


# ---- rule 5: never price a well shallower than local water

def test_real_county_shallow_wells_are_floored_at_water_level():
    # Real County pattern: shallow valley wells pull the 25th percentile
    # far above the water level found at most sites.
    inputs = site(depth_range=(69.0, 630.0), level_ft=260.0,
                  column_q25_ft=40.0)
    low_ft, high_ft, _, note = est.well_depth_range(inputs, CFG)
    assert low_ft == 300.0
    assert high_ft == 630.0
    assert "260 ft" in note
    low, _ = est.well_cost_range(inputs, CFG)
    assert low > 300 * 33  # at least 300 ft of drilling + casing


def test_floor_never_lowers_the_high_end():
    inputs = site(depth_range=(50.0, 120.0), level_ft=200.0,
                  column_q25_ft=50.0)
    low_ft, high_ft, _, _ = est.well_depth_range(inputs, CFG)
    assert low_ft == high_ft == 250.0


@pytest.mark.parametrize("reports,expected", [(200, "High"), (15, "Medium"),
                                              (3, "Low")])
def test_well_confidence_follows_sample_size(reports, expected):
    _, _, confidence, _ = est.well_depth_range(site(well_reports=reports),
                                               CFG)
    assert confidence == expected


def test_thin_data_uses_statewide_depths():
    low_ft, high_ft, confidence, note = est.well_depth_range(
        site(well_reports=3, level_ft=None), CFG)
    assert (low_ft, high_ft) == (100.0, 500.0)
    assert confidence == "Low" and "statewide" in note


def test_utility_area_prices_a_connection():
    item = items(est.estimate_homesite_costs(
        site(water_utility="CITY OF GEORGETOWN"), CFG))["water"]
    assert item.label == "Water: utility connection"
    assert item.confidence == "Low"


# ---- rule 4: missing data lowers confidence, never $0 or invented acres

def test_unknown_acreage_is_not_invented():
    result = est.estimate_homesite_costs(
        site(acres=None, acres_source=None), CFG)
    by = items(result)
    assert by["survey"].confidence == "Low"
    assert by["driveway"].confidence == "Low"
    assert "Tract size unknown" in by["survey"].based_on
    assert "tract size unknown" in by["driveway"].based_on


def test_every_item_is_a_positive_finite_range_even_with_nothing_known():
    empty = SiteInputs(state_depth_range=(100.0, 500.0))
    result = est.estimate_homesite_costs(empty, CFG)
    for item in result["items"] + result["annual"]:
        assert 0 < item.low <= item.high and math.isfinite(item.high), item
        assert item.confidence in ("High", "Medium", "Low")
        assert item.based_on and item.sources
    assert result["confidence"] == "Low"


def test_unchecked_soils_span_both_systems():
    item = items(est.estimate_homesite_costs(
        site(soils_checked=False, soils_very_limited=None), CFG))["septic"]
    assert item.low == CFG["septic"]["conventional"]["low"]
    assert item.high == CFG["septic"]["engineered"]["high"]
    assert item.confidence == "Low"


def test_edwards_recharge_requires_engineered_septic():
    item = items(est.estimate_homesite_costs(
        site(edwards_recharge=True), CFG))["septic"]
    assert "engineered" in item.label


def test_poor_soils_price_engineered_and_maintenance_contract():
    result = est.estimate_homesite_costs(site(soils_very_limited=0.9), CFG)
    assert "engineered" in items(result)["septic"].label
    assert result["annual"][0].key == "septic_maintenance"
    assert result["annual"][0].low == CFG["annual"]["aerobic_contract"]["low"]


def test_unchecked_flood_is_low_confidence_not_zero():
    item = items(est.estimate_homesite_costs(
        site(flood_checked=False, flood_mapped=None, sfha_share=None),
        CFG))["flood"]
    assert item.confidence == "Low" and item.low > 0


def test_no_floodplain_means_no_flood_item():
    assert "flood" not in items(est.estimate_homesite_costs(site(), CFG))


def test_mostly_floodplain_adds_fill_and_insurance():
    result = est.estimate_homesite_costs(site(sfha_share=0.9), CFG)
    assert items(result)["flood"].label == "Flood: build above flood level"
    assert any(a.key == "flood_insurance" for a in result["annual"])


def test_slopes_not_analyzed_spans_grading_to_steep_work():
    item = items(est.estimate_homesite_costs(
        site(steep_share_15=None), CFG))["slopes"]
    assert item.confidence == "Low"
    assert item.high == CFG["slopes"]["steep_site_work"]["high"]


def test_no_mapped_road_isnt_priced_from_the_gap():
    """A road missing from TxDOT's map says nothing about real access: the
    driveway and power line use the typical range at Low confidence, and the
    box says what isn't priced."""
    near = est.estimate_homesite_costs(site(nearest_road_ft=800.0), CFG)
    far = est.estimate_homesite_costs(
        site(fronts_road=False, nearest_road_ft=8000.0), CFG)
    typical = CFG["driveway"]["unknown_length_ft"]
    per = CFG["driveway"]["per_ft"]
    drive = items(far)["driveway"]
    assert drive.confidence == "Low"
    assert drive.low == pytest.approx(typical["low"] * per["low"])
    assert drive.high == pytest.approx(typical["high"] * per["high"])
    assert any("legal access" in t for t in far["not_priced"])
    assert not any("legal access" in t for t in near["not_priced"])


def test_tract_without_building_spot_isnt_priced_to_the_far_side():
    big = site(acres=2213.0, homesite_found=False)
    drive = items(est.estimate_homesite_costs(big, CFG))["driveway"]
    cap = CFG["driveway"]["unknown_length_ft"]["high"]
    assert drive.high <= cap * CFG["driveway"]["per_ft"]["high"] + 1e-6


def test_contingency_and_total():
    result = est.estimate_homesite_costs(site(), CFG)
    by = items(result)
    others = [i for i in result["items"] if i.key != "contingency"]
    share = CFG["contingency"]["share"]
    assert by["contingency"].low == pytest.approx(
        sum(i.low for i in others) * share["low"])
    assert result["bounds"][0] == pytest.approx(
        sum(i.low for i in result["items"]))
    assert result["p10"] < result["typical"] < result["p90"]
    assert result["bounds"][0] < result["p10"]
    assert result["p90"] < result["bounds"][1]
    assert result["confidence"] == est.lowest(*(i.confidence
                                                for i in others))


# ---- adapter: takes existing results, invents nothing

def test_inputs_from_results_maps_existing_facts():
    facts = {"depth_reports": 50, "depth_range": (100.0, 300.0),
             "level_ft": 60.0, "column_q25_ft": 30.0,
             "state_depth_range": (90.0, 400.0),
             "regulation": {"systems": []}}
    R = {"parcel_acres": None, "inputs": {"acres": None}, "utility": {},
         "soils": {"summary": {"Very limited": 0.7}},
         "flood": {"mapped": True, "sfha_share": 0.2},
         "terrain": None, "edwards_shares": {}}
    checks = {"road": {"fronts_road": False, "nearest_m": 100.0},
              "electric": [{"name": "BLUEBONNET ELECTRIC COOP"}],
              "city": {"error": "timed out"}}
    inputs = inputs_from_results(facts, R, checks)
    assert inputs.acres is None and inputs.acres_source is None
    assert inputs.soils_very_limited == 0.7
    assert inputs.nearest_road_ft == pytest.approx(328.1)
    assert inputs.inside_city is None
    assert inputs.steep_share_15 is None
    assert inputs.electric_checked


@pytest.mark.parametrize("value,text", [(750, "$750"), (1500, "$1.5k"),
                                        (2000, "$2k"), (24300, "$24k")])
def test_format_money(value, text):
    assert est.format_money(value) == text


@pytest.mark.parametrize("shares,kind", [
    ({10: 0.7, 15: 0.46, 30: 0.01}, "steep"),       # Burnet
    ({10: 0.24, 15: 0.0, 30: 0.0}, "gentle"),       # Georgetown
    ({10: 0.9, 15: 0.8, 30: 0.2}, "very_steep"),
    (None, None)])
def test_slope_class_is_shared(shares, kind):
    assert est.slope_class(shares, CFG) == kind


def test_steep_tract_prices_steep_work_and_tiny_share_reads_well():
    steep = items(est.estimate_homesite_costs(
        site(steep_share_15=0.46, steep_share_30=0.01), CFG))["slopes"]
    assert steep.label == "Steep-site work"
    flat = items(est.estimate_homesite_costs(
        site(steep_share_15=0.001, steep_share_30=0.0), CFG))["slopes"]
    assert "less than 1%" in flat.based_on


def test_public_methodology_has_no_file_paths():
    from costs.config import assumptions_table, public_method_text, ROOT
    rows = assumptions_table(CFG)
    assert len(rows) >= 25
    for row in rows:
        assert "yaml" not in row["Source"] and "docs/" not in row["Source"]
        assert row["Value"] and row["Assumption"]
    text = public_method_text((ROOT / "docs/METHODOLOGY_COSTS.md").read_text())
    for banned in ("yaml", "src/", "`", "{#"):
        assert banned not in text


def test_wording_helpers():
    assert est.nice_name("NORWOOD WSC") == "Norwood WSC"
    assert est.nice_name("CITY OF GEORGETOWN") == "City of Georgetown"
    assert est.ft_range(50, 50.2) == "50 ft"
    assert est.ft_range(114, 148) == "114–148 ft"
    assert est._steeper_note(0) == "no part of the tract is steeper"


def test_method_doc_has_every_anchor_the_config_cites():
    import re
    from costs.config import ROOT
    doc = (ROOT / "docs/METHODOLOGY_COSTS.md").read_text()
    anchors = set(re.findall(r"\{#([a-z-]+)\}", doc))
    cited = {entry["source_url"].split("#", 1)[1]
             for group in CFG.values() if isinstance(group, dict)
             for entry in group.values()
             if isinstance(entry, dict) and "#" in entry.get("source_url", "")
             and not entry["source_url"].startswith("http")}
    assert cited <= anchors, cited - anchors


def test_city_card_says_so_when_the_whole_value_is_land():
    import buyer_checks
    card = buyer_checks.city_tax_answer(
        {"city": {}}, {"appraisal_district": "BURNET APPRAISAL DISTRICT",
                       "market_value": 1027874.0, "land_value": 1027874.0,
                       "tax_year": "2026"},
        lambda q, s, h, d, sources=None: {"details": d})
    text = " ".join(card["details"])
    assert ("Burnet Appraisal District values the tract at $1,027,874 for "
            "tax year 2026 (all land; no buildings or other improvements "
            "recorded).") in text
