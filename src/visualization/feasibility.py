"""Development feasibility: how many lots a tract can support, and what each
water-supply strategy requires (individual wells, shared wells, a community
water system, or a utility connection).

Every rule-derived number comes from a cited source:
  district parameters  data/curated/gcd_feasibility_params.json
                       (derived from the verified data/processed/gcd_rules)
  state rules          data/processed/state_rules/texas_state_water_rules.json
                       (TCEQ 30 TAC 290/230, TDLR 16 TAC 76, Water Code 13)
Anything else (usable share of land, people per home, water use per person)
is a labeled, editable assumption.
"""

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from wording import plural

ROOT = Path(__file__).resolve().parents[2]
DISTRICT_PARAMS = ROOT / "data/curated/gcd_feasibility_params.json"
STATE_RULES = ROOT / "data/processed/state_rules/state_rules_normalized.json"
SQFT_PER_ACRE = 43_560.0
GAL_PER_ACRE_FOOT = 325_851.0

STRATEGIES = ["Individual wells", "Shared wells", "Community water system",
              "Connect to a utility"]


def load_district_params():
    if not DISTRICT_PARAMS.exists():
        return {}
    return json.loads(DISTRICT_PARAMS.read_text()).get("districts", {})


OSSF_DIR = ROOT / "data/processed/ossf_rules"


def septic_rules_for(county):
    """State septic (OSSF) minimum lot sizes, raised by the county's local
    order where the app has one. Returns {} if no septic rules are built."""
    state_path = OSSF_DIR / "ossf_state_normalized.json"
    local_path = OSSF_DIR / "ossf_local_normalized.json"
    if not state_path.exists():
        return {}
    state = json.loads(state_path.read_text())
    rules = {
        "min_lot_private_well": state.get("min_lot_private_well"),
        "min_lot_public_water": state.get("min_lot_public_water"),
        "min_lot_private_source": state.get("min_lot_cite"),
        "min_lot_public_source": state.get("min_lot_cite"),
        "drainfield_to_private_well_ft": state.get(
            "drainfield_to_private_well_ft"),
        "state": state, "local": None,
    }
    local_all = (json.loads(local_path.read_text())
                 if local_path.exists() else {})
    curated_path = ROOT / "data/curated/ossf_local_params.json"
    curated_all = (json.loads(curated_path.read_text())["counties"]
                   if curated_path.exists() else {})
    name = (county or "").strip().title()
    local = local_all.get(name)
    params = curated_all.get(name)
    if local or params:
        rules["local"] = {**(local or {}), "params": params or {}}
    if params:
        for key, source_key in [("min_lot_private_well",
                                 "min_lot_private_source"),
                                ("min_lot_public_water",
                                 "min_lot_public_source")]:
            value = params.get(key)
            if value and value > (rules[key] or 0):
                rules[key] = value
                rules[source_key] = params.get("cite")
        rules["gross_acres_per_lot_private_well"] = params.get(
            "gross_acres_per_lot_private_well")
        rules["gross_acres_per_lot_public_water"] = params.get(
            "gross_acres_per_lot_public_water")
        rules["density_source"] = params.get("cite")
    return rules


def load_state_rules():
    """Normalized state rules (see build_state_rules.py); {} if not built."""
    if not STATE_RULES.exists():
        return {}
    return json.loads(STATE_RULES.read_text())


@dataclass
class Assumptions:
    usable_share: float = 0.85        # land left after roads, drainage, ROW
    persons_per_home: float = 2.8     # Texas average household size (ACS)
    gpd_per_person: float = 100.0     # residential use, gallons/person/day


@dataclass
class Finding:
    status: str        # "ok" | "caution" | "blocker" | "info"
    text: str
    cite: str = ""


@dataclass
class StrategyResult:
    name: str
    feasible: str      # "Likely" | "Possible with permits" | "Unlikely" | "—"
    wells: int | None = None
    findings: list = field(default_factory=list)
    numbers: dict = field(default_factory=dict)


ICON = {"ok": "✅", "caution": "⚠️", "blocker": "⛔", "info": "ℹ️"}


# ---------------------------------------------------------
# LOT YIELD
# ---------------------------------------------------------

def geometry_min_lot_acres(setback_ft, spacing_ft, septic_ft=None):
    """Smallest square lot on which a well clears the property-line setback,
    sits at least the well spacing from the next lot's well, and leaves the
    required distance to the lot's own septic field."""
    side = max(2 * (setback_ft or 0), spacing_ft or 0, septic_ft or 0)
    return (side * side) / SQFT_PER_ACRE if side else 0.0


