"""Default grades for cards nobody wrote an explicit grade for.

Every card of every tract was read by a person (see SUMMARY.md). Cards the
reviewer flagged have a hand-written grade and reason in grades.csv
(grade_basis = "reviewed"). All other cards get a grade from the rules
below (grade_basis = "default rule"). The defaults are deliberately
conservative: "correct" only when an independent source agreed with the
card's own claim; otherwise "plausible-unverified". A card is never graded
"correct" because it merely looks reasonable.

Grades: correct | plausible-unverified | wrong | misleading | overconfident
"""

IDENTITY = "COUNTY & PARCEL MATCH"

WRONG_CHECKS = {
    "census_county", "parcel_county_vs_census", "city_vs_census_place",
    "septic_good_but_soils_poor", "houston_zoning", "impossible_numbers",
    "junk_value", "usgs_elevation", "usgs_relief", "failed_lookup_vs_good",
    "verdict_counts", "verdict_vs_cards", "tile_vs_card_water",
    "tile_vs_card_road", "tile_vs_card_septic", "frontage_math",
    "lots_vs_acreage", "lots_vs_rule", "homesite_range_order",
    "soil_shares_sum", "flood_share_range", "steep_shares_order",
    "expect_grid", "expect_electric", "expect_gcd", "expect_aquifer",
    "expect_edwards", "expect_oil_gas", "expect_floodplain",
    "evaluation", "no_parcel_not_said",
}
MISLEADING_CHECKS = {
    "too_small_wording", "zero_percent_floodplain", "acreage_source_claim",
    "county_line", "verdict_vs_unknown", "city_sewer_vs_septic_cost",
    "quality_problem_on_public_water", "no_parcel_priced",
    "nearest_parcel_not_said", "driveway_vs_road",
    "existing_buildings_weak", "existing_buildings_missed",
    "good_card_with_doubt", "cost_total_vs_items", "cost_without_acreage",
}
OVERCONFIDENT_CHECKS = {"lots_with_unknown_water", "parcel_value_sanity",
                        "lots_without_acreage", "tiny_parcel_lots"}
SUPPORTING = {"expect_grid", "expect_electric", "expect_floodplain",
              "expect_oil_gas", "expect_edwards"}


def default_grade(rec, question, card, checks):
    fails = [c for c in checks if c["outcome"] in ("fail", "warn")]
    for group, grade in ((WRONG_CHECKS, "wrong"),
                         (MISLEADING_CHECKS, "misleading"),
                         (OVERCONFIDENT_CHECKS, "overconfident")):
        hit = [c for c in fails if c["check"] in group
               and (c["outcome"] == "fail" or group is not WRONG_CHECKS)]
        if hit:
            return grade, "automated check: " + "; ".join(
                f"{c['check']} ({c['detail']})" for c in hit)[:400]
    passed = [c for c in checks if c["outcome"] == "pass"]
    if question == IDENTITY:
        names = {c["check"] for c in passed}
        if {"census_county", "county_line"} <= names:
            return ("correct", "Census county matches the app's county and "
                    "parcel county; no other county within 500 m")
        if "census_county" in names:
            return ("correct", "Census county matches the app's county")
        return ("plausible-unverified",
                "Census lookup did not complete or no county returned")
    good = [c for c in passed if c["check"] in SUPPORTING]
    if good:
        return ("correct", "independent source agreed: "
                + "; ".join(c["detail"] for c in good)[:300])
    if question == "City rules and property taxes?":
        if any(c["check"] == "city_vs_census_place" for c in passed):
            etj = any(c["check"] == "etj_claim" for c in checks)
            if etj:
                return ("plausible-unverified",
                        "city limits agree with Census, but the ETJ "
                        "statement cannot be checked against any "
                        "independent boundary")
            return ("correct", "Census incorporated-place lookup agrees "
                    "(not inside a city / inside the named city)")
    if question == "Flood, slopes, pipelines?":
        if any(c["check"] == "usgs_elevation" for c in passed):
            return ("plausible-unverified",
                    "USGS elevation and relief agree with the terrain "
                    "numbers; flood zones and pipelines have no "
                    "independent source here")
    if question in ("VERDICT", "COST BOX"):
        return ("plausible-unverified",
                "no automated check failed; the number or rating rests on "
                "the cards and rate tables above, which are not "
                "independently verifiable")
    return ("plausible-unverified",
            "no independent source for this answer; no automated check "
            "failed and a reviewer found nothing wrong")
