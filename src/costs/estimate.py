"""Itemized cost range to make one homesite buildable.

Pure functions over SiteInputs and the validated config. Each item is a
range with a confidence and a "based on" note; missing facts widen the
range and lower confidence, never produce $0. See docs/COST_METHOD.md.
"""

import math
from dataclasses import asdict, dataclass, field

from costs.config import load_config

SQFT_PER_ACRE = 43_560
LEVELS = ["Low", "Medium", "High"]


@dataclass
class CostItem:
    key: str
    label: str
    low: float
    high: float
    confidence: str            # "High" | "Medium" | "Low"
    based_on: str
    sources: list = field(default_factory=list)

    def as_dict(self):
        return asdict(self)


def lowest(*levels):
    return min(levels, key=LEVELS.index)


def _rng(entry):
    return float(entry["low"]), float(entry["high"])


def _val(entry):
    return float(entry["value"])


def format_money(value):
    """$750, $1.5k, $24k: short, and never rounds $1,500 up to $2k."""
    if value < 1000:
        return f"${value:,.0f}"
    if value < 10_000:
        return f"${value / 1000:,.1f}k".replace(".0k", "k")
    return f"${value / 1000:,.0f}k"


SMALL_WORDS = {"of", "the", "and", "at"}


def nice_name(name):
    """'CITY OF GEORGETOWN' -> 'City of Georgetown'."""
    words = str(name).split()
    return " ".join(w.lower() if i and w.lower() in SMALL_WORDS
                    else w.capitalize() for i, w in enumerate(words))


# ---------------------------------------------------------
# WATER
# ---------------------------------------------------------

def well_depth_range(inputs, cfg=None):
    """(low_ft, high_ft, confidence, note) for a new well, or None if
    there is no depth data at all (not even statewide)."""
    cfg = cfg or load_config()
    conf = cfg["confidence"]
    n = inputs.well_reports
    if inputs.depth_range and n >= _val(conf["well_reports_medium"]):
        low, high = inputs.depth_range
        confidence = "High" if n >= _val(conf["well_reports_high"]) \
            else "Medium"
        note = f"{n:,} nearby driller reports"
    elif inputs.state_depth_range:
        low, high = inputs.state_depth_range
        confidence = "Low"
        note = (f"only {n} nearby driller reports, so statewide well "
                "depths are used")
    else:
        return None
    floor = None
    if inputs.level_ft is not None and inputs.column_q25_ft is not None:
        floor = inputs.level_ft + inputs.column_q25_ft
    elif inputs.level_ft is not None:
        floor = inputs.level_ft
    if floor is not None and low < floor:
        note += (f"; shallowest depth priced is {floor:,.0f} ft (water "
                 f"typically {inputs.level_ft:,.0f} ft down, plus a working "
                 "water column), not the shallow wells that skew the low "
                 "end")
        low = floor
    high = max(high, low)
    return low, high, confidence, note


def water_item(inputs, cfg, rates=None):
    w = cfg["water"]
    rates = rates or {}
    if inputs.water_utility:
        low, high = _rng(w["utility_connection"])
        return CostItem(
            "water", "Water: utility connection", low, high, "Low",
            f"{nice_name(inputs.water_utility)} serves this area. "
            + w["utility_connection"]["based_on"]
            + ". Ask the utility for its tariff.",
            [w["utility_connection"]["source_url"]])
    depth = well_depth_range(inputs, cfg)
    drill = rates.get("drill_per_ft") or _rng(w["drill_per_ft"])
    casing = rates.get("casing_per_ft") or _rng(w["casing_per_ft"])
    pump = rates.get("pump_and_tank") or _rng(w["pump_tank_electrical"])
    line = _rng(w["well_to_house_line"])
    sources = [w[k]["source_url"] for k in
               ("drill_per_ft", "casing_per_ft", "pump_tank_electrical",
                "well_to_house_line")]
    if depth is None:
        # Statewide depths always exist when facts come from collect(); an
        # empty input is a programming error, not a $0 well.
        raise ValueError("no local or statewide well depths to price a well")
    low_ft, high_ft, confidence, note = depth
    low = low_ft * (drill[0] + casing[0]) + pump[0] + line[0]
    high = high_ft * (drill[1] + casing[1]) + pump[1] + line[1]
    return CostItem(
        "water", "Water: private well", low, high, confidence,
        f"A {low_ft:,.0f}–{high_ft:,.0f} ft well ({note}) at "
        f"${drill[0] + casing[0]:,.0f}–{drill[1] + casing[1]:,.0f}/ft "
        "drilled and cased, plus pump, tank, hookup and line to the house.",
        sources)


