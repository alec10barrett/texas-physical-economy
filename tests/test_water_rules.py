"""Water-card rules: yield, percentile wording, small samples, lab-sample
wording, aquifer matching (src/water_rules.py) and the shared quality
finding (site_report.quality_finding)."""

import pandas as pd
import pytest

import water_rules as wr


def test_config_validates_and_every_entry_is_sourced():
    cfg = wr.load_config()
    for group in cfg.values():
        for entry in group.values():
            assert entry["source_url"] and entry["based_on"]


def test_config_rejects_missing_source(tmp_path):
    bad = tmp_path / "water.yaml"
    bad.write_text("yield:\n  household_need_gpm:\n    low: 5\n    high: 10\n"
                   "    kind: rule\n    based_on: x\n")
    with pytest.raises(wr.WaterConfigError):
        wr.load_config(bad)


# --- yield (#1)

def test_low_yield_warns_below_household_need():
    text = wr.yield_shortfall(3.0)
    assert text and "storage tank" in text and "5–10" in text


def test_enough_yield_no_warning():
    assert wr.yield_shortfall(5.0) is None
    assert wr.yield_shortfall(None) is None


@pytest.mark.parametrize("key,p,expected", [
    ("pct_yield", 0.03, "Yield: lower than 97% of Texas water-supply wells"),
    ("pct_yield", 0.80, "Yield: higher than 80% of Texas water-supply wells"),
    ("pct_level", 0.05,
     "Depth to water: shallower than 95% of Texas water-supply wells"),
    ("pct_depth", 0.5, "Well depth: deeper than 50% of Texas water-supply "
                       "wells"),
])
def test_percentile_low_reads_as_low(key, p, expected):
    assert wr.percentile_sentence(key, p) == expected


# --- small samples (#6)

def test_small_sample_threshold():
    assert wr.is_small(12) and not wr.is_small(20)
    assert "Limited data" in wr.small_sample_note(12)
    assert wr.small_sample_note(40) is None


def test_wilson_interval_zero_of_twelve():
    lo, hi = wr.wilson_interval(0, 12)
    assert lo == 0 and 0.15 < hi < 0.22
    assert wr.dry_hole_text(0, 12) == "0 of 12 (0%; likely 0–18%)"


def test_wilson_interval_narrows_with_n():
    small = wr.wilson_interval(2, 20)
    large = wr.wilson_interval(20, 200)
    assert (large[1] - large[0]) < (small[1] - small[0])


# --- lab samples (#2)

@pytest.mark.parametrize("n,above,call", [
    (3, 1, "limited"),    # too few wells to say anything
    (8, 2, "some"),       # 25%: test for it, not "often"
    (8, 5, "some"),       # over half, but too few wells for "often"
    (12, 6, "often"),     # half of 12
    (12, 1, "ok"),
])
def test_quality_call_scales_with_sample(n, above, call):
    assert wr.quality_call(n, above) == call


def test_sample_phrase_names_n_years_and_aquifer():
    text = wr.sample_phrase({"n": 8, "above": 2, "first_year": 1999,
                             "last_year": 2023, "aquifers": ["Trinity"]})
    assert text == "2 of 8 sampled wells (Trinity; samples 1999–2023)"


# --- aquifer match (#3)

FALLS_DEPTHS = [55, 60, 65, 65, 65, 70, 80, 90, 100, 100, 65, 60]
FALLS_GWDB = [("Brazos River Alluvium", 43), ("Brazos River Alluvium", 62),
              ("Brazos River Alluvium", 60), ("Trinity", 3651),
              ("Trinity", 3905), ("Carrizo-Wilcox", 400),
              ("Carrizo-Wilcox", 360), ("Other", 80)]


def test_match_picks_aquifer_at_local_depth():
    match = wr.match_aquifers(FALLS_DEPTHS, FALLS_GWDB)
    assert match["aquifers"] == ["Brazos River Alluvium"]
    lo, hi = match["window"]
    assert lo < 43 and 100 < hi < 360


def test_match_ignores_other_and_unassigned():
    match = wr.match_aquifers(FALLS_DEPTHS, [("Other", 60), ("Other", 70),
                                             ("Unassigned", 65)])
    assert match["aquifers"] == []


