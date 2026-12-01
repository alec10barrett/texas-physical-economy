"""How much of Texas's groundwater-district rules the app covers.

Pure functions; src/profiling/build_gcd_coverage.py supplies the counts.
A district is "covered" when its rules are in the verified rules dataset
AND it has curated lot-yield parameters (what Land check needs to apply
district limits).
"""


def coverage_rows(districts, verified, params, wells, searches):
    """One row per district, most important uncovered first.

    districts: all district names; verified / params: names with verified
    rules / curated parameters; wells: {name: recent water-supply wells};
    searches: {name: Land check searches attributed to the district}.
    """
    rows = []
    for name in districts:
        rows.append({
            "district": name,
            "verified_rules": name in verified,
            "lot_yield_params": name in params,
            "covered": name in verified and name in params,
            "recent_supply_wells": int(wells.get(name, 0)),
            "searches": round(float(searches.get(name, 0)), 1),
        })
    rows.sort(key=lambda r: (r["covered"], -r["searches"],
                             -r["recent_supply_wells"], r["district"]))
    for rank, row in enumerate(r for r in rows if not r["covered"]):
        row["priority"] = rank + 1
    return rows


def coverage_summary(rows):
    total = len(rows)
    covered = [r for r in rows if r["covered"]]
    wells = sum(r["recent_supply_wells"] for r in rows)
    searches = sum(r["searches"] for r in rows)
    return {
        "districts": total,
        "covered": len(covered),
        "district_share": len(covered) / total if total else 0.0,
        "well_share": (sum(r["recent_supply_wells"] for r in covered) / wells
                       if wells else 0.0),
        "search_share": (sum(r["searches"] for r in covered) / searches
                         if searches else None),
    }


def searches_by_district(county_searches, county_district_wells):
    """Spread each county's searches over its districts in proportion to
    where the county's water wells are. county_district_wells:
    {county: {district: wells}}."""
    out = {}
    for county, n in county_searches.items():
        split = county_district_wells.get(county) or {}
        total = sum(split.values())
        for district, w in split.items():
            if total:
                out[district] = out.get(district, 0.0) + n * w / total
    return out