def lot_yield(acres, target_lot_acres, district, state, assumptions,
              water="private", septic_rules=None):
    """Lots the tract supports. water='private' applies well rules (district
    minimums, well setbacks, well-to-septic distance); water='public' drops
    them. septic_rules adds the septic minimum lot size for that water
    source (state and local, whichever is larger)."""
    septic_rules = septic_rules or {}
    private = water == "private"
    setback, setback_source, spacing, septic = None, None, None, None
    if private:
        setback = (district or {}).get("property_line_setback_ft")
        setback_source = "district"
        if setback is None and state.get("private_well_property_line_ft"):
            setback = state["private_well_property_line_ft"]
            setback_source = "state"
        spacing = (district or {}).get("well_spacing_ft")
        septic = max(state.get("private_well_septic_field_ft") or 0,
                     septic_rules.get("drainfield_to_private_well_ft") or 0) \
            or None
    geometry_min = geometry_min_lot_acres(setback, spacing, septic)
    well_min = max(
        (district or {}).get("min_lot_acres") or 0,
        (district or {}).get("one_well_per_acres") or 0,
    ) if private else 0
    septic_min = septic_rules.get(
        "min_lot_private_well" if private else "min_lot_public_water") or 0
    rule_min = max(well_min, septic_min)
    lot = max(target_lot_acres, rule_min, geometry_min)
    # Roads and drainage only take land when the tract is subdivided; a
    # tract that holds one lot keeps all of its acreage.
    if lot <= 0 or acres < lot:
        usable, lots = acres, 0
    elif acres < 2 * lot:
        usable, lots = acres, 1
    else:
        usable = acres * assumptions.usable_share
        lots = max(1, int(math.floor(usable / lot)))
    # Some counties also cap overall density: lots <= gross acres / N.
    density = septic_rules.get("gross_acres_per_lot_private_well"
                               if private else
                               "gross_acres_per_lot_public_water")
    density_cap = int(math.floor(acres / density)) if density else None
    density_binding = density_cap is not None and density_cap < lots
    if density_binding:
        lots = density_cap
    return {
        "gross_acres": acres, "usable_acres": usable,
        "target_lot_acres": target_lot_acres, "lot_acres": lot,
        "rule_min_acres": rule_min, "geometry_min_acres": geometry_min,
        "setback_ft": setback, "setback_source": setback_source,
        "spacing_ft": spacing, "septic_ft": septic, "max_lots": lots,
        "water": water, "well_min_acres": well_min,
        "septic_min_acres": septic_min,
        "septic_min_source": septic_rules.get(
            "min_lot_private_source" if private else "min_lot_public_source"),
        "density_acres_per_lot": density,
        "binding": ("county density limit (one lot per "
                    f"{density:g} gross acres)" if density_binding else
                    "septic minimum lot size" if lot == septic_min
                    and septic_min > target_lot_acres
                    and septic_min >= well_min else
                    "district minimum lot size" if lot == rule_min
                    and rule_min > target_lot_acres else
                    "well setback, spacing and septic distances"
                    if lot == geometry_min
                    and geometry_min > target_lot_acres else
                    "your target lot size"),
    }


def exemption_for_lot(lot_acres, district):
    """How a domestic well on one lot of this size is treated."""
    if not district:
        return Finding("info", "This site isn't in a district covered by the "
                       "app's cited rules dataset; check the district (if "
                       "any) for permits and spacing.")
    threshold = district.get("exempt_tract_gt_acres")
    path = district.get("small_lot_path")
    sources = district.get("sources", {})
    cite = sources.get("tract") or sources.get("exemption", "")
    if threshold and lot_acres > threshold:
        return Finding("ok", f"Lots over {threshold:g} acres: a home well is "
                       "permit-exempt if equipped under the district's "
                       "production limit; registration still applies.",
                       sources.get("exemption", ""))
    text = {
        "exempt": "A home well on a lot this size is permit-exempt; "
                  "registration and district approval still apply.",
        "exempt_conditions": "A home well on a lot this size can be "
                             "exempt only under conditions (see the "
                             "district note).",
        "permit_by_rule": "Lots this size fall under a permit by rule (no "
                          "individual permit if spacing and capacity limits "
                          "are met).",
        "permit_required": "Lots this size need a district permit for each "
                           "well.",
        "exempt_if_platted_before_cutoff": "Lots this size are exempt only "
                                           "if platted before the district's "
                                           "cutoff date, so a new "
                                           "subdivision's wells need "
                                           "permits.",
    }.get(path, "Check the district's rules for lots this size.")
    status = ("ok" if path == "exempt" else
              "caution" if path in ("exempt_conditions", "permit_by_rule")
              else "blocker" if path == "exempt_if_platted_before_cutoff"
              else "caution")
    return Finding(status, text + " " + district.get("notes", ""), cite)


