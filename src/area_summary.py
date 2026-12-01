"""County-level summary for the Land check "area" mode (a county was picked,
not a tract). Pure functions over the driller-report table; no Streamlit,
no parcel data.
"""

from costs.estimate import well_cost_range
from costs.inputs import SiteInputs

MIN_REPORTS = 10


def county_wells(wells, county):
    """Water-supply driller reports in a county, location-checked."""
    w = wells[(wells["county"].astype(str) == county)
              & wells["water_supply_use"]
              & (wells["location_error"] == 0)]
    return w


def county_summary(wells, county, state_depth_range=None,
                   min_reports=MIN_REPORTS):
    """Typical well figures for a county, or None if it has no reports."""
    w = county_wells(wells, county)
    if w.empty:
        return None
    levels = w.loc[~w["artesian"], "static_level_ft"].dropna()
    depths = w["total_depth_ft"].dropna()
    yields = w["yield_gpm"].dropna()
    both = w.dropna(subset=["total_depth_ft", "static_level_ft"])
    both = both[~both["artesian"]]
    column = both["total_depth_ft"] - both["static_level_ft"]
    column = column[column >= 0]
    enough = len(depths) >= min_reports
    summary = {
        "county": county,
        "reports": int(len(w)),
        "center": (float(w["latitude"].median()),
                   float(w["longitude"].median())),
        "depth_ft": float(depths.median()) if enough else None,
        "depth_range": ((float(depths.quantile(.25)),
                         float(depths.quantile(.75))) if enough else None),
        "level_ft": (float(levels.median())
                     if len(levels) >= min_reports else None),
        "yield_gpm": (float(yields.median())
                      if len(yields) >= min_reports else None),
        "column_q25_ft": (float(column.quantile(.25))
                          if len(column) >= min_reports else None),
        "dry_rate": (float(w["plugged_within_48h"].mean())
                     if len(w) >= min_reports else None),
        "years": (int(w["year"].min()), int(w["year"].max())),
    }
    summary["well_cost"] = None
    if summary["depth_range"]:
        summary["well_cost"] = well_cost_range(SiteInputs(
            well_reports=len(depths), depth_range=summary["depth_range"],
            level_ft=summary["level_ft"],
            column_q25_ft=summary["column_q25_ft"],
            state_depth_range=state_depth_range))
    return summary


def county_level_change(change, county, span_years, min_wells=3):
    """Monitored-well change for one county in the shape
    water_context.water_level_trend expects, or None. span_years: years
    between the two measurement periods' midpoints."""
    part = change[change["county"].astype(str) == county]["change_ft"]
    if len(part) < min_wells:
        return None
    median = float(part.median())
    return {"wells": int(len(part)), "median_change_ft": median,
            "rate_ft_per_year": median / span_years,
            "declined_share": float((part > 0).mean()),
            "search_mi": None}