def well_cost_range(inputs, cfg=None, rates=None):
    """(low, high) for the well alone; used by the Water details panel so it
    agrees with the cost card."""
    cfg = cfg or load_config()
    item = water_item(SiteInputsNoUtility(inputs), cfg, rates)
    return item.low, item.high


class SiteInputsNoUtility:
    """View of SiteInputs with the utility hidden (to price a well even
    where a utility serves)."""

    def __init__(self, inputs):
        self._inputs = inputs

    def __getattr__(self, name):
        if name == "water_utility":
            return None
        return getattr(self._inputs, name)


# ---------------------------------------------------------
# SEPTIC
# ---------------------------------------------------------

def septic_kind(inputs, cfg):
    """"engineered", "conventional" or None (unknown)."""
    if inputs.edwards_recharge:
        return "engineered"
    if inputs.soils_very_limited is None:
        return None
    threshold = _val(cfg["septic"]["very_limited_share"])
    return ("engineered" if inputs.soils_very_limited >= threshold
            else "conventional")


def septic_item(inputs, cfg):
    s = cfg["septic"]
    kind = septic_kind(inputs, cfg)
    city = (f" Inside {inputs.inside_city}'s city limits city sewer may be "
            "required instead; ask the city." if inputs.inside_city else "")
    if kind is None:
        low = s["conventional"]["low"]
        high = s["engineered"]["high"]
        return CostItem(
            "septic", "Septic system", low, high, "Low",
            "Soils weren't checked, so the range covers a conventional to "
            "an engineered system." + city,
            [s["conventional"]["source_url"], s["engineered"]["source_url"]])
    low, high = _rng(s[kind])
    if kind == "engineered":
        why = ("on the Edwards recharge zone (engineered plans required)"
               if inputs.edwards_recharge else
               f"{inputs.soils_very_limited:.0%} of the soil is rated very "
               "limited for drain fields")
    else:
        why = (f"{inputs.soils_very_limited:.0%} of the soil is rated very "
               "limited, below the engineered-system threshold")
    return CostItem(
        "septic", f"Septic: {kind} system", low, high,
        "Low" if inputs.inside_city else "Medium",
        f"{s[kind]['based_on']}; {why}. A site evaluator's soil test "
        "decides." + city, [s[kind]["source_url"]])


# ---------------------------------------------------------
# DRIVEWAY AND ELECTRIC (share the length estimate)
# ---------------------------------------------------------

def access_length_ft(inputs, cfg):
    """(low_ft, high_ft, confidence, note) from road frontage and tract
    size; generic range when either is unknown."""
    d = cfg["driveway"]
    side = (math.sqrt(inputs.acres * SQFT_PER_ACRE)
            if inputs.acres else None)
    if inputs.fronts_road is None or side is None:
        low, high = _rng(d["unknown_length_ft"])
        missing = []
        if side is None:
            missing.append("tract size unknown")
        if inputs.fronts_road is None:
            missing.append("road access not checked")
        return low, high, "Low", ", ".join(missing)
    minimum = _val(d["min_length_ft"])
    if inputs.fronts_road:
        return (min(minimum, side), max(min(minimum, side), side), "Medium",
                f"tract fronts a road; up to {side:,.0f} ft to the far side")
    nearest = inputs.nearest_road_ft
    if nearest is None:
        low, high = _rng(d["unknown_length_ft"])
        return low, high, "Low", "no road found within the search distance"
    return (nearest + minimum, nearest + side, "Medium",
            f"no frontage; nearest road about {nearest:,.0f} ft away")


def driveway_item(inputs, cfg):
    d = cfg["driveway"]
    low_ft, high_ft, confidence, note = access_length_ft(inputs, cfg)
    per = _rng(d["per_ft"])
    return CostItem(
        "driveway", "Driveway", low_ft * per[0], high_ft * per[1],
        confidence,
        f"{low_ft:,.0f}–{high_ft:,.0f} ft of gravel driveway ({note}) at "
        f"${per[0]:,.0f}–{per[1]:,.0f}/ft.",
        [d["per_ft"]["source_url"]])