# ---------------------------------------------------------
# STRATEGIES
# ---------------------------------------------------------

def _annual_acre_feet(homes, assumptions):
    gpd = homes * assumptions.persons_per_home * assumptions.gpd_per_person
    return gpd * 365 / GAL_PER_ACRE_FOOT, gpd


UNCOVERED = ("{name}'s rules aren't in the app's cited rules dataset yet, "
             "so exemptions, lot minimums and spacing can't be checked here.")


def platting_finding(lots, state):
    waiver = state.get("platting_waiver_max_lots")
    if not waiver:
        return None
    if lots > waiver:
        text = (f"With {lots} lots, the county can require a groundwater "
                "availability certification for the plat (its small-"
                f"subdivision waiver covers {waiver} lots or fewer).")
    else:
        text = (f"With {lots} lots, the county may waive the groundwater "
                "availability certification for the plat.")
    return Finding("info", text, state.get("platting_cite", ""))


def individual_wells(yield_info, district, state, local, assumptions,
                     district_name=None):
    lots = yield_info["max_lots"]
    result = StrategyResult("Individual wells", "Likely", wells=lots)
    if district_name and not district:
        result.feasible = "Check district rules"
        result.findings.append(Finding(
            "caution", UNCOVERED.format(name=district_name)))
        return result
    exemption = exemption_for_lot(yield_info["lot_acres"], district)
    result.findings.append(exemption)
    if district and district.get("subdivision_wells_not_exempt"):
        result.findings.append(Finding(
            "caution", "The district's rules say a well supplying a "
            "subdivision that needs plat approval is not exempt. Confirm "
            "with the district whether one well per lot counts.",
            district.get("sources", {}).get("subdivision", "")))
    plat = platting_finding(lots, state)
    if plat:
        result.findings.append(plat)
    if local.get("domestic_yield_gpm"):
        result.findings.append(Finding(
            "info", f"Nearby home wells typically produce about "
            f"{local['domestic_yield_gpm']:,.0f} gpm "
            f"({local['domestic_yield_n']:,} tests)."))
    if exemption.status == "blocker":
        result.feasible = "Possible with permits"
    elif exemption.status == "caution":
        result.feasible = "Possible with permits"
    return result


def shared_wells(yield_info, district, state, local, assumptions,
                 homes_per_well, district_name=None):
    lots = yield_info["max_lots"]
    wells = math.ceil(lots / homes_per_well) if lots else 0
    result = StrategyResult("Shared wells", "Possible with permits",
                            wells=wells)
    result.numbers["homes_per_well"] = homes_per_well
    pws_conn = state.get("pws_min_connections")
    pws_people = state.get("pws_min_persons")
    people = homes_per_well * assumptions.persons_per_home
    if pws_conn and (homes_per_well >= pws_conn
                     or (pws_people and people >= pws_people)):
        result.findings.append(Finding(
            "blocker", f"{homes_per_well} homes (about {people:.0f} people) "
            f"per well makes each well a public water system under TCEQ "
            f"rules ({pws_conn}+ connections or {pws_people}+ people). Use "
            "the community water system strategy instead.",
            state.get("pws_cite", "")))
        result.feasible = "Unlikely"
    elif pws_conn:
        result.findings.append(Finding(
            "ok", f"{homes_per_well} homes per well stays below the public "
            f"water system threshold ({pws_conn} connections / "
            f"{pws_people} people).", state.get("pws_cite", "")))
    shared_max = (district or {}).get("shared_well_max_households")
    if district_name and not district:
        result.findings.append(Finding(
            "caution", UNCOVERED.format(name=district_name)))
        if result.feasible != "Unlikely":
            result.feasible = "Check district rules"
    if district:
        if shared_max and homes_per_well <= shared_max:
            result.findings.append(Finding(
                "ok", f"The district exempts a well serving up to "
                f"{shared_max} homes.",
                district.get("sources", {}).get("shared", "")))
            if result.feasible != "Unlikely":
                result.feasible = "Likely"
        else:
            result.findings.append(Finding(
                "caution", "The district's cited rules don't say whether a "
                f"well shared by {homes_per_well} homes keeps the home-well "
                "exemption. Ask the district; plan for a permit per shared "
                "well if it doesn't.",
                district.get("sources", {}).get("exemption", "")))
        if district.get("subdivision_wells_not_exempt"):
            result.findings.append(Finding(
                "caution", "Wells supplying a subdivision that needs plat "
                "approval are not exempt in this district.",
                district.get("sources", {}).get("subdivision", "")))
    plat = platting_finding(lots, state)
    if plat:
        result.findings.append(plat)
    acre_feet, _ = _annual_acre_feet(homes_per_well, assumptions)
    result.numbers["acre_feet_per_well"] = acre_feet
    result.findings.append(Finding(
        "info", "Shared wells usually need recorded easements and a "
        "maintenance agreement among the homeowners."))
    return result