def test_match_needs_enough_driller_depths():
    match = wr.match_aquifers([60, 70], FALLS_GWDB)
    assert match["aquifers"] == [] and match["window"] is None


def test_match_keeps_two_aquifers_when_both_common():
    gwdb = [("Trinity", 300)] * 3 + [("Edwards-Trinity", 320)] * 2
    match = wr.match_aquifers([250, 280, 300, 320, 350], gwdb)
    assert match["aquifers"] == ["Trinity", "Edwards-Trinity"]


# --- the shared quality finding (card, verdict, checklist)

def _table(rows):
    out = []
    for name, n, above, first, last, aquifers in rows:
        out.append({"Constituent": name, "Limit": "10 µg/L",
                    "_share": above / n, "_n": n, "_above": above,
                    "_first": first, "_last": last, "_aquifers": aquifers})
    return pd.DataFrame(out)


def _facts(table, other=None, aquifers=("Brazos River Alluvium",)):
    return {"quality": {"table": table, "search_mi": 10,
                        "aquifers": list(aquifers),
                        "other": other if other is not None
                        else pd.DataFrame()}}


def test_falls_case_deep_arsenic_is_context_not_a_call():
    import site_report
    table = _table([("Arsenic", 3, 0, 2016, 2020,
                     ["Brazos River Alluvium"])])
    other = _table([("Arsenic", 5, 2, 1999, 2023,
                     ["Trinity", "Carrizo-Wilcox"])])
    f = site_report.quality_finding(_facts(table, other))
    assert f["level"] == "limited" and f["status"] == "unknown"
    assert "Limited data" in f["headline"]
    assert "Plan on treatment" not in f["headline"]
    assert f["todo"] is None
    assert any("Other aquifers nearby" in d for d in f["details"] if d)


def test_two_of_eight_says_test_not_often():
    import site_report
    table = _table([("Arsenic", 8, 2, 1999, 2023, ["Trinity"])])
    f = site_report.quality_finding(_facts(table, aquifers=["Trinity"]))
    assert f["level"] == "some" and f["status"] == "check"
    assert "often" not in f["todo"][1]
    assert "2 of 8 sampled wells (Trinity; samples 1999–2023)" in \
        f["details"][0]


def test_often_needs_many_wells():
    import site_report
    table = _table([("Arsenic", 12, 7, 2001, 2022, ["Ogallala"])])
    f = site_report.quality_finding(_facts(table, aquifers=["Ogallala"]))
    assert f["level"] == "often" and "Plan on treatment" in f["headline"]
    assert f["todo"][1].startswith("Nearby wells often exceed")


def test_no_samples_in_matched_aquifer_says_so():
    import site_report
    f = site_report.quality_finding(_facts(pd.DataFrame()))
    assert f["status"] == "unknown"
    assert "Brazos River Alluvium" in f["headline"]


def test_county_trend_has_no_radius():
    """The area overview groups monitored wells by county (search_mi None)."""
    import area_summary
    import water_context
    change = pd.DataFrame({"county": ["Falls"] * 4,
                           "change_ft": [12.0, 15.0, 9.0, 20.0]})
    trend = water_context.water_level_trend(
        area_summary.county_level_change(change, "Falls", 15))
    assert "in the county" in trend["detail"]


def test_headline_names_stray_exceedances_instead_of_saying_all_under():
    import site_report
    table = _table([("Arsenic", 60, 1, 2001, 2022, ["Trinity"])])
    f = site_report.quality_finding(_facts(table, aquifers=["Trinity"]))
    assert f["status"] == "good"
    assert "mostly under" in f["headline"]
    assert "1 of 60" in f["headline"] and "arsenic" in f["headline"].lower()


def test_headline_says_under_when_no_sample_exceeds():
    import site_report
    table = _table([("Arsenic", 60, 0, 2001, 2022, ["Trinity"])])
    f = site_report.quality_finding(_facts(table, aquifers=["Trinity"]))
    assert f["headline"] == ("Nearby lab samples were under the "
                             "drinking-water limits.")
