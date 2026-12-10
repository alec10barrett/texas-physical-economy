"""Itemized cost range to make one homesite buildable.

Pure functions over SiteInputs and the validated config. Each item is a
range with a confidence and a "based on" note; missing facts widen the
range and lower confidence, never produce $0. See docs/METHODOLOGY_COSTS.md.
"""

import math
from dataclasses import asdict, dataclass, field

import numpy as np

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
UPPER_WORDS = {"WSC", "SUD", "MUD", "WCID", "FWSD", "PUD", "CLWSC", "LLC",
               "II", "III"}


def nice_name(name):
    """'NORWOOD WSC' -> 'Norwood WSC'; 'CITY OF GEORGETOWN' -> 'City of
    Georgetown'."""
    words = str(name).split()
    return " ".join(w.upper() if w.upper() in UPPER_WORDS else
                    w.lower() if i and w.lower() in SMALL_WORDS
                    else w.capitalize() for i, w in enumerate(words))


def ft_range(low, high):
    """'50 ft' when both ends round the same, else '114–148 ft'."""
    return (f"{low:,.0f} ft" if round(low) == round(high)
            else f"{low:,.0f}–{high:,.0f} ft")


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
            f"{nice_name(inputs.water_utility)}'s service area covers this "
            "point. "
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
    """None inside city limits: the lot may be on city sewer, so a septic
    system isn't priced as if sewer weren't available (see not_priced)."""
    if inputs.inside_city:
        return None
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
    """(low_ft, high_ft, confidence, note) for the driveway (and the power
    line that usually follows it). Measured from the best building spot to
    the nearest road when slopes and roads are known; otherwise from road
    frontage and tract size; otherwise a generic range."""
    d = cfg["driveway"]
    minimum = _val(d["min_length_ft"])
    if inputs.fronts_road is False:
        # No public road touches the tract on TxDOT's map. Private, ranch
        # and subdivision roads and easements aren't on it, so the gap to
        # the nearest mapped road says nothing about the real access: use a
        # typical range, Low confidence, and list the rest as not priced.
        low, high = _rng(d["unknown_length_ft"])
        return (low, high, "Low",
                "no public road is mapped at the tract, so how far the "
                "house is from a usable road isn't known; a typical "
                "length is used")
    if inputs.homesite_found and inputs.homesite_road_ft is not None:
        route = _rng(d["route_factor"])
        straight = inputs.homesite_road_ft
        low = max(minimum, straight * route[0])
        high = max(low, straight * route[1])
        max_slope = _val(cfg["homesite"]["max_slope_pct"])
        return (low, high, "Medium",
                f"best building spot is in a "
                f"{inputs.homesite_area_acres:,.1f}-acre area under "
                f"{max_slope:g}% slope, outside the floodplain, about "
                f"{straight:,.0f} ft in a straight line from "
                f"{inputs.homesite_road_name or 'the nearest road'}; "
                f"driveways run {route[0]:g}–{route[1]:g}× that")
    side = (math.sqrt(inputs.acres * SQFT_PER_ACRE)
            if inputs.acres else None)
    if inputs.fronts_road is None or side is None:
        low, high = _rng(d["unknown_length_ft"])
        missing = []
        if side is None:
            missing.append("tract size unknown")
        if inputs.fronts_road is None:
            missing.append("road access not checked")
        if inputs.homesite_found is None:
            missing.append("slope data unavailable to find a building spot")
        return low, high, "Low", ", ".join(missing)
    why = ("no flat, flood-free building area found"
           if inputs.homesite_found is False else
           "slope data unavailable to find a building spot")
    if inputs.fronts_road:
        # Without a building spot the house could be anywhere, but pricing
        # to the far side of a big tract isn't a typical driveway: cap at
        # the typical range's upper end.
        typical_high = _rng(d["unknown_length_ft"])[1]
        low = min(minimum, side)
        high = max(low, min(side, typical_high))
        capped = (f"; the tract is {side:,.0f} ft across, so a longer "
                  "drive is possible" if side > typical_high else "")
        return (low, high, "Low",
                f"{why}; tract fronts a road, so a typical drive is "
                f"priced{capped}")
    nearest = inputs.nearest_road_ft
    if nearest is None:
        low, high = _rng(d["unknown_length_ft"])
        return (low, high, "Low",
                f"{why}; tract fronts a road, so a generic length is used")
    # No mapped frontage. The TxDOT map leaves out private, ranch and
    # subdivision roads, so the gap to the nearest mapped road says nothing
    # reliable about the real driveway: don't price it.
    return None