def capacity_tier(connections, tiers):
    for tier in tiers:
        lo, hi = tier.get("min_connections") or 0, tier.get("max_connections")
        if connections >= lo and (hi is None or connections <= hi):
            return tier
    return None


def community_system(yield_info, district, state, local, assumptions):
    connections = yield_info["max_lots"]
    result = StrategyResult("Community water system", "Possible with permits")
    acre_feet, gpd = _annual_acre_feet(connections, assumptions)
    result.numbers.update({"connections": connections,
                           "annual_acre_feet": acre_feet,
                           "average_gpd": gpd})
    pws_conn = state.get("pws_min_connections")
    if pws_conn and connections < pws_conn:
        result.findings.append(Finding(
            "info", f"{connections} connections is below the public water "
            f"system threshold ({pws_conn}); TCEQ's community-system rules "
            "would not apply.", state.get("pws_cite", "")))
    tier = capacity_tier(connections, state.get("capacity_tiers", []))
    if tier:
        need_gpm = connections * tier["gpm_per_connection"]
        typical = local.get("high_capacity_yield_gpm")
        wells = max(tier.get("min_wells") or 1,
                    math.ceil(need_gpm / typical) if typical else 1)
        result.wells = wells
        result.numbers.update({"required_gpm": need_gpm, "tier": tier})
        parts = [f"TCEQ minimum well capacity: {tier['gpm_per_connection']} "
                 f"gpm per connection, so about {need_gpm:,.0f} gpm"]
        if tier.get("min_wells", 1) > 1:
            parts.append(f"at least {tier['min_wells']} wells")
        if tier.get("storage_gal_per_connection"):
            parts.append(f"{tier['storage_gal_per_connection']:,.0f} gal "
                         f"storage per connection "
                         f"(~{connections * tier['storage_gal_per_connection']:,.0f} gal)")
        elevated = tier.get("elevated_storage_gal_per_connection")
        tank = tier.get("pressure_tank_gal_per_connection")
        if elevated and tank:
            parts.append(f"elevated storage of {elevated:,.0f} gal or a "
                         f"pressure tank of {tank:,.0f} gal per connection")
        elif tank:
            parts.append(f"a pressure tank of {tank:,.0f} gal per connection")
        result.findings.append(Finding("info", "; ".join(parts) + ".",
                                       tier.get("cite", "")))
        alt = state.get("capacity_alternative_small_with_storage")
        if alt and connections <= (alt.get("max_connections") or 0):
            result.findings.append(Finding(
                "info", f"Alternative for under 50 connections: add ground "
                f"storage ({alt['storage_gal_per_connection']:,.0f} gal per "
                f"connection) and the well minimum drops to "
                f"{alt['gpm_per_connection']} gpm per connection "
                f"(~{connections * alt['gpm_per_connection']:,.0f} gpm).",
                alt.get("cite", "")))
        if typical:
            result.findings.append(Finding(
                "ok" if typical * wells >= need_gpm else "caution",
                f"Nearby high-capacity wells (public supply, irrigation, "
                f"industrial) typically test at {typical:,.0f} gpm "
                f"({local['high_capacity_n']:,} tests), so plan for about "
                f"{plural(wells, 'production well')}."))
        else:
            result.findings.append(Finding(
                "caution", "No nearby high-capacity well tests to size the "
                "wells from; a test well is needed."))
    if state.get("plans_text"):
        result.findings.append(Finding("info", state["plans_text"],
                                       state.get("plans_cite", "")))
    if state.get("ccn_text"):
        result.findings.append(Finding("info", state["ccn_text"],
                                       state.get("ccn_cite", "")))
    if district and (not pws_conn or connections >= pws_conn):
        result.findings.append(Finding(
            "caution", f"A public water system's wells aren't home wells, so "
            f"expect a district production permit for about "
            f"{acre_feet:,.0f} acre-feet a year at the assumed use. Ask the "
            "district how much it can still permit in this aquifer.",
            district.get("sources", {}).get("exemption", "")))
    if state.get("platting_text"):
        result.findings.append(Finding("info", state["platting_text"],
                                       state.get("platting_cite", "")))
    return result