def electric_item(inputs, cfg):
    e = cfg["electric"]
    low_ft, high_ft, _, note = access_length_ft(inputs, cfg)
    per = _rng(e["line_per_ft"])
    fees = _rng(e["coop_fees"])
    provider = (f"Provider: {nice_name(inputs.electric_providers[0])}. "
                if len(inputs.electric_providers) == 1 else
                "Several providers mapped here. " if inputs.electric_providers
                else "Provider not checked. ")
    return CostItem(
        "electric", "Electric service", low_ft * per[0] + fees[0],
        high_ft * per[1] + fees[1], "Low",
        provider + f"Distance to the nearest power line isn't public, so "
        f"the line is priced over the driveway length ({low_ft:,.0f}–"
        f"{high_ft:,.0f} ft) at ${per[0]:,.0f}–{per[1]:,.0f}/ft, plus "
        "new-service fees. Ask the provider for a quote.",
        [e["line_per_ft"]["source_url"], e["coop_fees"]["source_url"]])


# ---------------------------------------------------------
# FLOOD, SLOPES, SURVEY
# ---------------------------------------------------------

def flood_item(inputs, cfg):
    f = cfg["flood"]
    cert = _rng(f["elevation_certificate"])
    if not inputs.flood_checked:
        return CostItem(
            "flood", "Flood: not checked", cert[0], cert[1], "Low",
            "The flood map lookup didn't run (no tract outline or the FEMA "
            "service failed); priced as an elevation certificate in case "
            "the site is in a floodplain.",
            [f["elevation_certificate"]["source_url"]])
    if not inputs.flood_mapped:
        return CostItem(
            "flood", "Flood: unmapped area", cert[0], cert[1], "Low",
            "FEMA has no digital flood map here; an elevation certificate "
            "may be needed to show the house site is above flood level.",
            [f["elevation_certificate"]["source_url"]])
    share = inputs.sfha_share or 0.0
    if share <= 0:
        return None
    if share >= _val(f["mostly_floodplain_share"]):
        fill = _rng(f["fill_or_raised_foundation"])
        return CostItem(
            "flood", "Flood: build above flood level",
            cert[0] + fill[0], cert[1] + fill[1], "Medium",
            f"{share:.0%} of the tract is in the 100-year floodplain, so the "
            "house site likely needs fill or a raised foundation, plus an "
            "elevation certificate.",
            [f["elevation_certificate"]["source_url"],
             f["fill_or_raised_foundation"]["source_url"]])
    return CostItem(
        "flood", "Flood: elevation certificate", cert[0], cert[1], "Medium",
        f"{share:.0%} of the tract is in the 100-year floodplain; build "
        "outside it, and expect lenders or the county to ask for an "
        "elevation certificate.",
        [f["elevation_certificate"]["source_url"]])


def slope_class(steep_share, cfg=None):
    """One classification of a tract's slopes, shared by the land card and
    the cost estimate: "very_steep", "steep", "gentle" or None (no data).
    steep_share maps slope percent (10, 15, 30) to the share of the tract
    steeper than that."""
    if not steep_share:
        return None
    s = (cfg or load_config())["slopes"]
    if steep_share.get(30, 0) >= _val(s["very_steep_share"]):
        return "very_steep"
    if steep_share.get(15, 0) >= _val(s["steep_share"]):
        return "steep"
    return "gentle"


def _pct(share):
    return "less than 1%" if 0 < share < 0.005 else f"{share:.0%}"


def slopes_item(inputs, cfg):
    s = cfg["slopes"]
    basic = _rng(s["basic_grading"])
    steep = _rng(s["steep_site_work"])
    if inputs.steep_share_15 is None:
        return CostItem(
            "slopes", "Site grading (slopes not checked)", basic[0],
            steep[1], "Low",
            "Slope data isn't available (no tract outline, or the USGS "
            "elevation service didn't respond), so this spans basic grading "
            "to steep-site work.",
            [s["basic_grading"]["source_url"],
             s["steep_site_work"]["source_url"]])
    share = inputs.steep_share_15
    kind = slope_class({15: share, 30: inputs.steep_share_30 or 0.0}, cfg)
    if kind in ("steep", "very_steep"):
        return CostItem(
            "slopes", "Steep-site work", steep[0], steep[1], "Medium",
            f"{_pct(share)} of the tract is steeper than 15%; "
            + s["steep_site_work"]["based_on"] + ".",
            [s["steep_site_work"]["source_url"]])
    return CostItem(
        "slopes", "Site grading", basic[0], basic[1], "Medium",
        f"Only {_pct(share)} of the tract is steeper than 15%; basic "
        "grading.", [s["basic_grading"]["source_url"]])