def driveway_item(inputs, cfg):
    d = cfg["driveway"]
    length = access_length_ft(inputs, cfg)
    if length is None:
        return None
    low_ft, high_ft, confidence, note = length
    per = _rng(d["per_ft"])
    return CostItem(
        "driveway", "Driveway", low_ft * per[0], high_ft * per[1],
        confidence,
        f"{ft_range(low_ft, high_ft)} of gravel driveway ({note}) at "
        f"${per[0]:,.0f}–{per[1]:,.0f}/ft.",
        [d["per_ft"]["source_url"]])


def electric_item(inputs, cfg):
    e = cfg["electric"]
    length = access_length_ft(inputs, cfg)
    if length is None:
        return None
    low_ft, high_ft, _, note = length
    per = _rng(e["line_per_ft"])
    fees = _rng(e["coop_fees"])
    provider = (f"Provider: {nice_name(inputs.electric_providers[0])}. "
                if len(inputs.electric_providers) == 1 else
                "Several providers mapped here. " if inputs.electric_providers
                else "Provider not checked. ")
    return CostItem(
        "electric", "Electric: line from the road", low_ft * per[0] + fees[0],
        high_ft * per[1] + fees[1], "Low",
        provider + f"Priced as a line from the road to the building spot "
        f"({ft_range(low_ft, high_ft)}; {note}) at "
        f"${per[0]:,.0f}–{per[1]:,.0f}/ft (overhead to underground), plus "
        "new-service fees. Assumes the provider's line already runs along "
        "the road; " + LINE_EXTENSION_NOTE,
        [e["line_per_ft"]["source_url"], e["coop_fees"]["source_url"]])


# Where the provider's nearest line runs isn't public, so an extension to
# reach the road can't be priced; it's listed as not priced rather than
# guessed.
LINE_EXTENSION_NOTE = ("if the provider has to extend its lines to reach "
                       "the tract, that is extra and not priced here. Ask "
                       "the provider for a quote.")


def existing_buildings(inputs, cfg):
    """A plain sentence when the appraisal roll suggests a house is already
    on the tract (improvement value at or above the configured minimum),
    else None. Market value alone is never used: high land prices aren't
    buildings."""
    value = inputs.improvement_value
    floor = _val(cfg["existing_buildings"]["improvement_value_min"])
    if not value or value < floor:
        return None
    built = f", built {inputs.year_built}" if inputs.year_built else ""
    return (f"Looks like this tract already has buildings: the appraisal "
            f"district values its improvements at {format_money(value)}"
            f"{built}. These costs are for building a new home; an existing "
            "house may already have a well, septic and power, so inspect "
            "those instead.")


def not_priced(inputs, cfg=None):
    """Costs that may apply but can't be priced from public records, as
    sentences for the cost box."""
    out = ["Power line extension: " + LINE_EXTENSION_NOTE]
    if inputs.water_utility and inputs.fronts_road is False:
        out.insert(0, (
            f"Water line extension: {nice_name(inputs.water_utility)}'s "
            "service area covers this point, but no public road is mapped at "
            "the tract, so the utility may have to extend a line to reach "
            "it. The cost box prices only the tap and connection; an "
            "extension is extra and not priced. Ask the utility."))
    if inputs.inside_city:
        cfg = cfg or load_config()
        low, high = _rng(cfg["septic"]["engineered"])
        out.insert(0, (
            f"Sewer or septic: inside {inputs.inside_city}'s city limits the "
            "lot may be on city sewer. Ask the city whether sewer serves it "
            "and what the tap and impact fees are. If it doesn't, an "
            f"engineered septic system typically costs ${low:,.0f}–${high:,.0f} "
            "installed. Neither is in the total, and a septic maintenance "
            "contract isn't in the yearly costs."))
    if inputs.fronts_road is False:
        gap = (f" (the nearest mapped road is about "
               f"{inputs.nearest_road_ft:,.0f} ft away)"
               if inputs.nearest_road_ft is not None else "")
        out.insert(0, (
            "Road to the tract and legal access: no public road is mapped "
            f"touching the tract{gap}. A new road, a longer driveway or "
            "an easement across a neighbor's land isn't priced; the "
            "driveway and electric lines assume a typical 50–1,000 ft. "
            "Confirm legal access first."))
    return out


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
    if (share >= _val(f["mostly_floodplain_share"])
            and inputs.homesite_found is not True):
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
        f"{share:.0%} of the tract is in the 100-year floodplain"
        + ("; the building spot is outside it, but " if inputs.homesite_found
           else "; build outside it, and ")
        + "expect lenders or the county to ask for an elevation "
        "certificate.",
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


