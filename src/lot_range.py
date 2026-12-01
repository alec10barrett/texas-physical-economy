"""Low end of the homesite range: the lot an engineered (spray) septic
system needs, and the larger share of land lost to roads.

Pure Python. Values come from config/lots.yaml (septic_footprint, roads);
method in docs/METHODOLOGY_COSTS.md#lots.
"""

import math

SQFT_PER_ACRE = 43_560


def spray_area_sqft(cfg):
    """Largest spray area for a 3-bedroom home: most flow, lowest rate
    (30 TAC §285.33(d)(2)(E): area = daily flow / application rate)."""
    f = cfg["septic_footprint"]
    return f["wastewater_gpd"]["high"] / f["spray_rate_gal_sqft_day"]["low"]


def engineered_lot_acres(cfg, well_to_line_ft):
    """Smallest square lot that holds a private well and a square spray
    area: the well sits well_to_line_ft in from two lot lines, the spray
    area sits in the opposite corner, spray_to_property_line_ft in from the
    lines, and its nearest corner is spray_to_private_well_ft from the
    well. Side = line setbacks + spray side + well distance / sqrt(2)."""
    f = cfg["septic_footprint"]
    side_spray = math.sqrt(spray_area_sqft(cfg))
    side = ((well_to_line_ft or 0) + f["spray_to_property_line_ft"]["value"]
            + side_spray + f["spray_to_private_well_ft"]["value"]
            / math.sqrt(2))
    return side * side / SQFT_PER_ACRE


def needs_engineered(very_limited_share, threshold, edwards_recharge=False):
    """True / False, or None when the soils weren't checked (the range then
    covers an engineered system)."""
    if edwards_recharge:
        return True
    if very_limited_share is None:
        return None
    return very_limited_share >= threshold


def low_end_settings(cfg, engineered, well_to_line_ft, target_lot_acres):
    """(lot size to test, usable share of land) for the low-end count."""
    lot = target_lot_acres
    if engineered is not False:
        lot = max(lot, engineered_lot_acres(cfg, well_to_line_ft))
    usable = 1 - cfg["roads"]["share_of_land"]["high"]
    return lot, usable