def survey_item(inputs, cfg):
    s = cfg["survey"]
    if not inputs.acres:
        return CostItem(
            "survey", "Boundary survey", s["city_lot"]["low"],
            s["rural"]["high"], "Low",
            "Tract size unknown; enter acreage to narrow this.",
            [s["rural"]["source_url"]])
    if inputs.acres <= _val(s["city_lot_max_acres"]):
        band = "city_lot"
    elif inputs.acres >= _val(s["large_tract_min_acres"]):
        band = "large_tract"
    else:
        band = "rural"
    low, high = _rng(s[band])
    return CostItem(
        "survey", "Boundary survey", low, high, "Medium",
        f"{s[band]['based_on']} ({inputs.acres:,.1f} acres"
        + (", from the appraisal roll" if inputs.acres_source == "parcel"
           else ", as entered") + ").", [s[band]["source_url"]])


# ---------------------------------------------------------
# ANNUAL
# ---------------------------------------------------------

def annual_items(inputs, cfg):
    a, f = cfg["annual"], cfg["flood"]
    items = []
    pump = _rng(a["septic_pumping"])
    years = _rng(a["pumping_interval_years"])
    pumping = (pump[0] / years[1], pump[1] / years[0])
    contract = _rng(a["aerobic_contract"])
    kind = septic_kind(inputs, cfg)
    if kind == "engineered":
        items.append(CostItem(
            "septic_maintenance", "Septic maintenance contract", *contract,
            "Medium", a["aerobic_contract"]["based_on"] + ".",
            [a["aerobic_contract"]["source_url"]]))
    elif kind == "conventional":
        items.append(CostItem(
            "septic_maintenance", "Septic pumping (averaged per year)",
            *pumping, "Medium",
            f"Pumping ${pump[0]:,.0f}–{pump[1]:,.0f} every "
            f"{years[0]:g}–{years[1]:g} years.",
            [a["septic_pumping"]["source_url"],
             a["pumping_interval_years"]["source_url"]]))
    else:
        items.append(CostItem(
            "septic_maintenance", "Septic upkeep (system type unknown)",
            pumping[0], contract[1], "Low",
            "Spans pumping a conventional tank to an engineered system's "
            "required maintenance contract.",
            [a["septic_pumping"]["source_url"],
             a["aerobic_contract"]["source_url"]]))
    share = inputs.sfha_share or 0.0
    if inputs.flood_checked and inputs.flood_mapped and share >= _val(
            f["mostly_floodplain_share"]):
        items.append(CostItem(
            "flood_insurance", "Flood insurance", *_rng(f["insurance_annual"]),
            "Low", f["insurance_annual"]["based_on"] + "; your premium "
            "depends on the house's elevation.",
            [f["insurance_annual"]["source_url"]]))
    return items


# ---------------------------------------------------------
# TOTAL
# ---------------------------------------------------------

def estimate_homesite_costs(inputs, cfg=None, rates=None):
    cfg = cfg or load_config()
    builders = [lambda: water_item(inputs, cfg, rates),
                lambda: septic_item(inputs, cfg),
                lambda: electric_item(inputs, cfg),
                lambda: driveway_item(inputs, cfg),
                lambda: flood_item(inputs, cfg),
                lambda: slopes_item(inputs, cfg),
                lambda: survey_item(inputs, cfg)]
    items = [item for item in (b() for b in builders) if item is not None]
    sub_low = sum(i.low for i in items)
    sub_high = sum(i.high for i in items)
    share = _rng(cfg["contingency"]["share"])
    confidence = lowest(*(i.confidence for i in items))
    contingency = CostItem(
        "contingency", "Contingency", sub_low * share[0],
        sub_high * share[1], confidence,
        f"{share[0]:.0%}–{share[1]:.0%} of the items above: "
        + cfg["contingency"]["share"]["based_on"] + ".",
        [cfg["contingency"]["share"]["source_url"]])
    items.append(contingency)
    annual = annual_items(inputs, cfg)
    return {
        "items": items,
        "total": (sum(i.low for i in items), sum(i.high for i in items)),
        "confidence": confidence,
        "annual": annual,
        "annual_total": ((sum(i.low for i in annual),
                          sum(i.high for i in annual)) if annual else None),
        "config_retrieved": cfg.get("retrieved"),
    }