def _steeper_note(share):
    return ("no part of the tract is steeper" if not share else
            f"{_pct(share)} of the whole tract is steeper")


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
    max_slope = _val(cfg["homesite"]["max_slope_pct"])
    if inputs.homesite_found:
        return CostItem(
            "slopes", "Site grading", basic[0], basic[1], "Medium",
            f"The best building spot is in a "
            f"{inputs.homesite_area_acres:,.1f}-acre area under "
            f"{max_slope:g}% slope ({_steeper_note(share)}), so basic "
            "grading.",
            [s["basic_grading"]["source_url"]])
    kind = slope_class({15: share, 30: inputs.steep_share_30 or 0.0}, cfg)
    if kind in ("steep", "very_steep"):
        pad = _val(cfg["homesite"]["pad_acres"])
        why = (f"No flat, flood-free area of at least {pad:g} acre"
               if inputs.homesite_found is False else
               "No flat building area was confirmed")
        return CostItem(
            "slopes", "Steep-site work", steep[0], steep[1], "Medium",
            f"{why}; {_pct(share)} of the tract is steeper than 15%. "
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
        + {"parcel": ", from the appraisal roll",
           "map": ", from the parcel map's own area",
           "outline": ", the area of the mapped outline",
           }.get(inputs.acres_source, ", as entered") + ").",
        [s[band]["source_url"]])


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
    if inputs.inside_city:
        kind = "sewer"  # no septic upkeep priced; see not_priced
    if kind == "sewer":
        pass
    elif kind == "engineered":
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
    if (inputs.flood_checked and inputs.flood_mapped
            and share >= _val(f["mostly_floodplain_share"])
            and inputs.homesite_found is not True):
        items.append(CostItem(
            "flood_insurance", "Flood insurance", *_rng(f["insurance_annual"]),
            "Low", f["insurance_annual"]["based_on"] + "; your premium "
            "depends on the house's elevation.",
            [f["insurance_annual"]["source_url"]]))
    return items


# ---------------------------------------------------------
# TOTAL
# ---------------------------------------------------------

def _draws(item, n, rng, p_low, p_high):
    """Simulated values for one line: lognormal with its low and high at
    the configured percentiles (a constant when low == high)."""
    if item.high <= item.low:
        return np.full(n, item.low)
    z_low = _z(p_low)
    z_high = _z(p_high)
    mu_low, mu_high = math.log(item.low), math.log(item.high)
    sigma = (mu_high - mu_low) / (z_high - z_low)
    mu = mu_low - z_low * sigma
    return rng.lognormal(mu, sigma, n)


def _z(percentile):
    from statistics import NormalDist
    return NormalDist().inv_cdf(percentile / 100)


def headline(items, cfg):
    """Typical (P50) one-time total and its P10-P90, simulating each line
    within its range (independently) plus the contingency share. Fixed
    seed, so the same inputs always give the same numbers."""
    dist = cfg["distribution"]
    p_low, p_high = _rng(dist["item_percentiles"])
    n = int(_val(dist["draws"]))
    rng = np.random.default_rng(0)
    subtotal = np.zeros(n)
    for item in items:
        subtotal += _draws(item, n, rng, p_low, p_high)
    share = _rng(cfg["contingency"]["share"])
    total = subtotal * (1 + rng.uniform(share[0], share[1], n))
    p10, p50, p90 = np.percentile(total, [10, 50, 90])
    return float(p10), float(p50), float(p90)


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
    p10, typical, p90 = headline(items, cfg)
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
        # Headline: typical one-time total and the P10-P90 range.
        "typical": typical, "p10": p10, "p90": p90,
        # Every line at its low / every line at its high (very unlikely
        # together); kept for the detailed table and CSV.
        "bounds": (sum(i.low for i in items), sum(i.high for i in items)),
        "confidence": confidence,
        "annual": annual,
        "not_priced": not_priced(inputs, cfg),
        "existing_buildings": existing_buildings(inputs, cfg),
        "annual_total": ((sum(i.low for i in annual),
                          sum(i.high for i in annual)) if annual else None),
        "config_retrieved": cfg.get("retrieved"),
    }