def utility_connection(utility):
    result = StrategyResult("Connect to a utility", "—")
    if utility.get("inside"):
        result.feasible = "Likely"
        result.findings.append(Finding(
            "ok", f"Inside the reported service area of "
            f"{', '.join(n.title() for n in utility['inside'])}. Ask for a "
            "service availability letter and capacity for the planned "
            "connections."))
    elif utility.get("nearest"):
        name, miles = utility["nearest"]
        result.feasible = "Possible with permits" if miles < 2 else "Unlikely"
        result.findings.append(Finding(
            "caution" if miles < 2 else "blocker",
            f"Nearest public water system boundary: {name.title()}, about "
            f"{miles:.1f} mi away. A line extension or service-area "
            "amendment would be needed."))
    else:
        result.feasible = "Unlikely"
        result.findings.append(Finding(
            "blocker", "No public water system service area within 25 "
            "miles."))
    result.findings.append(Finding(
        "info", "Service areas are as reported to TWDB and PUC and can lag "
        "recent extensions."))
    return result


def explain_binding(info, district_name=None, district=None,
                    septic_rules=None, state=None):
    """One plain sentence naming the rule that sets the lot size, with its
    citation: (text, cite)."""
    septic_rules = septic_rules or {}
    lot = info["lot_acres"]
    binding = info["binding"]
    if binding.startswith("county density"):
        return (f"The county allows one lot per "
                f"{info['density_acres_per_lot']:g} gross acres.",
                septic_rules.get("density_source") or "")
    if binding == "septic minimum lot size":
        water = ("with a private well" if info["water"] == "private"
                 else "on public water")
        return (f"Septic rules require at least {info['septic_min_acres']:g} "
                f"acres per lot {water}.",
                info.get("septic_min_source") or "")
    if binding == "district minimum lot size":
        sources = (district or {}).get("sources") or {}
        name = district_name or "The groundwater district"
        which = ("at least {:g} acres for a new home well"
                 if (district or {}).get("min_lot_acres") == info[
                     "well_min_acres"]
                 else "no more than one well per {:g} acres")
        return (f"{name} requires {which.format(info['well_min_acres'])}.",
                (f"{district_name} " if district_name else "")
                + (sources.get("tract") or "").split(" / ")[-1])
    if binding.startswith("well setback"):
        parts = []
        if info.get("setback_ft"):
            parts.append(f"{info['setback_ft']:g} ft from property lines")
        if info.get("spacing_ft"):
            parts.append(f"{info['spacing_ft']:g} ft from other wells")
        if info.get("septic_ft"):
            parts.append(f"{info['septic_ft']:g} ft from the septic field")
        sources = (district or {}).get("sources") or {}
        cites = [sources.get("setback", "").split(" / ")[-1]
                 if info.get("setback_source") == "district"
                 else (state or {}).get("private_well_cite", "")]
        if info.get("septic_ft"):
            cites.append(((septic_rules.get("state") or {}).get(
                "separation_cite") or ""))
        cite = "; ".join(c for c in cites if c)
        return (f"A well must sit {', '.join(parts)}, which takes a lot of "
                f"about {lot:,.2f} acres.", cite)
    target = info["target_lot_acres"]
    return (f"Your target lot size of {target:g} acre"
            + ("" if target == 1 else "s") + " is above every rule minimum.",
            "")


def evaluate(acres, target_lot_acres, district, state, local, utility,
             assumptions, homes_per_well=4, district_name=None,
             septic_rules=None):
    """Returns (yield on private wells, yield on public water, strategies).
    Well-based strategies use the private-well yield; the community system
    and utility connection use the public-water yield."""
    private = lot_yield(acres, target_lot_acres, district, state,
                        assumptions, "private", septic_rules)
    public = lot_yield(acres, target_lot_acres, district, state,
                       assumptions, "public", septic_rules)
    strategies = [
        individual_wells(private, district, state, local, assumptions,
                         district_name),
        shared_wells(private, district, state, local, assumptions,
                     homes_per_well, district_name),
        community_system(public, district, state, local, assumptions),
        utility_connection(utility),
    ]
    strategies[-1].numbers["lots"] = public["max_lots"]
    for info in (private, public):
        info["binding_text"], info["binding_cite"] = explain_binding(
            info, district_name, district, septic_rules, state)
    return private, public, strategies
