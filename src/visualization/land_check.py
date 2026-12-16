"""Land check: one page that answers a Texas land buyer's questions about a
tract, in plain language, with a "before you buy" checklist and one report.

Every answer is built from the same facts the detail tabs show
(site_report.collect for water, feasibility_page.compute for the tract), so
the summary and the details can't disagree.
"""

import csv
import html
import json
import re
from dataclasses import replace
from datetime import date
from io import StringIO
from pathlib import Path

import streamlit as st

from wording import and_list, link_contacts, plural, word

import area_summary
import example_snapshots
import buyer_checks
import county_contacts
import edwards
import features
import asking_price
import pdf_report
import plan as plans
import usage
import water_rules
import feasibility as fz
import feasibility_page as fzp
import geo
import groundwater_page as gw
import site_report
import water_context
from common import sync_url
from verdict import (TOPIC, display_status, opportunities, rating,
                     risk_text, top_risks, uncertainty_items)
from costs import estimate_homesite_costs, inputs_from_results
from costs.estimate import format_money, slope_class
from matching.land_context import GENERIC_ROAD
from matching.soils import plain_reason
from matching.homesite import best_homesite
from matching.frontage import (frontage_ft, lots_by_frontage,
                               min_frontage_for_area)
from costs.config import load_config

PAGE_NAME = "Land check"
ROOT = Path(__file__).resolve().parents[2]

STATUS = {
    "good": ("🟢", "Nothing flagged"),
    "check": ("🟡", "Look into this"),
    "problem": ("🔴", "Likely problem"),
    "unknown": ("⚪", "Not enough data"),
    # A live service didn't answer (a["failed"]): never "Nothing flagged", and
    # different from "Not enough data", which is for data that isn't there.
    "failed": ("🟠", "Couldn't check"),
    # A fact or estimate with nothing to pass or fail (e.g. a homesite
    # count with no limit to flag); never part of the overall rating.
    "info": ("🔵", "Estimate"),
}


def _answer(question, status, headline, details=(), tab=None,
            sources=None):
    return {"question": question, "status": status, "headline": headline,
            "details": [d for d in details if d], "tab": tab,
            "sources": sources}


def _money(value):
    return format_money(value)


def _acres(value):
    return f"{value:,.1f} acre" + ("" if round(value, 1) == 1 else "s")


def gcd_contact(name):
    """Phone, email and website for a groundwater district, by name."""
    if not name:
        return {}
    try:
        directory = water_context.load_gcd_directory()
    except FileNotFoundError:
        return {}
    row = directory[directory["DistrictName"] == name]
    if row.empty:
        return {}
    info = row.iloc[0]
    clean = {k: info.get(k) for k in ("Phone", "Email", "Website")}
    return {k.lower(): v.strip() for k, v in clean.items()
            if isinstance(v, str) and v.strip()}


UPPER_WORDS = {"MUD", "SUD", "WSC", "CLWSC", "WCID", "FWSD", "PUD", "SUD",
               "LLC", "USA", "II", "III"}


def utility_name(name):
    """'CLWSC CANYON LAKE SHORES' -> 'CLWSC Canyon Lake Shores'."""
    words = str(name).split()
    return " ".join(
        w.upper() if w.upper() in UPPER_WORDS else
        w.lower() if i and w.lower() in {"of", "the", "and", "at"} else
        w.capitalize() for i, w in enumerate(words))


def _contact_text(contact):
    return " · ".join(x for x in [contact.get("phone"), contact.get("email"),
                                  contact.get("website")] if x)


def _septic_agent(R):
    local = (R["septic_rules"] or {}).get("local") or {}
    agent = local.get("authorized_agent")
    if agent:
        # "Bandera County (entire county per OARS; ...)" -> "Bandera County"
        return re.split(r"\s*[(;]", agent)[0].strip()
    return (f"{R['county']} County" if R["county"] else "the county") + \
        " (or TCEQ's regional office where the county isn't the permitting" \
        " authority)"


# ---------------------------------------------------------
# ANSWERS: one card per buyer question
# ---------------------------------------------------------

def years_in(facts):
    """' (reports filed 2001–2026)' for the wells behind a figure."""
    years = facts.get("report_years")
    if not years:
        return ""
    return (f" (reports filed {years[0]}–{years[1]})" if years[0] != years[1]
            else f" (reports filed {years[0]})")


def dry_more_common(k, n, state_rate):
    """Dry holes are 'more common than usual' only when the local rate is at
    least dry_hole_ratio times the statewide rate and the sample's interval
    lies wholly above the statewide rate (config/checks.yaml): a rate that
    is high only because the sample is small isn't flagged."""
    if not n or not state_rate:
        return False
    ratio = load_config(ROOT / "config/checks.yaml")["wells"][
        "dry_hole_ratio"]["value"]
    low, _ = water_rules.wilson_interval(k, n)
    return k / n >= ratio * state_rate and low > state_rate


def water_source_answer(facts, R):
    q = "Can I get water?"
    regulation = facts.get("regulation") or {}
    systems = (regulation.get("systems")
               or (R["utility"] or {}).get("inside") or [])
    service_layers = regulation.get("service_area_layers") or {}
    # Callers that don't say which layers loaded are assumed to have them.
    service_areas_loaded = (any(service_layers.values())
                            if service_layers else True)
    enough = facts["reports"] >= 10 and facts["level_ft"] is not None
    well_text = None
    if enough:
        well_text = (f"Nearby wells hit water about {facts['level_ft']:,.0f} "
                     f"ft down and were drilled about {facts['depth_ft']:,.0f}"
                     " ft deep")
        if facts["yield_gpm"]:
            well_text += (f", producing about {facts['yield_gpm']:,.0f} "
                          "gallons a minute")
        years = facts.get("report_years")
        span = (f", filed {years[0]}–{years[1]}" if years and years[0] !=
                years[1] else f", filed {years[0]}" if years else "")
        well_text += (f" — from {plural(facts['reports'], 'driller report')}"
                      f"{span}.")
    low_yield = water_rules.yield_shortfall(facts.get("yield_gpm")) \
        if enough else None
    small = water_rules.small_sample_note(facts["reports"]) if enough \
        else None
    cost = (site_report.well_cost(facts))
    cost_text = (f"A new home well typically costs {_money(cost[0])}–"
                 f"{_money(cost[1])} here, including the pump."
                 if cost else None)
    dry_text = None
    dry_high = False
    supply_n = facts.get("supply_reports") or 0
    dry_k = facts.get("dry_holes")
    if facts["dry_rate"] is not None and facts["state_dry_rate"] \
            and dry_k is not None:
        counted = water_rules.dry_hole_text(dry_k, supply_n)
        if dry_more_common(dry_k, supply_n, facts["state_dry_rate"]):
            dry_high = True
            dry_text = (f"More dry holes than usual: about 1 in "
                        f"{round(1 / facts['dry_rate'])} nearby wells were "
                        f"abandoned right after drilling ({counted})"
                        f"{years_in(facts)}. Statewide it's about 1 in "
                        f"{round(1 / facts['state_dry_rate'])} "
                        f"({facts['state_dry_rate']:.0%}).")
            if water_rules.is_small(supply_n):
                dry_text += " That's a small sample, so it could be chance."
            if facts.get("dry_top_company"):
                name, n, total = facts["dry_top_company"]
                dry_text += (f" {n} of {total} {word(n, 'was', 'were')} by "
                             "one driller, so this "
                             "may reflect one company's practice.")
        elif facts["dry_rate"] / facts["state_dry_rate"] >= load_config(
                ROOT / "config/checks.yaml")["wells"]["dry_hole_ratio"][
                "value"]:
            # A high-looking rate whose range reaches the statewide rate:
            # shown, not flagged.
            dry_text = (f"Dry holes nearby: {counted}{years_in(facts)} (Texas: "
                        f"{facts['state_dry_rate']:.0%}). Not clearly "
                        "different from the state: the sample is "
                        + ("small" if water_rules.is_small(supply_n)
                           else "too small to tell") + ".")
        elif water_rules.is_small(supply_n):
            dry_text = (f"Dry holes nearby: {counted} (Texas: "
                        f"{facts['state_dry_rate']:.0%}). Too few wells to "
                        "compare with confidence.")

    institutional = ((facts.get("regulation") or {}).get(
        "institutional_systems")
        or (R.get("utility") or {}).get("institutional") or [])
    inst_text = (
        f"A water system is mapped here ({utility_name(institutional[0])}) "
        "but it looks like an institution's own system (a prison, school or "
        "base), not a utility that sells connections, so it isn't counted "
        "as public water." if institutional and not systems else None)
    if systems:
        pws_matches = [area for area in regulation.get(
            "pws_service_areas", []) if area.get("name") == systems[0]]
        boundary_notes = ([
            "TWDB public-water service boundaries are system-reported and "
            "may not show every current water line."
        ] if pws_matches else [])
        road = (R.get("checks") or {}).get("road") or {}
        no_road = road.get("fronts_road") is False
        a = _answer(
            q, "check",
            f"{utility_name(systems[0])}'s service area covers this point; "
            "ask whether a line reaches the tract.",
            [("No public road is mapped at the tract, so a water line would "
              "probably have to be extended to reach it, at the buyer's "
              "cost. That isn't priced here.") if no_road else None,
             "Being inside a utility's service area doesn't guarantee a "
             "connection: ask the utility whether there's a line nearby, "
             "what the tap and impact fees are, and how long it takes.",
             *boundary_notes,
             *[
                 (f"TWDB boundary status: {area['status']}."
                  if area.get("status") else "")
                 + (f" Last reported survey: {area['survey_year']}."
                    if area.get("survey_year") else "")
                 + (f" Boundary source: {area['source']}."
                    if area.get("source") else "")
                 for area in pws_matches
             ],
             ("If you'd rather drill: " + well_text[0].lower() + well_text[1:])
             if well_text else None, cost_text], tab="Water")
        a["opportunity"] = (
            f"Public water: {utility_name(systems[0])} is mapped as serving "
            "this area, so you may not need a well")
        return a
    if not service_areas_loaded:
        return _answer(
            q, "unknown",
            "Public water service coverage wasn't available to check.",
            ["No public water boundary data is loaded for this location. "
             "Ask the county or nearby utilities whether a connection is "
             "possible before assuming a private well is required.",
             ("Nearby wells: " + well_text) if well_text else None,
             cost_text], tab="Water")
    if not enough:
        return _answer(
            q, "unknown",
            "No public water service area is mapped here, and too few "
            "nearby wells to judge a private well.",
            [inst_text,
             "A missing mapped service area does not prove that no utility "
             "can serve the tract. Confirm with nearby providers. Ask two "
             "local well drillers what they find in this area before "
             "you buy. Widening the well search in the sidebar may help.",
             cost_text], tab="Water")
    status = "check"
    headline = ("With a private well, but nearby wells produce little water."
                if low_yield else
                "Probably with a private well, but nearby data is limited."
                if small else
                "A private well may work; no public water service area is "
                "mapped here.")
    a = _answer(q, status, headline,
                [inst_text, "A missing mapped service area does not prove that no "
                 "utility can serve the tract; confirm locally.",
                 well_text, low_yield, small, dry_text, cost_text],
                tab="Water")
    if low_yield:
        a["risk_text"] = ("Low well yield: nearby wells typically produce "
                          f"about {facts['yield_gpm']:,.0f} gallons a minute")
    elif dry_high:
        # Passed the statistical test (see dry_more_common): say it in the
        # verdict's risk list, not only in the card's details.
        one_in = round(1 / facts["dry_rate"]) if facts["dry_rate"] else None
        a["risk_text"] = (
            f"Dry holes run about {facts['dry_rate']:.1%} nearby"
            + (f" (about 1 well in {one_in})" if one_in and one_in > 1
               else "")
            + f", against {facts['state_dry_rate']:.1%} statewide")
    return a


def water_quality_answer(facts, R=None):
    q = "Is the water safe to drink?"
    f = site_report.quality_finding(facts)
    systems = ((facts.get("regulation") or {}).get("systems")
               or ((R or {}).get("utility") or {}).get("inside") or [])
    status, headline, details = f["status"], f["headline"], f["details"]
    if systems:
        # These are results from private wells nearby, not from the
        # treated water a utility delivers: on public water they say
        # nothing is wrong, so they never rate as a problem.
        name = utility_name(systems[0])
        if status == "problem":
            status = "check"
        headline = ("Nearby private wells: " + headline[0].lower()
                    + headline[1:])
        details = [f"These lab results are from private wells nearby. If "
                   f"you connect to {name}, ask the utility for its annual "
                   "water quality report; the well results don't describe "
                   "treated public water."] + list(details)
    return _answer(q, status, headline, details, tab="Water")


def water_future_answer(facts):
    q = "Will the water last?"
    trend = facts.get("trend")
    if not trend:
        M = facts.get("monitoring") or {}
        aquifers = M.get("aquifers") or []
        where = f" in the {and_list(aquifers)}" if aquifers else ""
        if M.get("chart_wells"):
            headline = f"Too few monitored wells{where} to call a trend."
        else:
            headline = f"No long-term monitored wells{where} nearby."
        details = []
        if M.get("other_wells"):
            details.append(
                f"{plural(M['other_wells'], 'monitored well')} in other "
                f"aquifers ({and_list(M['other_aquifers'])}) "
                f"{word(M['other_wells'], 'is', 'are')} within "
                f"{M['search_mi']:g} mi, but "
                f"{word(M['other_wells'], 'it doesn’t', 'they don’t')} track"
                " the water a well here would draw.")
        # New-well reports can't settle it, but a big change is worth
        # saying, with both readings of it.
        details.append(facts.get("new_well_note"))
        details.append(water_context.monitoring_rule_text(
            M.get("search_mi")))
        details.append("Ask the groundwater district whether levels are "
                       "falling in this area.")
        return _answer(q, "unknown", headline, details, tab="Water")
    # One finding: the monitored trend decides; when new-well reports moved
    # much more, say so here and why they differ.
    details = [trend["detail"]]
    margin = facts.get("margin_years")
    if trend["kind"] in ("falling", "mixed") and margin and margin < 100:
        details.append(
            f"At about {facts['monitored']['rate_ft_per_year']:.1f} ft a "
            f"year, a typical well here would reach its bottom in roughly "
            f"{margin:,.0f} years, sooner for the pump; deepening a well "
            "costs money.")
    details.append(facts.get("new_well_note"))
    if trend["kind"] == "mixed" or facts.get("new_well_note"):
        details.append("Ask the groundwater district how levels are moving "
                       "in the aquifer your well would tap.")
    a = _answer(q, trend["status"], trend["headline"], details, tab="Water")
    if trend["kind"] == "falling":
        # The verdict list should say how far, not repeat "falling".
        a["risk_text"] = (
            f"Water levels are falling: nearby monitored wells are typically "
            f"{abs(trend['change_ft']):,.0f} ft deeper than in 2001–2010 "
            f"({trend['declined_share']:.0%} of {trend['wells']} declined), "
            "so a well here may need to go deeper over time")
    return a


def septic_answer(R):
    q = "Will it take a septic system?"
    rules = R["septic_rules"] or {}
    min_lot = rules.get("min_lot_private_well")
    soils = R["soils"]
    lot_text = (f"Each homesite with its own well and septic needs at least "
                f"{_acres(min_lot)}"
                + (" under the county's rules." if rules.get("local")
                   else " under state rules.")
                if min_lot else None)
    agent_text = f"Septic permits: {_septic_agent(R)}."
    if not soils:
        soil_test = ("A licensed site evaluator's soil test decides what "
                     "system you can use.")
        if R.get("soils_error") or R.get("parcel_error"):
            service = ("the USDA soil survey service" if R.get("soils_error")
                       else "the statewide parcel service (soils need the "
                            "tract outline)")
            return buyer_checks.failed_answer(
                _answer, q, "soils for septic", service, None,
                [lot_text, soil_test, agent_text], tab="Septic & soils")
        reason = ("No mapped tract outline here, so soils weren't checked."
                  if not (R["parcel"] or {}).get("rings") else
                  "The soil survey has no ratings for this tract.")
        return _answer(q, "unknown", reason, [lot_text, soil_test,
                                              agent_text],
                       tab="Septic & soils")
    summary = soils["summary"]
    cfg = load_config(ROOT / "config/checks.yaml")["septic"]
    unrated = summary.get("Not rated", 0)
    city = ((R.get("checks") or {}).get("city") or {}).get("inside_city")
    # Inside a city, sewer may serve the lot: ask before assuming septic.
    sewer = (f"Inside the city limits of {city}: ask the city whether "
             "city sewer serves this lot. If it does, you may not need "
             "septic at all." if city else None)
    if 1 - unrated < cfg["min_rated_share"]["value"]:
        # Most of the tract has no septic rating: that's not "workable".
        return _answer(
            q, "unknown",
            "The soil survey has no septic rating for most of this tract.",
            [sewer, f"{unrated:.0%} of the tract has no septic rating. Ask "
             "the county's authorized agent for septic what is allowed "
             "here; a licensed site evaluator's soil test decides what "
             "system you can use.", lot_text, agent_text],
            tab="Septic & soils")
    very = summary.get("Very limited", 0)
    ok = summary.get("Not limited", 0) + summary.get("Somewhat limited", 0)
    reasons = [plain_reason(r) for r, s in soils["reasons"] if s >= 0.1][:3]
    why = f" ({', '.join(reasons)})" if reasons else ""
    unrated_line = (f"{unrated:.0%} of the tract has no septic rating, so "
                    "that part is unknown." if unrated >= 0.1 else None)
    if very >= 0.5:
        a = _answer(
            q, "check",
            ("Ask the city whether sewer serves this lot; if not, "
             "probably an engineered septic system." if city else
             "Yes, but probably an engineered system, not a basic one."),
            [sewer,
             f"{very:.0%} of the soil is rated poor for a standard drain "
             f"field{why}. Engineered systems (aerobic, drip, low-pressure) "
             "typically cost more to install and need a maintenance "
             "contract.", unrated_line, lot_text, agent_text],
            tab="Septic & soils")
        if not city:
            a["risk_text"] = (
                f"Probably an engineered septic system: {very:.0%} of the "
                "soil is rated poor for a basic drain field, which usually "
                "costs more to install and needs a maintenance contract")
        return a
    if ok < cfg["min_ok_share"]["value"]:
        return _answer(
            q, "check", "The septic outlook is unclear: little of the soil "
            "is rated fair or good.",
            [sewer, f"Only {ok:.0%} of the tract is rated fair or good for "
             f"a drain field; {very:.0%} is rated poor{why}. "
             + (unrated_line or "") + " A licensed site evaluator's soil "
             "test decides what system you can use.", lot_text,
             agent_text], tab="Septic & soils")
    return _answer(
        q, "good", "The soils look workable for septic.",
        [sewer, f"{ok:.0%} of the soil is rated fair or good for a drain "
                f"field{why}.", unrated_line, lot_text, agent_text],
        tab="Septic & soils")


def steep_side(terrain, pct=15, cfg=None):
    """Which side of the tract the ground steeper than pct% is on
    ("west", "northwest", ...), read from the slope grid inside the tract:
    a side is named when at least slopes.steep_side_share of the steep
    cells lie in that half of the tract (split at the tract's center).
    None when there's no grid or the steep ground is spread out."""
    import numpy as np
    grid = (terrain or {}).get("slope_grid")
    if grid is None:
        return None
    grid = np.asarray(grid, dtype=float)
    inside = np.isfinite(grid)
    steep = inside & (np.nan_to_num(grid) > pct)
    if not steep.any():
        return None
    rows, cols = np.indices(grid.shape)
    x, y = cols - cols[inside].mean(), rows[inside].mean() - rows  # y: north
    need = (cfg or load_config())["slopes"]["steep_side_share"]["value"]
    n = steep.sum()

    def side(values, positive, negative):
        if (values[steep] > 0).sum() >= need * n:
            return positive
        if (values[steep] < 0).sum() >= need * n:
            return negative
        return ""
    name = side(y, "north", "south") + side(x, "east", "west")
    return name or None


def slope_line(terrain, homesite=None):
    """(issue for the headline or None, sentence) for the slope check: the
    steep share and the slope it's measured against, where on the tract
    the steep part is when the grid shows it, and the largest flat
    building area."""
    share = terrain["steep_share"]
    kind = slope_class(share)
    relief = f"{terrain['relief_ft']:,.0f} ft of relief"
    if kind not in ("steep", "very_steep"):
        return None, f"Mostly gentle ground ({relief})."
    pct = 30 if kind == "very_steep" else 15
    side = steep_side(terrain, pct)
    where = (f", mostly on the {side} side" if side else
             ", spread across the tract")
    text = (f"{share[pct]:.0%} of the tract is steeper than {pct}% slope"
            f"{where} ({relief}). "
            + ("That's too steep for a standard septic field and costly to "
               "build on" if kind == "very_steep" else
               "Pick the house site carefully and expect extra site work"))
    if homesite and homesite.get("found"):
        flat = load_config()["homesite"]["max_slope_pct"]["value"]
        text += (f"; the largest area under {flat:g}% slope and out of the "
                 f"floodplain is about {homesite['area_acres']:,.1f} acres")
    elif homesite and homesite.get("found") is False:
        text += ("; no flat, flood-free area big enough for a house pad was "
                 "found")
    word_ = "very steep ground" if kind == "very_steep" else "steep ground"
    return f"{word_} ({share[pct]:.0%} over {pct}% slope)", text + "."


def pct_text(share):
    """A share as a percent that never rounds a real share down to 0%."""
    return "less than 1%" if 0 < share < 0.005 else f"{share:.0%}"


def flood_free_site(R):
    """Acres of the best flood-free, gentle-slope building area, when it is
    big enough for a house, well and septic (config/checks.yaml); else 0.
    Small tracts only need half their area."""
    site = R.get("homesite") or {}
    if not site.get("found"):
        return 0.0
    cfg = load_config(ROOT / "config/checks.yaml")["flood"]
    need = cfg["building_site_min_acres"]["value"]
    acres = R.get("parcel_acres") or R.get("mapped_acres")
    if acres:
        need = min(need, acres / 2)
    area = site.get("area_acres") or 0.0
    return area if area >= need else 0.0


def flood_level(sfha, site_acres, site_known=True):
    """"problem" only for hard evidence: at least half the tract in the
    floodplain AND no flood-free building area of house size. Any other
    floodplain share is something to look into."""
    cfg = load_config(ROOT / "config/checks.yaml")["flood"]
    if (sfha >= cfg["deal_killer_share"]["value"] and not site_acres
            and site_known):
        return "problem"
    return "check"


def land_risks_answer(R):
    q = "Flood, slopes, pipelines?"
    flood, constraints, terrain = R["flood"], R["constraints"], R["terrain"]
    if R.get("parcel_error"):
        return buyer_checks.failed_answer(
            _answer, q, "flood zones, pipelines and slopes",
            "the statewide parcel service", None,
            ["Every land check needs the tract outline, so none of them ran.",
             "Reload in a minute, or search an address on the tract."],
            tab="Flood, slopes & pipelines")
    if not R["parcel"] or not R["parcel"].get("rings"):
        return _answer(q, "unknown",
                       "No mapped tract outline here, so the land itself "
                       "can't be checked.",
                       ["Search an address on the tract, or click inside it "
                        "on a map."], tab="Flood, slopes & pipelines")
    worst = "good"
    lines = []
    lead = []  # sentences about what the headline names: shown first
    issues = []  # short names of what was found, for the headline
    lost = []  # [(what, service)] for lookups that couldn't run
    site_phrase = ""  # flood-free building area, for a floodplain-only card

    def bump(level, issue=None):
        nonlocal worst
        order = ["good", "unknown", "check", "problem"]
        if order.index(level) > order.index(worst):
            worst = level
        if issue:
            issues.append(issue)

    if not flood or flood.get("error"):
        bump("unknown")
        lost.append(("flood zones", "FEMA's flood map"))
    elif not flood.get("mapped"):
        bump("check", "flood risk is unmapped")
        lead.append("FEMA has no digital flood map here. Unmapped doesn't "
                    "mean safe — ask the county where water collects.")
    else:
        sfha, way = flood.get("sfha_share", 0), flood.get("floodway_share", 0)
        if sfha > 0:
            site = flood_free_site(R)
            level = flood_level(sfha, site,
                                bool(R.get("terrain")))
            named = (f"{pct_text(sfha)} of the tract in the 100-year "
                     "floodplain" + (" (some floodway)" if way > 0 else ""))
            site_phrase = (", with a flood-free building area of about "
                           f"{site:,.1f} acres outside it" if site else "")
            bump(level, named)
            lead.append(
                f"{pct_text(sfha)} of the tract is in the 100-year "
                "floodplain"
                + (f", including {pct_text(way)} in the floodway, where "
                   "building is generally off-limits" if way > 0 else "")
                + ". Building there needs a floodplain permit and raised "
                  "floors, and lenders require flood insurance."
                + (f" The best flood-free, gentle-slope building area we "
                   f"found is about {site:,.1f} acres, so flood doesn't "
                   "rule out building on this tract." if site else
                   " We found no flood-free building area of the size "
                   "needed for a house, well and septic."
                   if level == "problem" else ""))
        else:
            lines.append("None of the tract is in FEMA's 100-year "
                         "floodplain.")
    if not constraints or constraints.get("error"):
        bump("unknown")
        lost.append(("pipelines", "the Railroad Commission's pipeline map"))
    if constraints and not constraints.get("error"):
        crossing = constraints.get("crossing") or []
        if crossing:
            bump("check", "a pipeline crosses it" if len(crossing) == 1
                 else f"{len(crossing)} pipelines cross it")
            feet = constraints["pipeline_feet_inside"]
            what = sorted({(p.get("commodity") or "pipeline").lower()
                           for p in crossing})
            lead.append(
                f"{plural(len(crossing), 'pipeline')} "
                f"{word(len(crossing), 'crosses', 'cross')} the tract (about "
                f"{feet:,.0f} ft; {', '.join(what)}). You can't build on the "
                "easement, and the operator can enter to maintain it.")
        if constraints.get("horizontal_under"):
            bump("check", "oil or gas well paths run under it")
            n = constraints["horizontal_under"]
            lead.append(f"{plural(n, 'horizontal oil or gas well path')} "
                        f"{word(n, 'runs', 'run')} under the tract.")
        if not crossing and not constraints.get("horizontal_under"):
            lines.append("No mapped pipelines cross it.")
    if terrain:
        issue, text = slope_line(terrain, R.get("homesite"))
        if issue:
            bump("check", issue)
            lead.append(text)
        else:
            lines.append(text)
    elif R.get("terrain_error"):
        bump("unknown")
        lost.append(("slopes", "the USGS elevation service"))
    else:
        bump("unknown")
        lines.append("No elevation data inside this tract.")
    if lost:
        names = and_list([n for n, _ in lost])
        services = and_list([svc for _, svc in lost])
        sentence = buyer_checks.failure_sentence(services)
        if worst in ("check", "problem"):
            # A real finding stands; what couldn't run is said first.
            lead.insert(0, f"**Couldn't check** {names}: {sentence}")
        else:
            card = buyer_checks.failed_answer(
                _answer, q, names, services, None, lines,
                tab="Flood, slopes & pipelines")
            if lead:
                card["details"] = lead + card["details"]
            return card
    headline = {"good": "Nothing major found in the maps we checked.",
                "check": "Some land constraints to look into.",
                "problem": "A significant share of the land is constrained.",
                "unknown": "Partly checked."}[worst]
    if issues and worst in ("check", "problem"):
        named = and_list(issues)
        headline = named[0].upper() + named[1:] + (
            site_phrase if len(issues) == 1 else "") + "."
    # What the headline names comes first, so the card never hides it
    # under "More".
    card = _answer(q, worst, headline, lead + lines,
                   tab="Flood, slopes & pipelines")
    # One line per issue the headline names stays visible (up to 3).
    card["shown"] = min(3, max(SHOWN_DETAILS, len(lead)))
    if lost:
        card["failed"] = True
    return card


def minerals_answer(facts, R):
    q = "Oil, gas and mineral rights?"
    oil_gas = facts.get("oil_gas")
    # No constraints because there is no tract outline is absence of data; a
    # failed lookup (error, or the parcel service down) is a failure.
    wells_unchecked = bool(R.get("parcel_error")
                           or (R["constraints"] or {}).get("error"))
    under = ((R["constraints"] or {}).get("horizontal_under") or 0
             if not wells_unchecked else 0)
    severed = ("In Texas the minerals are often owned separately from the "
               "land, and the mineral owner can use the surface reasonably to "
               "drill. Only a title search tells you who owns them.")
    if not oil_gas:
        return buyer_checks.failed_answer(
            _answer, q, "oil and gas wells",
            "the Railroad Commission's well map", None,
            ["Until it runs, assume there may be wells, pipelines or "
             "disposal wells nearby and check the Railroad Commission's "
             "public map.", severed], tab="Flood, slopes & pipelines")
    counts = oil_gas["counts"]
    active = (counts.get("Oil or gas (incl. shut-in)", 0)
              + counts.get("Permitted location", 0))
    injection = counts.get("Injection / disposal", 0)
    miles = oil_gas["miles"]
    if active or injection or under:
        parts = []
        if active:
            parts.append(plural(active, "active or permitted oil/gas well"))
        if injection:
            parts.append(f"{plural(injection, 'injection/disposal well')} "
                         f"(nearest"
                         f" {oil_gas['nearest_injection_mi']} mi)")
        return _answer(
            q, "check", "There's oil and gas activity nearby.",
            [f"Within {miles:.0f} mi: " + "; ".join(parts) + "."
             + (f" {plural(under, 'horizontal well path')} "
                f"{word(under, 'runs', 'run')} under the tract."
                if under else ""), severed], tab="Flood, slopes & pipelines")
    total = oil_gas["total"]
    quiet = (f"No active wells within {miles:.0f} mi"
             + (f" ({total:,} old, plugged or dry holes)." if total else "."))
    if wells_unchecked:
        # Nearby wells are known, but whether horizontal wells run under the
        # tract (same Railroad Commission service as pipelines) is not.
        return buyer_checks.failed_answer(
            _answer, q, "horizontal well paths under the tract",
            "the Railroad Commission's well-path map", None,
            [quiet, severed], tab="Flood, slopes & pipelines")
    return _answer(
        q, "good", "Little or no oil and gas activity nearby.",
        [quiet, severed], tab="Flood, slopes & pipelines")


def _limit_text(info):
    binding = info["binding"]
    return f"set by {binding}" if binding.startswith("your") \
        else f"limited by the {binding}"


def frontage_line(f, acreage_lots=None):
    """Rough lot count along existing road frontage, or None."""
    if not f:
        return None
    low_ft, high_ft = f["per_lot_ft"]
    if f["total_ft"] < 1:
        return ("Without new roads: the tract has no mapped road frontage, "
                "so splitting it would need an access easement or a new "
                "road (rough).")
    fewest, most = f["lots_fewest"], f["lots_most"]
    count = (f"{most:,}" if fewest == most else f"{fewest:,}–{most:,}")
    per_lot = (f"{low_ft:,.0f}" if round(low_ft) == round(high_ft)
               else f"{low_ft:,.0f}–{high_ft:,.0f}")
    text = (f"Without new roads: about {f['total_ft']:,.0f} ft of road "
            f"frontage fits {count} {word(most, 'lot')} at "
            f"{per_lot} ft per lot (rough; county rules vary)")
    only = f.get("lots_by_frontage_only", most)
    if only > most:
        return (text + f". Frontage alone would fit {only:,}, but the "
                "lot-size rules cap the tract at "
                f"{most:,}.")
    if acreage_lots is not None and fewest >= acreage_lots:
        return text + ", so frontage isn't the limit here."
    return text + "."


LOT_COUNT_CAP = 100


def lot_count_text(low, high):
    """'about 3–4', 'up to 4', or 'more than 100' on very large tracts,
    where an exact ceiling reads as false precision."""
    if high > LOT_COUNT_CAP:
        return f"more than {LOT_COUNT_CAP:,}"
    if low < high:
        return f"about {low:,}–{high:,}"
    return f"up to {high:,}"


def lot_assumptions_text(private, low):
    """The assumptions behind the homesite range, in one sentence."""
    if not low:
        return None
    parts = [f"the high end keeps {1 - private['usable_acres'] / private['gross_acres']:.0%}"
             " of the land for roads" if private["gross_acres"]
             and private["usable_acres"] < private["gross_acres"] else
             "the high end assumes lots along existing roads"]
    parts.append(f"the low end keeps {low['roads_share']:.0%} for new roads "
                 "and right-of-way")
    if low.get("engineered") is not False and \
            low["lot_acres"] <= private["lot_acres"] + 1e-9:
        parts.append(f"the {private['lot_acres']:,.1f}-acre lot already has "
                     "room for an engineered septic spray area "
                     f"({low['engineered_lot_acres']:,.2f} acres needed)")
    if low.get("engineered") is not False and \
            low["lot_acres"] > private["lot_acres"] + 1e-9:
        why = ("the soils point to an engineered septic system"
               if low.get("engineered") else
               "the soils weren't checked, so an engineered septic system "
               "is possible")
        parts.append(
            f"and, because {why}, uses {low['engineered_lot_acres']:,.2f}-acre"
            " lots, big enough for a spray field and the state's setbacks "
            "from the well and lot lines (30 TAC §285.91 Table X; 16 TAC "
            "§76.100)")
    return ("Assumptions: " + "; ".join(parts) + ". Setbacks, road layout "
            "and the county's plat rules decide the real number.")


def site_blocked(R):
    """Why this isn't a tract check yet, or None: the point isn't inside a
    parcel (it may be open water or a road), or the parcel record contradicts
    itself. Entering the acreage by hand clears it: the buyer then names the
    tract. Returns {"kind", "headline", "text"}."""
    if R.get("lots_ready"):
        return None
    if R.get("parcel_error"):
        # The parcel service failed, so the tract's size and outline are
        # unknown: priced from a bare point the numbers would read as a
        # tract estimate.
        return {"kind": "service",
                "headline": "Couldn't check the parcel: the statewide "
                            "parcel service didn't respond. Try again in a "
                            "minute.",
                "text": "The statewide parcel service didn't respond, so "
                        "the tract's size and outline are unknown. Checks "
                        "that need them (flood, soils, slopes, pipelines, "
                        "road frontage) were not run, and no cost is "
                        "shown. Reload in a minute, or enter the acreage "
                        "from the listing, plat or survey."}
    if R.get("parcel_suspect"):
        return {"kind": "record",
                "headline": "This parcel record looks wrong, so nothing is "
                            "counted from it.",
                "text": f"This parcel record looks wrong: "
                        f"{R['parcel_suspect']}. We haven't counted "
                        "homesites or priced the site from it. Enter the "
                        "acreage from the listing, plat or survey, and "
                        "confirm the boundary with the appraisal district."}
    water = (R.get("checks") or {}).get("water") or {}
    if R.get("no_parcel") and water.get("in_water"):
        label = water.get("name") or f"a {water['kind']}"
        return {"kind": "water",
                "headline": f"This point is in open water ({label}), not "
                            "on land.",
                "text": f"This point falls inside {label} on the USGS water "
                        "map, and it isn't inside any parcel. Nothing "
                        "here can be built on, so no checks were priced "
                        "and no cost is shown. If you meant land on the "
                        "shore, click on the land or search the address."}
    if R.get("no_parcel"):
        return {"kind": "none",
                "headline": "This point isn't inside a parcel, so this "
                            "isn't a tract check.",
                "text": "This point isn't inside a parcel on the state "
                        "parcel map. It may be open water, a road or "
                        "right-of-way, or land the map doesn't cover. "
                        "Checks that need a tract outline (flood, soils, "
                        "slopes, pipelines, road frontage) were not run, "
                        "and no cost is shown. Search an address on the "
                        "tract, click inside it on the map, or enter its "
                        "acreage."}
    return None


def _building_on_record(R):
    """The appraisal record shows buildings (improvement value at or above
    the cost estimate's threshold): a house is probably already there."""
    value = (R.get("parcel") or {}).get("improvement_value")
    floor = load_config()["existing_buildings"]["improvement_value_min"][
        "value"]
    return bool(value and value >= floor)


def _exclusions_text(R, acres):
    """What took buildable ground away, in words (flood, pipelines, slopes)."""
    parts = []
    if (R.get("sfha_used") or 0) > 0.005:
        parts.append(f"{pct_text(R['sfha_used'])} is in the 100-year "
                     "floodplain")
    if (R.get("easement_acres") or 0) >= 0.05:
        parts.append(f"{R['easement_acres']:,.1f} acres are pipeline "
                     "easements")
    if (R.get("steep_used") or 0) > 0.005:
        parts.append(f"{pct_text(R['steep_used'])} is too steep")
    return and_list(parts)


def no_lots_reason(R, private, has_water):
    """(headline, status, explanation) when no lot fits on a well and
    septic. Three different situations, kept apart: no buildable ground
    left after flood, pipelines or slopes; a tract smaller than the lot
    minimum (a single existing lot, which matters mainly if you divide it);
    and a tract right at the minimum that our road allowance rounds down.
    Never "problem" when public water serves it or buildings are on
    record."""
    acres = R["inputs"]["acres"] or R["parcel_acres"]
    need = private["lot_acres"]
    buildable = R["buildable"]
    built = _building_on_record(R)
    softener = has_water or built
    note = (" Buildings are already on record, so a house probably "
            "exists." if built else "")
    if acres >= need and buildable < min(need, acres * 0.5):
        left = (f"about {buildable:,.1f} acres" if buildable >= 0.05
                else "no ground")
        gone = _exclusions_text(R, acres)
        return ("No buildable ground is left after "
                + ("flood, pipelines and slopes" if not gone else gone)
                + ".",
                "check" if softener else "problem",
                f"The tract is {acres:,.1f} acres, but "
                + (f"{gone}, " if gone else "")
                + f"leaving {left}. A homesite with its own well and "
                f"septic needs about {need:,.1f} acres of buildable "
                "ground." + note
                + (" Public water serves the area, which changes the "
                   "septic and lot-size picture; ask the utility."
                   if has_water else ""))
    if acres >= need:
        return ("About one homesite: the tract is right at the minimum "
                "lot size.", "check",
                f"The tract is {acres:,.1f} acres and a homesite with its "
                f"own well and septic needs {need:,.1f} acres. Our count "
                "keeps part of the land for roads, which rounds it down to "
                "none; a single house on the whole tract is a question "
                "for the county's septic office." + note)
    return (f"A single lot under the {need:,.1f}-acre minimum for its own "
            "well and septic.", "check",
            f"This tract is {acres:,.2f} acres. Lots of this size need "
            f"{need:,.1f} acres with a well and septic. That matters mainly "
            "if you want to divide it; whether one house can be permitted "
            "on an existing lot is for the septic permitting office"
            + (" and the water utility" if has_water else "")
            + " to say." + note)


def lots_answer(R, checks=None):
    q = "How many homesites could it hold?"
    blocked = site_blocked(R)
    if blocked and blocked["kind"] == "record":
        a = _answer(q, "unknown", blocked["headline"], [blocked["text"]],
                    tab="Lots & water systems")
        a["acres_input"] = True
        return a
    city = ((checks or {}).get("city") or {}).get("inside_city")
    if city:
        lines = [f"Inside {city}'s city limits, the city's land-use, "
                 "subdivision and utility rules decide lot sizes and how "
                 "many homes are allowed, not the rural well and septic "
                 "minimums. Texas cities regulate land use in different "
                 "ways (some, like Houston, have no zoning ordinance), so "
                 "ask the city's planning office what applies."]
        if R["lots_ready"]:
            lines.append(f"For reference, under rural rules: "
                         f"{plural(R['private']['max_lots'], 'lot')} on wells and "
                         f"septic, {R['public']['max_lots']:,} on public "
                         "water.")
        a = _answer(q, "check",
                    "City land-use and development rules decide this.",
                    lines,
                    tab="Lots & water systems")
        a["acres_input"] = not R["parcel_acres"]
        return a
    if not R["lots_ready"] and R.get("parcel_error"):
        a = buyer_checks.failed_answer(
            _answer, q, "how many homesites",
            "the statewide parcel service", None,
            ["Without the parcel record the tract size is unknown. Enter "
             "the acreage below (from the listing, plat or survey) or "
             "reload in a minute."], tab="Lots & water systems")
        a["acres_input"] = True
        return a
    if not R["lots_ready"]:
        a = _answer(q, "unknown", "Enter acreage to estimate homesites.",
                    ["No parcel record was found at this point, so the "
                     "tract size is unknown. Enter it below (from the "
                     "listing, plat or survey)."], tab="Lots & water systems")
        a["acres_input"] = True
        return a
    private, public = R["private"], R["public"]
    low = R.get("private_low") or {}
    n_low = min(low.get("max_lots", private["max_lots"]),
                private["max_lots"])
    acres = R["inputs"]["acres"]
    has_water = bool((R["utility"] or {}).get("inside"))
    count = lot_count_text(n_low, private["max_lots"])
    cite = (f" ({private['binding_cite']})" if private.get("binding_cite")
            else "")
    if private["max_lots"]:
        if private["max_lots"] > LOT_COUNT_CAP:
            size = (f"{word(private['max_lots'], 'lot')}, each at least "
                    f"{private['lot_acres']:,.1f} acres. ")
        else:
            size = (f"{word(private['max_lots'], 'lot')}. At most "
                    f"{plural(private['max_lots'], 'lot')} of "
                    f"{private['lot_acres']:,.1f} acres. ")
        lines = [
            f"On private wells and septic: **{count}** " + size
            + private["binding_text"] + cite,
            lot_assumptions_text(private, low)]
    else:
        lines = [f"On private wells and septic: none. A lot needs at least "
                 f"{private['lot_acres']:,.1f} acres. "
                 + private["binding_text"] + cite]
    if has_water or public["max_lots"] != private["max_lots"]:
        lines.append(
            f"On public water: up to **{public['max_lots']:,}** "
            f"{word(public['max_lots'], 'lot')} of "
            f"{public['lot_acres']:,.1f} acres"
            + ("" if has_water else " (if a utility would serve it)") + ".")
    if R["buildable"] < acres - 0.05:
        lines.append(f"Counts use {R['buildable']:,.1f} buildable acres "
                     f"after flood zone, steep slopes and pipeline easements.")
    frontage_text = frontage_line(R.get("frontage"), private["max_lots"])
    if frontage_text and private["max_lots"] >= 2:
        lines.append(frontage_text)
    if private["max_lots"] == 0:
        lines.append("A lot platted before today's rules may be treated "
                     "differently; ask the septic permitting office.")
    if R["district_name"] and not R["district"]:
        lines.append(f"{R['district_name']}'s well rules aren't in our "
                     "dataset yet, so district limits aren't applied.")
    if private["max_lots"] > LOT_COUNT_CAP:
        lines.append("At this size the count only matters if you plan to "
                     "subdivide. For one ranch or home, the questions "
                     "that decide the tract are water, access and septic.")
    if private["max_lots"] >= 2:
        lines.append("This is a ceiling, not a plan for one home: it applies "
                     "the lot size from the groundwater district and septic "
                     "rules, not county or city platting rules, setbacks or "
                     "road layout.")
        lines.append("Splitting land usually means a county plat, and the "
                     "county can require a water availability study.")
    n = private["max_lots"]
    risk = None
    if n:
        headline = (f"{count[0].upper() + count[1:]} homesites on wells and "
                    "septic, as a ceiling." if n > 1 else
                    "One homesite on a well and septic.")
        unknown_water = R.get("water_unknown")
        rules_missing = bool(R["district_name"] and not R["district"])
        # Lot potential is upside; it's a risk only when a real limit
        # applies to it, or when what the count rests on is unconfirmed.
        if rules_missing or unknown_water:
            status = "check"
            caveats = []
            if unknown_water:
                caveats.append("there are too few nearby wells to know "
                               "water is available")
            if rules_missing:
                caveats.append(f"{R['district_name']}'s well rules aren't "
                               "in our data")
            if n > 1:
                headline = (headline[:-1] + ", but that's a ceiling: "
                            + and_list(caveats) + ".")
            else:
                headline = (headline[:-1] + ", if " + (
                    "water can be found and " if unknown_water else "")
                    + "a well is allowed here.")
            if rules_missing:
                risk = (f"{R['district_name']}'s well rules aren't in our "
                        "dataset, so "
                        + ("the lot count may be high." if n > 1 else
                           "confirm a new home well is allowed here.")
                        + (" Water is also unconfirmed: too few nearby "
                           "wells." if unknown_water else ""))
            else:
                risk = ("water is unconfirmed here (too few nearby wells), "
                        "so the count is a ceiling." if n > 1 else
                        "confirm water is available and a new home well is "
                        "allowed here.")
        else:
            # A count is an estimate, not a pass: nothing to flag here.
            status = "info"
    elif has_water and public["max_lots"]:
        headline = ("Too small for its own well and septic, but it could "
                    "work on public water.")
        status = "check"
    else:
        headline, status, why = no_lots_reason(R, private, has_water)
        lines.insert(0, why)
    a = _answer(q, status, headline, lines, tab="Lots & water systems")
    a["acres_input"] = not R["parcel_acres"]
    skipped = [name for name, key in (("flood zones", "flood"),
                                      ("pipelines", "constraints"))
               if (R.get(key) or {}).get("error")]
    if R.get("terrain_error"):
        skipped.append("slopes")
    if R.get("parcel_error"):
        skipped = ["flood zones", "pipelines", "slopes"]
    if skipped:
        # The count subtracts flood, steep ground and pipeline easements;
        # without them it can be too high.
        buyer_checks.note_failed(
            a, f"{and_list(skipped)}, so this count doesn't subtract "
               f"{'them' if len(skipped) > 1 else 'it'} and may be too "
               "high. Try again in a minute.")
    if risk:
        a["risk_text"] = risk
    if n >= 2:
        f = R.get("frontage")
        along_road = (f" — about {f['lots_most']:,} along existing road "
                      "frontage without new roads"
                      if f and 0 < f["lots_most"] < n else "")
        # Same caveat as the card: without the district's rules the count
        # may be high.
        caveat = ((f"{R['district_name']}'s well rules aren't in our "
                   "data, so it may be high")
                  if R["district_name"] and not R["district"] else
                  "water is unconfirmed here, so it may be high"
                  if R.get("water_unknown") else "see Lots & water systems")
        a["opportunity"] = (f"Room for {count} homesites on wells and "
                            f"septic{along_road} (rough count; {caveat})")
    elif has_water and public["max_lots"] >= 2:
        a["opportunity"] = (f"Room for up to {public['max_lots']:,} "
                            "homesites on public water (rough count)")
    return a


def edwards_finding(R):
    lots = (R["private"] or {}).get("max_lots") if R["lots_ready"] else None
    return edwards.assess(R.get("edwards_shares") or {},
                          R["inputs"]["acres"] or R["parcel_acres"], lots,
                          R["county"])


def edwards_answer(R):
    finding = edwards_finding(R)
    if not finding:
        return None
    lines = [text + (f" ({cite})" if cite else "")
             for text, cite in finding["lines"]]
    return _answer("Edwards Aquifer rules?", finding["status"],
                   finding["headline"], lines, tab="Rules & contacts")


def water_unknown(facts, R):
    """No public water here and too few nearby wells to judge a private
    well: whether a homesite can get water at all is unconfirmed."""
    systems = ((facts.get("regulation") or {}).get("systems")
               or (R.get("utility") or {}).get("inside") or [])
    enough = facts["reports"] >= 10 and facts["level_ft"] is not None
    return not systems and not enough


WELL_ONLY_CARDS = ("Is the water safe to drink?", "Will the water last?")


def demote_well_cards(answers, facts, R):
    """Inside a public water system's service area, the private-well cards
    (nearby well lab results, monitored well levels) only matter if the
    utility can't serve the tract and the buyer drills. When they have no
    data they say so neutrally instead of counting as "no data" against the
    verdict. The water card itself still asks whether a line reaches the
    tract."""
    systems = ((facts.get("regulation") or {}).get("systems")
               or ((R or {}).get("utility") or {}).get("inside") or [])
    if not systems:
        return
    for a in answers:
        if (a["question"] in WELL_ONLY_CARDS and a["status"] == "unknown"
                and not a.get("failed")):
            a["details"] = [a["headline"]] + list(a.get("details") or [])
            a["headline"] = ("Only matters if you end up on a private well: "
                             f"{utility_name(systems[0])} maps a service "
                             "area here.")
            a["status"] = "info"


def all_answers(facts, R, checks=None):
    checks = checks or {}
    R["water_unknown"] = water_unknown(facts, R)
    has_outline = bool(R["parcel"] and R["parcel"].get("rings"))
    answers = [
        water_source_answer(facts, R),
        buyer_checks.access_answer(checks, has_outline, _answer),
        lots_answer(R, checks), septic_answer(R), land_risks_answer(R),
        edwards_answer(R), water_quality_answer(facts, R),
        water_future_answer(facts),
        buyer_checks.city_tax_answer(
            checks, R["parcel"], _answer,
            parcel_failed=bool(R.get("parcel_error"))),
        buyer_checks.utilities_answer(checks, _answer),
        minerals_answer(facts, R),
    ] if checks else [
        water_source_answer(facts, R), water_quality_answer(facts, R),
        water_future_answer(facts), septic_answer(R),
        land_risks_answer(R), minerals_answer(facts, R),
        lots_answer(R), edwards_answer(R)]
    answers = [a for a in answers if a]
    demote_well_cards(answers, facts, R)
    for a in answers:
        if not a.get("sources"):
            a["sources"] = card_sources(a["question"])
    add_saved_notes(answers, (checks or {}).get("_saved"))
    return answers


# The live lookups each card is built from, for saying when a card rests on
# a saved answer instead of a live one.
CARD_LOOKUPS = {"Is there road access?": ("road",),
                "City rules and property taxes?": ("city", "geo"),
                "Power and internet?": ("electric", "block")}


def add_saved_notes(answers, saved):
    """Tell the buyer when part of a card is the last saved answer, not a
    live one (a service didn't respond just now), and from when."""
    for a in answers:
        used = {name: saved[name] for name in
                CARD_LOOKUPS.get(a["question"], ()) if name in (saved or {})}
        if used:
            when = min(used.values())
            a["details"].append(
                f"Part of this check is a saved result from {when}: the "
                "live map service didn't answer just now.")


# ---------------------------------------------------------
# BEFORE YOU BUY: a checklist built from the answers
# ---------------------------------------------------------

def active_drillers(reports, n=3, years=5):
    """Companies with the most water-supply well reports nearby in the last
    few years. Only water-supply wells (domestic, stock, irrigation, public
    supply, industrial) count: monitoring wells and environmental borings
    are drilled by different firms and say nothing about home wells."""
    if reports is None or reports.empty or "company_name" not in reports:
        return []
    if "water_supply_use" in reports:
        reports = reports[reports["water_supply_use"].astype(bool)]
    if reports.empty:
        return []
    recent = reports[reports["year"] >= reports["year"].max() - (years - 1)]
    return (recent["company_name"].dropna().value_counts()
            .index[:n].tolist())


def _appraisal_who(R, text="The county appraisal district"):
    """'<text> (phone · website)' using the Comptroller's county directory."""
    contact = county_contacts.contact_text(R.get("county"))
    return f"{text} ({contact})" if contact else text


def _county_office(R, what):
    return f"{R['county'] + ' County' if R['county'] else 'County'} {what}"


# One "ask the agency directly" item per lookup that can fail, as
# (task, why, who) from R.
FAILED_TODOS = {
    "flood": lambda R: (
        "Check the floodplain with the county",
        "FEMA's flood map couldn't be checked, so don't assume the tract is "
        "outside the floodplain. Ask where you can build and look the "
        "address up on FEMA's map (msc.fema.gov).",
        _county_office(R, "floodplain administrator")),
    "pipelines": lambda R: (
        "Check for pipelines and well paths on the Railroad Commission map",
        "The pipeline check couldn't run. Look the tract up on the Railroad "
        "Commission's public map viewer and ask the title company about "
        "recorded pipeline easements.",
        "Railroad Commission of Texas; title company"),
    "geo": lambda R: (
        "Confirm the county and city with the appraisal district",
        "The Census cross-check of the county, the city limits and any "
        "nearby county line couldn't run, so don't assume the land is all in "
        "one county or outside a city.",
        _appraisal_who(R) + "; the city if it's near one"),
    "road": lambda R: (
        "Confirm legal access before anything else",
        "Road access couldn't be checked. Ask for the recorded access "
        "(public road or easement) in the title commitment.",
        "Title company; a real estate attorney"),
    "soils": lambda R: (
        "Retry the soil check, or ask the site evaluator for the soil map",
        "The soil survey couldn't be read; the site evaluator's test "
        "decides the septic system anyway.",
        f"A licensed site evaluator; permits from {_septic_agent(R)}"),
    "slopes": lambda R: (
        "Look at the slopes on the ground",
        "The elevation check couldn't run, so steep ground hasn't been "
        "ruled out. Walk the tract or check a USGS topographic map.",
        "You, or a land surveyor"),
    "oil_gas": lambda R: (
        "Check the Railroad Commission map for nearby wells",
        "Nearby oil and gas wells couldn't be checked.",
        "Railroad Commission of Texas (public GIS viewer)"),
    "electric": lambda R: (
        "Ask which utility serves the tract",
        "The electric service-area map couldn't be checked, and a line "
        "extension can be costly.",
        "Neighbors, or the county"),
    "city": lambda R: (
        "Ask the county whether the tract is in a city or its ETJ",
        "The city-limits map couldn't be checked; city rules change "
        "platting, permits and sewer.",
        _county_office(R, "clerk or the nearest city's planning office")),
    "parcel": lambda R: (
        "Confirm the acreage and boundaries with the appraisal district",
        "The statewide parcel service didn't respond, so tract size, value "
        "and every land check are missing.",
        _appraisal_who(R) + "; a land surveyor"),
    "block": lambda R: (
        "Check internet service at broadbandmap.fcc.gov",
        "The Census block lookup couldn't run.",
        "FCC National Broadband Map"),
}


def driveway_step(R, road):
    """The "ask TxDOT about a driveway permit" checklist item when the tract
    fronts a state-maintained road, else None."""
    if not (road or {}).get("fronts_road") or not buyer_checks.state_roads(
            road.get("roads") or []):
        return None
    county = f"{R['county']} County" if R.get("county") else "the county"
    district = county_contacts.txdot_district(R.get("county"))
    who = (f"TxDOT {district['district_name']} District office for "
           f"{county}, {district['district_phone']}"
           if district.get("district_phone")
           else f"TxDOT district office for {county}")
    return ("Ask TxDOT about a driveway permit",
            "The tract fronts a state-maintained road, and a new driveway on "
            "one usually needs a TxDOT permit. Ask before you count on the "
            "access point.", who)


def tax_record_step(R):
    """Every tract: pull the appraisal record, with the district's contact."""
    county = f"{R['county']} County " if R.get("county") else "County "
    return ("Pull the property tax record from the appraisal district",
            "It shows the owner of record, acreage, land use and any ag "
            "valuation, and the tax history. Compare it with the listing.",
            _appraisal_who(R, f"{county}appraisal district"))


def water_utility_who(facts, system):
    """'West Cedar Creek MUD, 903-432-3704': the utility's phone from EPA's
    drinking-water records, matched by the service-area layer's PWS ID or by
    name. The name alone when no phone is on record."""
    name = utility_name(system)
    wanted = (system or "").strip().upper()
    ids = [a.get("id") for a in
           ((facts.get("regulation") or {}).get("pws_service_areas") or [])
           if (a.get("name") or "").strip().upper() == wanted]
    phone = ""
    for pwsid in ids:
        phone = county_contacts.water_system_phone(pwsid=pwsid)
        if phone:
            break
    phone = phone or county_contacts.water_system_phone(name=system)
    return f"{name}, {phone}" if phone else name


def electric_step(checks):
    """"Ask the electric provider for a line-extension quote", with the
    provider's phone and website from the PUC service-area layers, or None
    when no provider is mapped (or the lookup failed: the failed-lookup
    items cover that)."""
    providers = (checks or {}).get("electric")
    if not providers or not isinstance(providers, list):
        return None
    named = [p for p in providers if p.get("name")][:2]
    if not named:
        return None

    def contact(p):
        site = (p.get("website") or "").strip().removeprefix(
            "https://").removeprefix("http://").rstrip("/")
        text = " · ".join(x for x in ((p.get("phone") or "").strip(), site)
                          if x)
        return f"{buyer_checks.short_provider(p['name'])}: {text}" if text \
            else buyer_checks.short_provider(p["name"])
    names = " or ".join(buyer_checks.short_provider(p["name"])
                        for p in named)
    return (f"Ask {names} what a power line to the house site would cost",
            "The cost depends on how far the nearest line is from where the "
            "house will go. Ask for the line-extension policy and a quote "
            "before you count on the price.",
            "; ".join(contact(p) for p in named))


def parcel_of(R):
    return R.get("parcel") or {}


def checklist(facts, R, N, checks=None, plan=plans.DEFAULT_PLAN):
    """(task, why, who) items, most important first."""
    items = []
    regulation = facts.get("regulation") or {}
    systems = regulation.get("systems") or (R["utility"] or {}).get(
        "inside") or []
    oil_gas = facts.get("oil_gas") or {}
    constraints = R["constraints"] if (R["constraints"] and not
                                       R["constraints"].get("error")) else {}

    items.append((
        "Order a title search that covers the minerals",
        "Find out who owns the oil, gas and minerals, and whether any "
        "surface-use or pipeline easements are recorded."
        + (f" There are {oil_gas['total']:,} oil and gas wells within "
           f"{oil_gas['miles']:.0f} mi." if oil_gas.get("total") else ""),
        "A title company or oil and gas attorney"))
    if constraints.get("crossing"):
        operators = sorted({utility_name(p["operator"]) for p in
                            constraints["crossing"] if p.get("operator")})
        items.append((
            "Get copies of the pipeline easements",
            "Check their width and what the operator may do on your land.",
            "Title company; " + word(len(operators), "operator") + ": "
            + (", ".join(operators[:3])
                                              or "see the Railroad "
                                              "Commission map")))
    if systems:
        items.append((
            f"Call {utility_name(systems[0])} about a water connection",
            "Confirm a line can reach the tract, the tap and impact fees, and "
            "the wait. Inside a service area, the utility may also limit "
            "private wells.",
            water_utility_who(facts, systems[0])))
    else:
        drillers = active_drillers(N["supply_near"])
        items.append((
            "Ask a local well driller what they'd expect here",
            "Depth, yield, water quality and price for this exact spot. "
            "Many drillers will advise before you buy.",
            "Most active nearby: " + ", ".join(drillers) if drillers
            else "A licensed water well driller (TDLR license lookup)"))
    gcd = R["district_name"]
    if gcd:
        contact = gcd_contact(gcd)
        items.append((
            f"Call {gcd}",
            "Ask what a new home well needs here (registration, spacing, "
            "permits, fees), and whether water levels are falling.",
            _contact_text(contact) or "See the Rules & contacts tab"))
    water_todo = site_report.quality_finding(facts)["todo"]
    if water_todo:
        items.append(water_todo)
    finding = edwards_finding(R)
    if finding and finding["todo"]:
        items.append(finding["todo"])
    items.append((
        "Have a site evaluator test the soil for septic",
        "The soil test decides the septic system type and cost, and where "
        "the house can go.",
        f"A licensed site evaluator; permits from {_septic_agent(R)}"))
    power = electric_step(checks)
    if power:
        items.append(power)
    flood = R["flood"] or {}
    failed = failed_lookups(R, facts)
    if "flood" in failed:
        pass  # the failed-lookup items below ask for the floodplain check
    elif flood.get("sfha_share", 0) > 0 or (
            flood and not flood.get("mapped") and not flood.get("error")):
        items.append((
            "Check the floodplain with the county",
            "Ask where you can build and whether an elevation certificate or "
            "flood insurance will be needed.",
            f"{R['county'] + ' County' if R['county'] else 'County'} "
            "floodplain administrator"))
    if plan == "split" and R["lots_ready"] and R["private"]["max_lots"] >= 2:
        items.append((
            "If you plan to split it, ask the county about platting",
            "Subdivisions usually need a plat, and Texas counties can require "
            "proof of groundwater supply first.",
            f"{R['county'] + ' County' if R['county'] else 'County'} "
            "development or engineering office"))
    checks = checks or {}
    road = checks.get("road") or {}
    if road.get("fronts_road") is False:
        items.insert(0, (
            "Confirm legal access before anything else",
            "No public road is mapped touching the tract (private, ranch and "
            "subdivision roads aren't on TxDOT's map). Ask for a recorded "
            "access easement in the title commitment.",
            "Title company; a real estate attorney"))
    geo = checks.get("geo") or {}
    if geo.get("other_county"):
        items.insert(1 if road.get("fronts_road") is False else 0, (
            f"Confirm which county the land is in ({geo['county']} or "
            f"{geo['other_county']})",
            "The point is near a county line, so the tract may continue "
            "into the next county. Each county has its own appraisal "
            "district, rules and septic authority.",
            _appraisal_who(R, "The appraisal district") + "; a land surveyor"))
    if (parcel_of(R) or {}).get("match") == "nearest":
        items.insert(0, (
            "Confirm the parcel is the tract you mean",
            "No parcel contains the exact point, so the record shown is the "
            "nearest one. Check the parcel ID on the appraisal district's "
            "map.", _appraisal_who(R, "The appraisal district")))
    city = checks.get("city") or {}
    if city.get("inside_city") or city.get("etj_city"):
        name = city.get("inside_city") or city.get("etj_city")
        items.append((
            f"Ask the City of {name} what applies",
            ("Land-use and development rules, building permits, sewer and "
             "subdivision rules inside the city." if city.get("inside_city") else
             "Whether the tract is in its ETJ and which platting rules "
             "apply (or whether you can petition for release)."),
            f"City of {name} planning department"))
    parcel = R["parcel"] or {}
    code = (parcel.get("land_use_code") or "").upper()
    if code.startswith("D1") or code == "D":
        items.append((
            "Ask the appraisal district about the ag valuation",
            "Whether the current ag/open-space valuation can continue under "
            "your use, and the rollback tax if it ends.",
            _appraisal_who(R, (parcel.get("appraisal_district") or "County "
                               "appraisal district").title())))
    if buyer_checks.in_warbler_range(checks.get("geo"), R.get("county")):
        items.append((
            "Ask about golden-cheeked warbler habitat before clearing trees",
            "USFWS lists the warbler in this county. There's no mapped "
            "critical habitat, so a biologist's survey is the way to know "
            "whether mature oak–juniper woodland on the tract counts.",
            "A qualified wildlife biologist; US Fish and Wildlife Service "
            "(Austin Ecological Services Field Office)"))
    driveway = driveway_step(R, road)
    if driveway:
        items.append(driveway)
    if not any("appraisal" in who.lower() for _, _, who in items):
        items.append(tax_record_step(R))
    items.append((
        "Get a boundary survey",
        "Confirms acreage, access, and the easements on the ground.",
        "A licensed land surveyor (RPLS)"))
    # A lookup that couldn't run never becomes a quiet omission: the buyer
    # is told to retry it and to ask the agency directly.
    todo = [FAILED_TODOS[name](R) for name in failed if name in FAILED_TODOS]
    if failed:
        names = and_list([LOOKUP_WORDS[n] for n in failed
                          if n in LOOKUP_WORDS])
        todo.insert(0, (
            "Re-run the checks that couldn't run",
            f"Couldn't check: {names}. Use Retry, or reload in a minute. Until "
            "they run, don't treat those items as clear.",
            "You: reload, or search the site again"))
    return todo + items


# ---------------------------------------------------------
# DATA DATES: shown on every card
# ---------------------------------------------------------

def _manifest_date(path, *keys):
    try:
        info = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None
    for key in keys:
        value = str(info.get(key) or "")
        if re.match(r"\d{8}T", value):
            return f"{value[:4]}-{value[4:6]}-{value[6:8]}"
        if value:
            return value[:10]
    return None


def _gwdb_published(path):
    """TWDB GWDB publication date from the manifest's download note."""
    try:
        note = json.loads(Path(path).read_text()).get("zip_last_modified")
    except (OSError, ValueError):
        return None
    m = re.search(r"text files dated (\d{4}-\d{2}-\d{2})", note or "")
    return m.group(1) if m else None


def _latest_report(path):
    """Newest drilling date in the processed driller reports."""
    try:
        import pandas as pd
        dates = pd.read_csv(path, usecols=["drilling_end_date"])
        return str(dates["drilling_end_date"].dropna().max())[:10] or None
    except (OSError, ValueError, KeyError):
        return None


@st.cache_data(ttl=3600)
def data_dates():
    """'fetched' dates are when we downloaded a dataset; 'through' dates are
    its vintage (newest record, or the agency's publication date)."""
    raw = ROOT / "data/raw"
    wells = sorted(raw.glob("twdb_well_reports_*.manifest.json"))
    ext = raw / "external"
    return {
        "wells": _manifest_date(wells[-1], "retrieved_at") if wells else None,
        "wells_through": _latest_report(
            ROOT / "data/processed/groundwater/well_subsurface.csv"),
        "gwdb": _manifest_date(ext / "twdb_gwdb/manifest.json",
                               "retrieved_utc"),
        "gwdb_published": _gwdb_published(ext / "twdb_gwdb/manifest.json"),
        "boundaries": _manifest_date(ext / "twdb_gcd/manifest.json",
                                     "retrieved_utc"),
        "service_areas": _manifest_date(
            ext / "twdb_pws_service_areas/manifest.json", "retrieved_at_utc"),
        "district_rules": _manifest_date(
            ROOT / "data/curated/gcd_feasibility_params.json", "_curated"),
        "state_rules": _manifest_date(
            ROOT / "data/processed/state_rules/state_rules_normalized.json",
            "retrieved_at_utc"),
        "today": date.today().isoformat(),
    }


def when_text(through=None, fetched=None, live=None, through_word="data "
              "through"):
    """'data through 2026-11-25; fetched 2026-11-29', 'checked live
    2026-12-01', or 'fetched 2026-11-30' when the vintage isn't recorded."""
    if live:
        return f"checked live {live}"
    parts = [f"{through_word} {through}" if through else None,
             f"fetched {fetched}" if fetched else None]
    return "; ".join(p for p in parts if p) or None


def card_sources(question):
    d = data_dates()
    live = when_text(live=d["today"])
    wells = when_text(d["wells_through"], d["wells"],
                      through_word="newest report")
    gwdb = when_text(d["gwdb_published"], d["gwdb"],
                     through_word="TWDB published")
    table = {
        "Can I get water?": [("TWDB driller reports", wells),
                             ("TWDB/PUC service areas",
                              when_text(fetched=d["service_areas"]))],
        "Is the water safe to drink?": [("TWDB Groundwater Database lab "
                                         "results", gwdb)],
        "Will the water last?": [("TWDB Groundwater Database water levels",
                                  gwdb)],
        "Will it take a septic system?": [
            ("USDA NRCS soil survey", live),
            ("TCEQ and county septic rules",
             when_text(d["state_rules"], through_word="rules checked"))],
        "Flood, slopes, pipelines?": [("FEMA flood maps", live),
                                      ("USGS 3DEP elevation", live),
                                      ("Railroad Commission pipelines",
                                       live)],
        "Oil, gas and mineral rights?": [("Railroad Commission wells",
                                          live)],
        "How many homesites could it hold?": [
            ("District rules (checked)",
             when_text(d["district_rules"], through_word="rules checked")),
            ("State rules",
             when_text(d["state_rules"], through_word="rules checked")),
            ("TxGIO parcels", live)],
        "Edwards Aquifer rules?": [("TCEQ Edwards zones and 30 TAC 213",
                                    when_text(edwards.source_date()[1],
                                              through_word="checked"))],
    }
    return table.get(question, [])


# ---------------------------------------------------------
# VERDICT: overall rating, biggest risks, extra cost
# ---------------------------------------------------------

# Lookups whose result the cost estimate has no line for: a failure there is
# listed as "not priced" rather than silently left out.
UNPRICED_WHEN_FAILED = {"pipelines", "oil_gas", "city", "parcel"}


def homesite_costs(facts, R, checks):
    """Itemized cost to make one homesite buildable (src/costs), with any
    well rates the user edited in the Water details."""
    return estimate_homesite_costs(inputs_from_results(facts, R, checks),
                                   rates=site_report.current_rates())


# What each lookup is called when it couldn't run, for the verdict, the
# checklist and the cost box.
LOOKUP_WORDS = {
    "parcel": "the parcel record", "flood": "flood zones",
    "pipelines": "pipelines and horizontal wells",
    "soils": "septic soils", "slopes": "slopes",
    "oil_gas": "nearby oil and gas wells", "road": "road access",
    "city": "city limits", "electric": "the electric provider",
    "water": "whether the point is open water",
    "geo": "the county and city cross-check",
    "block": "internet service"}


def failed_lookups(R, facts=None):
    """Every live lookup that couldn't run (service down, timed out, or sent
    garbage) for this site, by name. Covers the parcel, flood, pipelines,
    soils, slopes, oil and gas wells, and every buyer check (road, city,
    electric, census block)."""
    failed = [name for name, result in (R.get("checks") or {}).items()
              if isinstance(result, dict) and result.get("error")]
    if R.get("parcel_error"):
        failed.append("parcel")
    if (facts or {}).get("oil_gas_error"):
        failed.append("oil_gas")
    if (R.get("flood") or {}).get("error"):
        failed.append("flood")
    if (R.get("constraints") or {}).get("error"):
        failed.append("pipelines")
    if R.get("soils_error"):
        failed.append("soils")
    if R.get("terrain_error"):
        failed.append("slopes")
    return failed


def verdict(answers, facts, R, checks, plan=plans.DEFAULT_PLAN):
    """Overall rating (the same for every plan) with the risks and upside
    ranked for the buyer's plan."""
    failed = failed_lookups(R, facts)
    rated, counts = rating(answers, len(failed))
    cost = homesite_costs(facts, R, checks)
    blocked = site_blocked(R)
    if blocked:
        # Priced from a bare point or a contradictory record, the numbers
        # would read as a tract estimate. Keep them out of every surface.
        cost["hidden"] = blocked["text"]
        headline = blocked["headline"]
        if blocked["kind"] == "service" and failed:
            headline += (f" ({plural(len(failed), 'check')} couldn't run "
                         "— use Retry below)")
        rated = ("unknown", headline)
    cost["not_priced"] = list(cost.get("not_priced") or []) + [
        f"Couldn't check {LOOKUP_WORDS[name]}, so anything it would add "
        "isn't priced here."
        for name in failed if name in UNPRICED_WHEN_FAILED]
    septic = next((i for i in cost.get("items") or []
                   if i.key == "septic"), None)
    for a in answers:
        # The cost line and the risk line must agree, so the dollar range
        # comes from the cost model. Guarded: verdict() runs more than once.
        if (septic and a["question"] == "Will it take a septic system?"
                and a.get("risk_text") and "installed" not in a["risk_text"]):
            a["risk_text"] += (f"; the cost estimate prices it at "
                               f"{_money(septic.low)}–{_money(septic.high)} "
                               "installed")
    return {"rating": rated, "counts": counts, "plan": plan,
            "failed": failed,
            "risks": top_risks(answers, order=plans.risk_order(plan),
                               include_failed=False),
            "risks_total": len(top_risks(answers, n=len(answers),
                                         order=plans.risk_order(plan),
                                         include_failed=False)),
            # Checks that couldn't run are listed apart from real flags, so
            # the counts and the list agree.
            "couldnt_check": [a for a in answers
                              if display_status(a) == "failed"],
            "opportunities": opportunities(
                answers, lambda a: plans.wanted_upside(a, plan)),
            "cost": cost,
            "acres_known": bool(R["parcel_acres"]
                                or R["inputs"]["acres"])}


# ---------------------------------------------------------
# RENDERING
# ---------------------------------------------------------

CARD_CSS = """
<style>
.lc-grid { display: grid; gap: 12px;
  grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); }
.lc-card { border: 1px solid rgba(128,128,128,.28); border-radius: 12px;
  padding: 14px 16px 12px; border-top-width: 4px; height: 100%;
  box-sizing: border-box; display: flex; flex-direction: column; }
.lc-card.good { border-top-color: #2e9e44; }
.lc-card.check { border-top-color: #d9a200; }
.lc-card.problem { border-top-color: #d63b3b; }
.lc-card.unknown { border-top-color: #9a9a9a; }
.lc-card.failed { border-top-color: #e8710a; }
.lc-card.info { border-top-color: #2b6cb0; }
.lc-top { display: flex; justify-content: space-between; align-items: center;
  gap: 8px; margin-bottom: 6px; }
.lc-q { font-size: .74em; text-transform: uppercase; letter-spacing: .05em;
  opacity: .7; }
.lc-pill { display: inline-flex; align-items: center; gap: 5px;
  white-space: nowrap; font-size: .74em; font-weight: 600;
  padding: 2px 8px; border-radius: 999px; }
.lc-pill::before { content: ""; width: 7px; height: 7px; border-radius: 50%;
  background: currentColor; }
.lc-pill.good { background: rgba(46,158,68,.13); color: #23803a; }
.lc-pill.check { background: rgba(217,162,0,.16); color: #8a6400; }
.lc-pill.problem { background: rgba(214,59,59,.13); color: #b52a2a; }
.lc-pill.unknown { background: rgba(128,128,128,.15); color: #666; }
.lc-pill.failed { background: rgba(232,113,10,.15); color: #b45309; }
.lc-pill.info { background: rgba(43,108,176,.13); color: #245d99; }
@media (prefers-color-scheme: dark) {
  .lc-pill.good { color: #6fd185; } .lc-pill.check { color: #f0c548; }
  .lc-pill.problem { color: #ff8a8a; } .lc-pill.unknown { color: #bbb; }
  .lc-pill.info { color: #7fb3f0; } .lc-pill.failed { color: #ffb066; } }
.lc-h { font-weight: 650; font-size: 1.02em; line-height: 1.35;
  margin-bottom: 8px; }
.lc-d { font-size: .9em; line-height: 1.5; opacity: .9; margin: 0 0 6px; }
.lc-more summary { font-size: .82em; cursor: pointer; opacity: .75;
  margin: 2px 0 6px; list-style: none; }
.lc-more summary::-webkit-details-marker { display: none; }
.lc-more summary::before { content: "▸ "; }
.lc-more[open] summary::before { content: "▾ "; }
.lc-src { font-size: .72em; line-height: 1.45; opacity: .6;
  margin-top: auto; padding-top: 8px;
  border-top: 1px solid rgba(128,128,128,.18); }
.lc-section { display: flex; align-items: baseline; gap: 12px;
  flex-wrap: wrap; margin: 26px 0 10px; }
.lc-section h4 { margin: 0; padding: 0; }
.lc-section .lc-tally { font-size: .85em; opacity: .75; }
.lc-verdict { border-radius: 14px; padding: 18px 20px 14px;
  border: 1px solid rgba(128,128,128,.28); border-left-width: 6px;
  margin-bottom: 14px; }
.lc-verdict.good { border-left-color: #2e9e44; }
.lc-verdict.check { border-left-color: #d9a200; }
.lc-verdict.problem { border-left-color: #d63b3b; }
.lc-verdict.unknown { border-left-color: #9a9a9a; }
.lc-verdict.failed { border-left-color: #e8710a; }
.lc-verdict.info { border-left-color: #2b6cb0; }
.lc-verdict h3 { margin: 6px 0 2px; padding: 0; font-size: 1.45em;
  line-height: 1.3; }
.lc-stats { display: grid; gap: 10px; margin: 14px 0 12px;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); }
.lc-stat { background: rgba(128,128,128,.07); border-radius: 10px;
  padding: 10px 12px; }
.lc-stat .k { font-size: .74em; text-transform: uppercase;
  letter-spacing: .05em; opacity: .7; }
.lc-stat .v { font-size: 1.35em; font-weight: 650; line-height: 1.25;
  margin: 2px 0; }
.lc-stat .s { font-size: .8em; opacity: .75; line-height: 1.35; }
.lc-cols { display: grid; gap: 4px 24px;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); }
.lc-cols ul { margin: 4px 0 6px 0; padding: 0; list-style: none; }
.lc-cols li { margin: 0 0 6px; font-size: .93em; line-height: 1.45;
  display: flex; gap: 8px; align-items: baseline; }
.lc-dot { flex: none; width: 8px; height: 8px; border-radius: 50%;
  display: inline-block; transform: translateY(-1px); }
.lc-dot.good { background: #2e9e44; } .lc-dot.check { background: #d9a200; }
.lc-dot.problem { background: #d63b3b; }
.lc-dot.unknown { background: #9a9a9a; }
.lc-dot.failed { background: #e8710a; }
.lc-dot.info { background: #2b6cb0; }
.lc-dot.plus { background: #2b6cb0; }
.lc-tally { font-size: .82em; opacity: .75; }
.lc-hero h2 { margin-bottom: 0; }
.lc-costbox { border-radius: 12px; padding: 14px 16px;
  border: 1px solid rgba(128,128,128,.28); }
.lc-total { margin: 2px 0 8px; font-size: 1.05em; }
.lc-cost summary { display: flex; justify-content: space-between; gap: 8px;
  cursor: pointer; font-size: .9em; padding: 4px 0;
  border-bottom: 1px dashed rgba(128,128,128,.22); }
.lc-cost summary::-webkit-details-marker { display: none; }
.lc-cost .lc-amt { white-space: nowrap; font-variant-numeric: tabular-nums; }
.lc-cost .lc-d { margin: 4px 0 6px 10px; }
.lc-conf { font-size: .8em; opacity: .7; letter-spacing: 1px; }
.lc-grid.c2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.lc-grid.c3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
@media (max-width: 900px) { .lc-grid.c3 {
  grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 640px) { .lc-grid, .lc-grid.c2, .lc-grid.c3 {
  grid-template-columns: 1fr; } }
</style>
"""

SHOWN_DETAILS = 1  # details shown before "More" on a card

TALLY_WORDS = {"problem": ("likely problem", "likely problems"),
               "check": ("to look into", "to look into"),
               "failed": ("couldn't check", "couldn't check"),
               "unknown": ("not enough data", "not enough data"),
               "good": ("nothing flagged", "nothing flagged"),
               "info": ("estimate", "estimates")}


def _md_inline(text):
    """Escape for HTML, keeping **bold**; websites become links."""
    escaped = html.escape(text, quote=False)
    return link_contacts(re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped),
                     html=True)


def pill_html(status):
    return (f"<span class='lc-pill {status}'>"
            f"{html.escape(STATUS[status][1])}</span>")


def tally_text(statuses):
    """'1 likely problem · 4 to look into · 6 look good'."""
    parts = []
    for k in ("problem", "failed", "check", "unknown", "good", "info"):
        n = sum(s == k for s in statuses)
        if n:
            parts.append(f"{n} {TALLY_WORDS[k][0 if n == 1 else 1]}")
    return " · ".join(parts)


def card_html(a):
    def para(d):
        return f"<p class='lc-d'>{_md_inline(d)}</p>"
    keep = a.get("shown", SHOWN_DETAILS)
    shown = "".join(para(d) for d in a["details"][:keep])
    rest = a["details"][keep:]
    more = (f"<details class='lc-more'><summary>More ({len(rest)})"
            f"</summary>{''.join(para(d) for d in rest)}</details>"
            if rest else "")
    sources = "; ".join(f"{name} ({when})" if when else name
                        for name, when in (a.get("sources") or []))
    foot = []
    if sources:
        foot.append(f"Source: {html.escape(sources)}")
    if a.get("tab"):
        foot.append(f"More in The details → {html.escape(a['tab'])}")
    status = display_status(a)
    return (f"<div class='lc-card {status}'>"
            f"<div class='lc-top'><span class='lc-q'>"
            f"{html.escape(a['question'])}</span>{pill_html(status)}"
            f"</div><div class='lc-h'>{_md_inline(a['headline'])}</div>"
            f"{shown}{more}"
            + (f"<div class='lc-src'>{'<br>'.join(foot)}</div>" if foot
               else "")
            + "</div>")


def group_answers(answers, plan=plans.DEFAULT_PLAN):
    """[(section title, [answers])] in the plan's section order; anything
    not listed joins the last section."""
    placed, groups = set(), []
    for title, questions in plans.sections(plan):
        cards = [a for q in questions for a in answers if a["question"] == q]
        placed.update(id(a) for a in cards)
        groups.append([title, cards])
    groups[-1][1] += [a for a in answers if id(a) not in placed]
    return [(t, c) for t, c in groups if c]


def grid_class(n):
    """Columns that leave no lone card: 4 as 2x2, 2 side by side, else 3."""
    return "c2" if n in (2, 4) else "c3"


def render_cards(answers, plan=plans.DEFAULT_PLAN):
    out = [CARD_CSS]
    for title, cards in group_answers(answers, plan):
        out.append(f"<div class='lc-section'><h4>{html.escape(title)}</h4>"
                   f"<span class='lc-tally'>"
                   f"{tally_text([display_status(a) for a in cards])}"
                   "</span></div>"
                   f"<div class='lc-grid {grid_class(len(cards))}'>"
                   + "".join(card_html(a) for a in cards) + "</div>")
    st.markdown("".join(out), unsafe_allow_html=True)


CONFIDENCE_ICON = {"High": "●●●", "Medium": "●●○", "Low": "●○○"}
COST_NOTE = ("Typical = middle estimate; likely range = 10th to 90th "
             "percentile of the line items combined. Lines are ranges for "
             "one homesite, from published cost guides, tariffs "
             "and agency data (our cost assumptions are listed under Terms "
             "& sources → Methodology), applied to "
             "this tract's records. Not quotes. Confidence: ●●● High, ●●○ "
             "Medium, ●○○ Low.")


def _range(lo, hi):
    return f"{_money(lo)}–{_money(hi)}"


def cost_rows_html(items, per_year=False):
    unit = "/yr" if per_year else ""
    return "".join(
        f"<details class='lc-cost'><summary><span>{html.escape(i.label)}"
        f"</span><span class='lc-amt'>{_range(i.low, i.high)}{unit} "
        f"<span class='lc-conf' title='{i.confidence} confidence'>"
        f"{CONFIDENCE_ICON[i.confidence]}</span></span></summary>"
        f"<div class='lc-d'>{html.escape(i.based_on)}</div></details>"
        for i in items)


def _tile_lots(facts, R, v):
    blocked = site_blocked(R)
    if blocked and blocked["kind"] == "record":
        return ("Homesites", "Not counted",
                "this parcel record looks wrong; enter acreage below")
    if not R["lots_ready"]:
        if R.get("parcel_error"):
            return ("Homesites", "Not checked",
                    "the parcel service didn't respond; enter acreage below")
        return ("Homesites", "?", "enter acreage below")
    private = R["private"]
    n = private["max_lots"]
    low = min((R.get("private_low") or {}).get("max_lots", n), n)
    value = (f"{low:,}–{n:,}" if low < n else f"{n:,}") if n else "None"
    note = (f"on wells & septic, {private['lot_acres']:,.1f}-acre lots"
            if n else "too small for well & septic")
    if n and R["district_name"] and not R["district"]:
        note += "; may be high (district's well rules not in our data)"
    if n and R.get("water_unknown"):
        note += "; a ceiling: too few nearby wells to know water is there"
    return ("Homesites", value, note)


def _tile_cost(facts, R, v):
    cost = v["cost"]
    split = v.get("plan") == "split"
    existing = cost.get("existing_buildings")
    if cost.get("hidden"):
        return ("Cost per lot (buyer's)" if split
                else "Cost to make buildable", "Not shown",
                "needs a tract: this point isn't a usable parcel record")
    left_out = _not_priced_names(cost)
    return ("Cost per lot (buyer's)" if split else "Cost to make buildable",
            f"~{_money(cost['typical'])}" + ("+" if left_out else ""),
            f"likely {_range(cost['p10'], cost['p90'])}, "
            + ("to build one home on a lot" if split else
               "if you build a new home (buildings already on record)"
               if existing else "one homesite")
            + (f"; not included: {left_out}" if left_out else ""))


def _not_priced_names(cost):
    """Short names of what the cost left out, for the headline tile: the
    part of each 'not priced' sentence before its colon ("Power line
    extension"), lower-cased; sentences without one are skipped."""
    names = []
    for text in cost.get("not_priced") or []:
        head = text.split(":")[0].strip()
        if ":" in text and len(head) <= 40:
            name = head[0].lower() + head[1:]
            if name not in names:
                names.append(name)
    if not names:
        return ""
    return names[0] if len(names) == 1 else (
        ", ".join(names[:-1]) + " and " + names[-1])


def _tile_water(facts, R, v):
    systems = ((facts.get("regulation") or {}).get("systems")
               or (R["utility"] or {}).get("inside") or [])
    if systems:
        return ("Water", "Public system",
                f"{utility_name(systems[0])}: confirm a line reaches the "
                "tract")
    if facts.get("yield_gpm") and facts["reports"] >= 10:
        return ("Well yield", f"{facts['yield_gpm']:,.0f} gpm",
                f"typical of {plural(facts['reports'], 'nearby well')}"
                f", ~{facts['depth_ft']:,.0f} ft deep")
    return ("Water", "Unclear", "too few nearby wells")


def _tile_flood(facts, R, v):
    flood = R.get("flood") or {}
    if R.get("parcel_error"):
        return ("Flood", "Not checked",
                "the parcel service didn't respond")
    if not R["parcel"] or flood.get("error") or not flood:
        return ("Flood", "Not checked",
                "FEMA's flood map didn't respond" if flood.get("error")
                else "no tract outline")
    if not flood.get("mapped"):
        return ("Flood", "Unmapped", "no FEMA map; ask the county")
    share = flood.get("sfha_share", 0)
    return ("Flood", pct_text(share) if share else "Outside",
            "in the 100-year floodplain" if share else
            "FEMA's 100-year floodplain")


def _tile_septic(facts, R, v):
    soils = R.get("soils")
    if not soils:
        return ("Septic", "Not checked",
                "the USDA soil service didn't respond"
                if R.get("soils_error") else
                "the parcel service didn't respond"
                if R.get("parcel_error") else
                "no soil ratings for this tract")
    summary = soils["summary"]
    cfg = load_config(ROOT / "config/checks.yaml")["septic"]
    if 1 - summary.get("Not rated", 0) < cfg["min_rated_share"]["value"]:
        return ("Septic", "Not checked", "no septic rating for most of "
                                         "the soil here")
    very = summary.get("Very limited", 0)
    city = ((R.get("checks") or {}).get("city") or {}).get("inside_city")
    if very >= 0.5:
        return ("Septic", "Ask the city" if city else "Engineered likely",
                (f"inside {city}: ask whether sewer serves it; soils are "
                 f"{very:.0%} poor for a basic drain field" if city else
                 f"{very:.0%} of the soil is poor for a basic drain field"))
    ok = summary.get("Not limited", 0) + summary.get("Somewhat limited", 0)
    if ok < cfg["min_ok_share"]["value"]:
        return ("Septic", "Unclear",
                f"only {ok:.0%} of the soil is rated fair or good")
    return ("Septic", "Workable",
            f"{ok:.0%} of the soil is fair or good for a drain field")


def _tile_access(facts, R, v):
    road = (R.get("checks") or {}).get("road")
    if not road or road.get("error"):
        return ("Road access", "Not checked", "TxDOT road map unavailable")
    if road.get("fronts_road"):
        named = [r for r in road.get("roads") or []
                 if r != GENERIC_ROAD]
        return ("Road access", "Fronts a road",
                ", ".join(named)[:60] or "a road with no name on the map")
    if road.get("nearest_m") is None:
        return ("Road access", "No mapped road",
                "no public road mapped within about a mile; confirm legal "
                "access")
    return ("Road access", "No mapped road",
            f"nearest mapped road {road['nearest_m'] * 3.281:,.0f} ft away; "
            "confirm legal access")


def _tile_frontage(facts, R, v):
    f = R.get("frontage")
    if not f:
        road = (R.get("checks") or {}).get("road") or {}
        if road.get("error") or R.get("parcel_error"):
            return ("Lots on the road", "Not checked",
                    "the road map didn't respond" if road.get("error")
                    else "the parcel service didn't respond")
        return ("Lots on the road", "—", "road check didn't run")
    if f["total_ft"] < 1:
        return ("Lots on the road", "None", "no mapped road frontage")
    fewest, most = f["lots_fewest"], f["lots_most"]
    value = f"{fewest:,}–{most:,}" if fewest != most else f"{most:,}"
    note = f"along {f['total_ft']:,.0f} ft of road, without new roads"
    if f.get("lots_by_frontage_only", most) > most:
        note = (f"{f['total_ft']:,.0f} ft of road would fit "
                f"{f['lots_by_frontage_only']:,}, but lot-size rules cap it")
    return ("Lots on the road", value, note)


def _tile_district(facts, R, v):
    name = R["district_name"]
    if not name:
        return ("Groundwater district", "None",
                "no district well permits apply")
    if R["district"]:
        return ("Groundwater district", "Rules loaded", name)
    return ("Groundwater district", "Rules missing",
            f"{name}: not in our data, so lot counts may be high")


def _value_text(amount):
    """$10,003,270 -> '$10.0M'; smaller amounts as '$687k'."""
    if amount >= 1_000_000:
        return f"${amount / 1_000_000:,.1f}M"
    return _money(amount)


def _tile_value(facts, R, v):
    parcel = R["parcel"] or {}
    market, land = parcel.get("market_value"), parcel.get("land_value")
    acres = R["parcel_acres"]
    if R.get("parcel_error"):
        return ("Appraisal district value", "Not checked",
                "the parcel service didn't respond")
    if not market and not land:
        return ("Appraisal district value", "—", "no appraisal record here")
    note = "not a sale price; district values often lag"
    if land and acres:
        note = (f"land {_value_text(land)}, about "
                f"{_value_text(land / acres)} an acre")
    elif land:
        note = f"land {_value_text(land)}"
    return ("Appraisal district value", _value_text(market or land), note)


def _tile_minerals(facts, R, v):
    oil_gas = facts.get("oil_gas")
    if not oil_gas:
        return ("Oil & gas", "Not checked", "the Railroad Commission's "
                "well map didn't respond")
    counts = oil_gas["counts"]
    active = (counts.get("Oil or gas (incl. shut-in)", 0)
              + counts.get("Permitted location", 0))
    injection = counts.get("Injection / disposal", 0)
    constraints = R.get("constraints") or {}
    under = (constraints.get("horizontal_under") or 0
             if not constraints.get("error") else 0)
    miles = oil_gas["miles"]
    if active or injection or under:
        what = []
        if active:
            what.append(plural(active, "active well"))
        if injection:
            what.append(plural(injection, "disposal well"))
        if under:
            what.append("a well path under the tract")
        return ("Oil & gas", "Active nearby",
                f"{', '.join(what)} within {miles:.0f} mi")
    return ("Oil & gas", "Quiet", f"no active wells within {miles:.0f} mi")


TILES = {"lots": _tile_lots, "cost": _tile_cost, "water": _tile_water,
         "flood": _tile_flood, "septic": _tile_septic,
         "access": _tile_access, "frontage": _tile_frontage,
         "district": _tile_district, "value": _tile_value,
         "minerals": _tile_minerals}


def key_stats(facts, R, v):
    """The four numbers that lead the report for the buyer's plan:
    (label, value, note)."""
    plan = v.get("plan", plans.DEFAULT_PLAN)
    return [TILES[name](facts, R, v) for name in plans.get(plan)["tiles"]]


def radius_note(radius):
    """Where the water figures come from, next to the verdict."""
    if not radius:
        return ""
    if st.session_state.get("gw_radius_manual"):
        return (f"Water figures use driller reports within {radius:g} mi, "
                "the radius you set under Advanced; a different radius can "
                "change them.")
    return (f"Water figures use driller reports within {radius:g} mi, picked "
            "automatically: the smallest circle that holds enough nearby "
            "wells.")


def rules_coverage_line(R):
    """One line on which local rules the report applied for this tract:
    the groundwater district's well rules and the county's septic order.
    Says plainly where a rule set isn't in our data."""
    parts = []
    name, rules = R.get("district_name"), R.get("district")
    if name and rules:
        parts.append(f"✓ {name} well rules (quoted from the district's rules)")
    elif name:
        parts.append(f"– {name} well rules aren't in our data yet (the "
                     "district's contact is listed below)")
    elif R.get("regulation"):
        # Only when the boundary lookup ran; an empty result means it didn't.
        parts.append("✓ Not in a groundwater district, so no district well "
                     "limits apply")
    county = R.get("county")
    local = (R.get("septic_rules") or {}).get("local")
    if county and local:
        parts.append(f"✓ {county} County septic order")
    elif county:
        parts.append(f"– {county} County's own septic order isn't in our "
                     "data (state minimums applied)")
    return "Rules applied here: " + "  ·  ".join(parts)


def coverage_counts():
    """(groundwater districts with verified rules, county septic orders)
    from the data files; None where a file isn't there."""
    districts = orders = None
    try:
        summary = json.loads((ROOT / "data/processed/gcd_rules/"
                              "coverage_summary.json").read_text())
        districts = summary["covered"], summary["districts"], \
            summary["well_share"]
    except (OSError, ValueError, KeyError):
        pass
    try:
        orders = len(json.loads((ROOT / "data/curated/"
                                 "ossf_local_params.json").read_text())
                     ["counties"])
    except (OSError, ValueError, KeyError):
        pass
    return districts, orders


def render_verdict(v, facts, R, answers):
    status, text = v["rating"]
    if status == "unknown" and v.get("failed"):
        status = "failed"  # "Couldn't check", not "Not enough data"
    stats = "".join(
        f"<div class='lc-stat'><div class='k'>{html.escape(k)}</div>"
        f"<div class='v'>{html.escape(val)}</div>"
        f"<div class='s'>{html.escape(note)}</div></div>"
        for k, val, note in key_stats(facts, R, v))
    risks = "".join(
        f"<li><span class='lc-dot {display_status(a)}'></span><span><b>"
        f"{html.escape(TOPIC.get(a['question'], a['question']))}</b> — "
        f"{_md_inline(a.get('risk_text') or a['headline'])}</span></li>"
        for a in v["risks"])
    more = (v.get("risks_total") or 0) - len(v["risks"])
    if more > 0:
        risks += (f"<li><span class='lc-dot'></span><span>"
                  f"and {more} more flagged below</span></li>")
    unrun = "".join(
        f"<li><span class='lc-dot failed'></span><span><b>"
        f"{html.escape(TOPIC.get(a['question'], a['question']))}</b> — "
        "couldn't be checked just now</span></li>"
        for a in v.get("couldnt_check") or [])
    opps = "".join(f"<li><span class='lc-dot plus'></span>"
                   f"<span>{_md_inline(text)}</span></li>"
                   for text in v.get("opportunities") or [])
    cols = ((f"<div><div class='lc-q'>Look into first</div><ul>{risks}"
             "</ul></div>" if risks else "")
            + (f"<div><div class='lc-q'>Couldn't check</div><ul>{unrun}"
               "</ul></div>" if unrun else "")
            + (f"<div><div class='lc-q'>Upside</div><ul>{opps}</ul></div>"
               if opps else ""))
    st.markdown(
        CARD_CSS + f"<div class='lc-verdict {status}'>{pill_html(status)}"
        f"<h3>{html.escape(text)}</h3>"
        f"<div class='lc-tally'>{len(answers)} checks: "
        f"{tally_text([display_status(a) for a in answers])}. "
        f"{html.escape(radius_note(facts.get('radius')))}</div>"
        f"<div class='lc-stats'>{stats}</div>"
        + (f"<div class='lc-cols'>{cols}</div>" if cols else "")
        + "</div>", unsafe_allow_html=True)
    if R.get("county") or R.get("district_name"):
        st.caption(rules_coverage_line(R))


def render_uncertainty(answers, plan):
    items = uncertainty_items(answers, plans.risk_order(plan))
    if not items:
        return
    with st.container(border=True):
        st.markdown("#### What is still uncertain")
        st.caption("A missing map, sparse records, or a failed lookup is not "
                   "evidence that the tract is clear.")
        for answer in items[:4]:
            topic = TOPIC.get(answer["question"], answer["question"])
            st.markdown(f"- **{topic}:** {answer['headline']}")
            if answer.get("details"):
                st.caption(answer["details"][0])
        if len(items) > 4:
            st.caption(f"{len(items) - 4} more checks need follow-up below.")


def homesite_screen(R, checks):
    """Describe the GIS building-spot screen without implying site approval."""
    homesite_config = load_config()["homesite"]
    max_slope = homesite_config["max_slope_pct"]["value"]
    pad_acres = homesite_config["pad_acres"]["value"]
    parcel = R.get("parcel") or {}
    homesite = R.get("homesite")
    if R.get("parcel_error") or not parcel.get("rings"):
        return {
            "status": "unknown",
            "headline": "A house-site area could not be screened.",
            "details": ["A mapped tract outline and elevation data are needed "
                        "to locate a candidate area."],
        }
    if R.get("terrain_error") or not R.get("terrain") or homesite is None:
        return {
            "status": "unknown",
            "headline": "A house-site area could not be screened.",
            "details": ["Slope data is missing, so no candidate area can be "
                        "identified."],
        }

    flood = R.get("flood") or {}
    flood_screened = not flood.get("error") and flood.get("mapped") is True
    constraints = R.get("constraints") or {}
    soils = R.get("soils") or {}
    road = checks.get("road") or {}
    details = []
    if homesite.get("found"):
        details.append(
            f"The largest connected area under {max_slope:g}% slope is about "
            f"{homesite['area_acres']:,.1f} acres"
            + (", outside the mapped FEMA floodplain."
               if flood_screened else
               "; flood exposure is not fully screened."))
        if homesite.get("road_distance_ft") is not None:
            details.append(
                f"The selected point is about "
                f"{homesite['road_distance_ft']:,.0f} ft from "
                f"{homesite.get('road_name') or 'a mapped road'} in a "
                "straight line; this does not establish legal access.")
        if flood_screened:
            headline = "A mapped candidate area was identified—not a build approval."
            status = "candidate"
        else:
            headline = "A slope-suitable area was found, but flood screening is incomplete."
            status = "partial"
    else:
        details.append(
            f"No connected area of at least {pad_acres:g} acre under "
            f"{max_slope:g}% slope "
            "and outside mapped floodplain was identified."
            if flood_screened else
            f"No connected {pad_acres:g}-acre area under {max_slope:g}% "
            "slope was identified; flood exposure is also not fully screened.")
        headline = ("No candidate met this screening rule; this does not "
                    "prove the tract is unbuildable.")
        status = "not_found" if flood_screened else "partial"

    if constraints.get("error") or not constraints:
        details.append("Pipeline data could not be checked; recorded "
                       "easements are not subtracted from this area.")
    elif constraints.get("crossing"):
        details.append("Mapped pipelines cross the tract. Their recorded "
                       "easements are not subtracted from this area.")
    else:
        details.append("Pipeline easement widths and other recorded "
                       "encumbrances still need title/survey confirmation.")
    if soils:
        details.append("USDA septic ratings describe tract-level soil map "
                       "units, not this exact spot; a licensed site evaluator "
                       "must test the proposed house and drain-field area.")
    elif R.get("soils_error"):
        details.append("Septic soils could not be checked; arrange an "
                       "on-site evaluation.")
    else:
        details.append("No mapped septic soil rating is available; arrange "
                       "an on-site evaluation.")
    if road.get("error") or not road:
        details.append("Road access could not be checked; confirm recorded "
                       "legal access in the title work.")
    elif not road.get("fronts_road"):
        details.append("The tract does not touch a mapped public road; verify "
                       "a recorded access easement.")
    return {"status": status, "headline": headline, "details": details}


def water_path_options(facts, R, checks, base_cost):
    """Water-specific planning estimates and service-area evidence."""
    inputs = inputs_from_results(facts, R, checks)
    systems = ((facts.get("regulation") or {}).get("systems")
               or (R.get("utility") or {}).get("inside") or [])
    system = systems[0] if systems else None
    regulation = facts.get("regulation") or {}
    layers = regulation.get("service_area_layers") or {}
    service_area_checked = bool(layers) and all(
        layers.get(name) is True
        for name in ("twdb_public_water", "puc_water_ccn"))
    base_items = {item.key: item for item in base_cost.get("items", [])}

    if system:
        public_item = base_items.get("water")
        well_result = estimate_homesite_costs(
            replace(inputs, water_utility=None),
            rates=site_report.current_rates())
        well_item = next((item for item in well_result["items"]
                          if item.key == "water"), None)
        public_status = "mapped"
    else:
        public_item = None
        well_item = base_items.get("water")
        public_status = ("not_mapped" if service_area_checked else
                         "not_checked")

    return {
        "system": system, "service_area_checked": service_area_checked,
        "public_status": public_status, "public_cost": public_item,
        "well_cost": well_item,
        "well_reports": inputs.well_reports,
    }


def render_homesite_screen(R, checks):
    screen = homesite_screen(R, checks)
    with st.container(border=True):
        st.markdown("#### One-home house-site screen")
        if screen["status"] in ("unknown", "partial", "not_found"):
            st.warning(screen["headline"])
        else:
            st.info(screen["headline"])
        for detail in screen["details"]:
            st.markdown(f"- {detail}")
        st.caption(
            "This is a coarse GIS screen (slope and FEMA mapping), not a "
            "survey, septic approval, well/septic setback check, flood "
            "permit, or determination that a home can be built.")


def water_paths_label(paths):
    """One line that says the answer, so the section can stay closed:
    'Water paths for one home: no public water mapped; private well
    $9.5k–$40k'."""
    if paths["system"]:
        public = f"public water from {utility_name(paths['system'])}"
    elif paths["service_area_checked"]:
        public = "no public water mapped"
    else:
        public = "public water not fully checked"
    item = paths["well_cost"]
    well = (f"private well {_money(item.low)}–{_money(item.high)}" if item
            else "private well not priced")
    return f"Water paths for one home: {public}; {well}"


def render_water_path_comparison(facts, R, checks, base_cost):
    paths = water_path_options(facts, R, checks, base_cost)
    with st.expander(md_safe(water_paths_label(paths)),
                     expanded=False):
        st.caption("Compare what is currently evidenced, then verify both "
                   "options with the provider or a licensed well contractor.")
        public, well = st.columns(2)
        with public.container(border=True):
            st.markdown("**Public water**")
            if paths["system"]:
                st.markdown(
                    f"Mapped service area: **{utility_name(paths['system'])}**")
                st.caption(
                    "Coverage does not confirm a nearby main, capacity, "
                    "connection approval, or a service quote.")
                item = paths["public_cost"]
                if item:
                    st.metric("Connection planning range",
                              f"{_money(item.low)}–{_money(item.high)}")
                    st.caption(
                        "Low-confidence statewide placeholder, not a current "
                        "utility quote. Ask about tap fees, capacity, wait "
                        "time, and any line extension.")
            elif paths["service_area_checked"]:
                st.markdown("No public-water service area is mapped here.")
                st.caption(
                    "A utility may still serve by extension or boundary "
                    "change. Ask nearby systems; no tract-specific fee is "
                    "estimated.")
            else:
                st.markdown("Service-area coverage is not fully checked.")
                st.caption(
                    "Ask the county or nearby water systems whether a "
                    "connection is available; no fee is estimated.")
        with well.container(border=True):
            st.markdown("**Private well**")
            item = paths["well_cost"]
            if item:
                st.metric("Water-system planning range",
                          f"{_money(item.low)}–{_money(item.high)}",
                          help="Water component only; excludes septic, "
                               "electric extension and other site costs.")
                st.caption(
                    f"{item.confidence}-confidence estimate. {item.based_on}")
            else:
                st.markdown("Well cost could not be estimated from available "
                            "depth data.")
            if paths["well_reports"]:
                st.caption(
                    f"Based on {paths['well_reports']:,} nearby driller "
                    "reports; they do not prove this site will yield "
                    "drinkable water.")
            else:
                st.caption(
                    "Planning estimate only; confirm likely yield, depth, "
                    "water quality, permits, and total installed cost.")


def price_key(lat, lon):
    """Session key for the asking price typed for this site."""
    return f"lc_price_{lat:.4f}_{lon:.4f}"


def price_figures(R, v, price):
    """asking_price.compute for this tract (None without a price)."""
    acres = R["parcel_acres"] or (R.get("inputs") or {}).get("acres")
    lots_low = lots_high = None
    if R["lots_ready"]:
        n = R["private"]["max_lots"]
        lots_low = min((R.get("private_low") or {}).get("max_lots", n), n)
        lots_high = n
    return asking_price.compute(
        price, acres, R.get("buildable") if R["lots_ready"] else None,
        lots_low, lots_high, v["cost"]["typical"],
        bool(v["cost"].get("existing_buildings")))


def _land_unchecked(R):
    """Names of the land checks (flood, pipelines, slopes) that couldn't run:
    the buildable share and homesite counts don't subtract them."""
    out = []
    if R.get("parcel_error"):
        return ["flood zones", "pipelines", "slopes"]
    if (R.get("flood") or {}).get("error"):
        out.append("flood zones")
    if (R.get("constraints") or {}).get("error"):
        out.append("pipelines")
    if R.get("terrain_error"):
        out.append("slopes")
    return out


def _flood_unmapped(R):
    """FEMA has no digital flood map here (a real answer for much of rural
    Texas, but it means floodplain can't be subtracted from the land)."""
    flood = R.get("flood") or {}
    return bool(flood) and not flood.get("error") and not flood.get("mapped")


def price_tiles(fig, R, plan):
    """(label, value, note) tiles for the asking-price box, ordered for the
    plan."""
    cost = _money(fig["cost_typical"])
    unchecked = _land_unchecked(R)
    tiles = {}
    if fig["price_per_acre"]:
        tiles["acre"] = ("Price per acre", _value_text(fig["price_per_acre"]),
                         "asking price ÷ tract acres")
    if fig["price_per_buildable_acre"]:
        share = fig["buildable_share"]
        tiles["buildable"] = (
            "Price per buildable acre",
            _value_text(fig["price_per_buildable_acre"]),
            (f"counts all of the tract as buildable: "
             f"{and_list(unchecked)} couldn't be checked" if unchecked else
             f"only {share:.0%} of the tract is buildable (outside flood, "
             "steep slopes and pipeline easements)" if share is not None
             and share < 0.95 else
             "no steep slopes or pipelines found; there's no FEMA flood map "
             "here, so floodplain isn't subtracted" if _flood_unmapped(R)
             else "nearly all of the tract is buildable"))
    if fig["per_homesite"]:
        lo, hi = fig["per_homesite"]
        n_lo = min((R.get("private_low") or {}).get("max_lots",
                                                     R["private"]["max_lots"]),
                   R["private"]["max_lots"])
        n_hi = R["private"]["max_lots"]
        lots = f"{n_lo:,}–{n_hi:,}" if n_lo < n_hi else f"{n_hi:,}"
        note = (f"asking price ÷ {lots} homesites, plus ~{cost} to make "
                "each buildable")
        if R["district_name"] and not R["district"]:
            note += " (the district's well rules aren't in our data, so the "\
                    "count may be high)"
        if R.get("water_unknown"):
            note += (" (water is unconfirmed here, so the count may be "
                     "high)")
        if unchecked:
            note += (f" (the count doesn't subtract {and_list(unchecked)}, "
                     "which couldn't be checked, so it may be high)")
        tiles["homesite"] = (
            "Effective cost per homesite",
            f"{_value_text(lo)}–{_value_text(hi)}"
            if round(lo, -3) != round(hi, -3) else _value_text(lo), note)
        tiles["one_home"] = (
            "All-in for one home", _value_text(fig["one_home"]),
            f"asking price + ~{cost} to make one homesite buildable")
    elif fig["buildings_on_record"]:
        tiles["homesite"] = (
            "Effective cost per homesite", "Not shown",
            "buildings are already on record, so 'cost to make buildable' "
            "doesn't apply")
    elif R["lots_ready"]:
        tiles["homesite"] = ("Effective cost per homesite", "None",
                             "no homesite fits under the lot-size rules")
    order = {"build": ["one_home", "buildable", "acre", "homesite"],
             "split": ["homesite", "buildable", "acre", "one_home"],
             "hold": ["buildable", "acre", "homesite", "one_home"]}[plan]
    return [tiles[k] for k in order if k in tiles][:4]


def render_price(R, v, plan):
    """Optional asking price, and what it really buys."""
    key = price_key(R["lat"], R["lon"])
    with st.container(border=True):
        left, right = st.columns([1, 3], vertical_alignment="center")
        price = left.number_input(
            "Asking price (optional)", min_value=0, value=None, step=10_000,
            placeholder="e.g. 450000", key=key,
            help="The listing's asking price. We show what it comes to per "
                 "buildable acre and per buildable homesite, which accounts "
                 "for flood, slope, septic and well rules that price per "
                 "acre hides.")
        fig = price_figures(R, v, price)
        if not fig:
            right.caption("Enter the asking price to see the cost per "
                          "buildable acre and per homesite, not just per "
                          "acre.")
            return
        tiles = price_tiles(fig, R, plan)
        right.markdown(
            CARD_CSS + "<div class='lc-stats' style='margin:0'>" + "".join(
                f"<div class='lc-stat'><div class='k'>{html.escape(k)}</div>"
                f"<div class='v'>{html.escape(val)}</div>"
                f"<div class='s'>{html.escape(note)}</div></div>"
                for k, val, note in tiles) + "</div>",
            unsafe_allow_html=True)
    st.caption("Effective cost per homesite = (asking price + cost to make "
               "buildable × homesites) ÷ homesites. Homesite counts and "
               "build costs are estimates; the asking price is whatever you "
               "enter.")


def confidence_note(cost):
    """Why the overall confidence is what it is, when it's below High: the
    total takes the lowest confidence of any line, so say which lines set it
    and which are High (a High-confidence well line shouldn't read as
    contradicting a Low total)."""
    items = [i for i in (cost.get("items") or []) if i.key != "contingency"]
    overall = cost.get("confidence")
    if overall in (None, "High") or not items:
        return ""
    drag = [i.label for i in items if i.confidence == overall]
    high = [i.label for i in items if i.confidence == "High"]
    if not drag:
        return ""
    text = (f"Overall confidence is {overall} because it takes the lowest "
            f"of any line: {and_list(drag)} {word(len(drag), 'sets', 'set')}"
            " it.")
    if high:
        text += (f" {and_list(high)} {word(len(high), 'is', 'are')} "
                 "High.")
    return text


def confidence_note_html(cost):
    note = confidence_note(cost)
    return (f"<div class='lc-d' style='margin-top:8px'>{html.escape(note)}"
            "</div>" if note else "")


def render_costs(v):
    cost = v["cost"]
    plan = plans.get(v.get("plan"))
    if cost.get("hidden"):
        st.markdown(
            CARD_CSS + "<div class='lc-costbox'><div class='lc-q'>"
            f"{html.escape(plan['cost_title'])}</div><div class='lc-d'>"
            "<b>Not shown.</b> " + html.escape(cost["hidden"]) + "</div>"
            "</div>", unsafe_allow_html=True)
        return
    annual = cost["annual_total"]
    acres_note = ("" if v["acres_known"] else
                  "<div class='lc-d'>Tract size unknown: enter acreage below "
                  "to narrow the driveway, power and survey ranges.</div>")
    existing = cost.get("existing_buildings")
    st.markdown(
        CARD_CSS + "<div class='lc-costbox'>"
        f"<div class='lc-q'>{html.escape(plan['cost_title_existing'] if existing else plan['cost_title'])}</div>"
        + (f"<div class='lc-d'><b>{html.escape(existing.split(':')[0])}"
           f"</b>:{html.escape(existing.split(':', 1)[1])}</div>"
           if existing else "") +
        f"<div class='lc-total'>Typically <b>{_money(cost['typical'])}"
        f"</b> one-time <span class='lc-d'>(likely range "
        f"{_range(cost['p10'], cost['p90'])})</span> "
        f"<span class='lc-conf' title='{cost['confidence']} confidence'>"
        f"{CONFIDENCE_ICON[cost['confidence']]} {cost['confidence']}"
        "</span></div>" + acres_note
        + (f"<div class='lc-d'>Every year: <b>{_range(*annual)}/yr</b>"
           "</div>" if annual else "")
        + f"<details class='lc-more'><summary>See the "
          f"{len(cost['items']) + len(cost['annual'] if annual else [])} "
          "cost lines</summary>"
        + cost_rows_html(cost["items"])
        + (cost_rows_html(cost["annual"], per_year=True) if annual else "")
        + "</details>"
        + "".join(f"<div class='lc-d' style='margin-top:8px'><b>Not "
                  f"priced</b> · {html.escape(text)}</div>"
                  for text in (cost.get("not_priced") or [])
                  + plan["cost_not_priced"])
        + confidence_note_html(cost)
        + f"<div class='lc-src'>{html.escape(COST_NOTE)} Tap a line for "
        "what it's based on.</div></div>", unsafe_allow_html=True)


def tract_summary(R, facts, in_title=False):
    """One line about the tract. in_title: acreage and county are already
    in the heading, so leave them out."""
    parcel = R["parcel"]
    parts = []
    if parcel and R["parcel_acres"] and not in_title:
        parts.append(f"**{R['parcel_acres']:,.1f}-acre tract**")
    if parcel and parcel.get("match") == "nearest":
        parts.append(f"nearest parcel, {parcel.get('match_distance_m', 0)} m "
                     "from the point")
    if parcel and parcel.get("parcel_id"):
        parts.append(f"parcel {parcel['parcel_id']}")
    if R["county"] and not in_title:
        parts.append(f"{R['county']} County"
                     + (" (unconfirmed: a guess from nearby wells)"
                        if R.get("county_source") == "wells" else ""))
    regulation = facts.get("regulation") or {}
    aquifers = regulation.get("majors") or regulation.get("minors") or []
    tapped = (facts.get("aquifer_match") or {}).get("aquifers") or []
    if tapped and aquifers and aquifers[0] not in tapped:
        # The map's surface aquifer and the aquifer nearby wells actually
        # reach can differ; say both so the header matches the details.
        parts.append(f"nearby wells mostly tap the {and_list(tapped)} "
                     f"(mapped surface aquifer: {aquifers[0]})")
    elif tapped:
        parts.append(f"nearby wells tap the {and_list(tapped)}")
    elif aquifers:
        parts.append(f"over the {aquifers[0]} aquifer")
    parts.append(R["district_name"] or "no groundwater district")
    return " · ".join(parts)


def render_hero(wells):
    st.markdown(
        "<div class='lc-hero'><h2>Is this rural tract worth pursuing "
        "for one home?</h2>"
        "</div>", unsafe_allow_html=True)
    st.markdown("Screen water, septic, legal access, flood and other "
                "site constraints before you spend money. This is an early "
                "check from public records, not a feasibility approval.")
    gw.render_search_box(wells)


def render_acreage_prompt(R):
    with st.container(border=True):
        st.markdown("**" + ("This parcel record looks wrong" if
                            R.get("parcel_suspect") else
                            "No parcel record here") + " — enter the "
                    "tract's acreage** to estimate homesites.")
        st.number_input(
            "Tract acreage", min_value=0.01, max_value=50_000.0,
            value=None, step=1.0, placeholder="e.g. 12.5",
            key=fzp.acres_key(R["lat"], R["lon"]))


def render_overview(facts, R, N, answers, items, site_label, checks,
                    plan=plans.DEFAULT_PLAN):
    lat, lon = R["lat"], R["lon"]
    coords = f"{lat:.4f}, {lon:.4f}"
    in_title = False
    if site_label:
        title = site_label
    elif R["parcel_acres"] and R["county"]:
        title = f"{R['parcel_acres']:,.1f}-acre tract in {R['county']} County"
        in_title = True
    elif R["county"]:
        title = f"Site in {R['county']} County"
    else:
        title = coords
    st.markdown(f"#### {html.escape(title, quote=False)}")
    st.markdown(tract_summary(R, facts, in_title)
                + ("" if title == coords else f" · {coords}"))
    parcel = R["parcel"] or {}
    if R["parcel_error"]:
        st.warning("The parcel service didn't respond, so tract checks "
                   "(flood, soils, pipelines, road frontage) are missing. "
                   "Try again shortly.")
    elif site_blocked(R):
        st.warning(site_blocked(R)["text"])
    elif (checks or {}).get("water", {}).get("in_water"):
        st.info("The USGS water map shows this exact point inside "
                f"{checks['water'].get('name') or 'a ' + checks['water']['kind']}"
                ". It may be a pond on the tract or shoreline map error; "
                "check where the buildable ground is.")
    elif not parcel:
        st.caption("No parcel record at this point; answers use the point "
                   "itself and the acreage you entered.")
    elif parcel.get("match") == "nearest":
        st.warning(f"No parcel contains this exact point; showing the "
                   f"nearest one, {parcel['match_distance_m']} m away. "
                   "Confirm it's the right tract on the map.")
    if R.get("county_source") == "wells":
        st.warning("We couldn't confirm the county: with no parcel record "
                   "and no answer from the Census lookup, the county is a "
                   "guess from nearby wells. Septic, platting and floodplain "
                   "rules depend on it, so confirm it with the county "
                   "appraisal district.")
    geo = (checks or {}).get("geo") or {}
    if geo.get("other_county"):
        st.info(f"Near the {geo['county']}/{geo['other_county']} County "
                f"line: the land may continue into {geo['other_county']} "
                "County. Each county has its own appraisal district, rules "
                "and septic authority.")
    if st.session_state.get("_lc_asof_note"):
        st.info(st.session_state["_lc_asof_note"])
    gw.render_candidate_prompt("land")

    v = verdict(answers, facts, R, checks, plan)
    render_verdict(v, facts, R, answers)
    if v.get("failed"):
        # A failed lookup isn't cached, so a rerun asks the service again.
        st.button("Retry the checks that couldn't run", key="lc_retry",
                  help="Asks the map services again. Checks that worked "
                       "aren't repeated.")
    # The asking price is the number buyers screenshot: right under the
    # verdict, ahead of the lists.
    render_price(R, v, plan)
    render_uncertainty(answers, plan)
    render_checklist(items, lat, lon)
    map_col, cost_col = st.columns([1, 1], gap="medium")
    with map_col:
        fzp.render_map(R, height=360)
    with cost_col:
        render_costs(v)
    render_homesite_screen(R, checks)
    render_water_path_comparison(facts, R, checks, v["cost"])
    if not R["parcel_acres"]:
        render_acreage_prompt(R)
    render_cards(answers, plan)



def md_safe(text):
    """Keep '$' from being read as math in Streamlit markdown."""
    return str(text).replace("$", "\\$")


def render_checklist(items, lat, lon):
    """The due-diligence checklist, up front: every step with who to call,
    tickable, and downloadable."""
    if not items:
        return
    completed = sum(
        bool(st.session_state.get(todo_key(lat, lon, n, task)))
        for n, (task, _, _) in enumerate(items, 1))
    with st.container(border=True):
        st.markdown("### Before you buy: your due-diligence checklist")
        st.caption(f"Built from the findings above, most important first · "
                   f"{completed} of {len(items)} steps complete. Progress is "
                   "kept for this tract during this session; download the "
                   "list to save or share it.")
        for n, (task, why, who) in enumerate(items, 1):
            st.checkbox(f"**{n}. {link_contacts(md_safe(task))}**",
                        key=todo_key(lat, lon, n, task))
            st.markdown(f"**Who to call:** {link_contacts(md_safe(who))}")
            st.caption(link_contacts(md_safe(why)))
        progress = [
            bool(st.session_state.get(todo_key(lat, lon, n, task)))
            for n, (task, _, _) in enumerate(items, 1)]
        st.download_button(
            "Download due-diligence checklist",
            data=checklist_csv(items, progress),
            file_name=f"land_checklist_{lat:.4f}_{lon:.4f}.csv",
            mime="text/csv",
            help="Includes each action, why it matters, who to contact, "
                 "and its current completion status.")


def todo_key(lat, lon, number, task):
    """Keep checklist completion separate for each tract and action."""
    return f"lc_todo_{lat:.4f}_{lon:.4f}_{number}_{task[:20]}"


def checklist_csv(items, completed):
    """A portable checklist with current completion status."""
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["Status", "Action", "Why", "Contact"])
    for (task, why, who), done in zip(items, completed):
        writer.writerow(["Done" if done else "To do", task, why, who])
    return output.getvalue()


def price_columns(fig):
    """The asking-price figures as flat columns (empty without a price)."""
    ps = (fig or {}).get("per_homesite")
    return {
        "asking_price": round(fig["price"]) if fig else None,
        "price_per_acre": (round(fig["price_per_acre"])
                           if fig and fig["price_per_acre"] else None),
        "price_per_buildable_acre": (
            round(fig["price_per_buildable_acre"])
            if fig and fig["price_per_buildable_acre"] else None),
        "effective_cost_per_homesite_low": round(ps[0], -2) if ps else None,
        "effective_cost_per_homesite_high": round(ps[1], -2) if ps else None,
        "all_in_one_home": (round(fig["one_home"], -2)
                            if fig and fig["one_home"] else None),
    }


def key_fields(facts, R, answers, plan=plans.DEFAULT_PLAN,
               asking_price_usd=None):
    """One flat row per tract: what batch CSVs and comparisons show."""
    v = verdict(answers, facts, R, R.get("checks") or {}, plan)
    by_q = {a["question"]: a for a in answers}
    parcel = R["parcel"] or {}
    systems = ((facts.get("regulation") or {}).get("systems")
               or (R["utility"] or {}).get("inside") or [])
    cost = (site_report.well_cost(facts))
    soils = (R["soils"] or {}).get("summary") or {}
    road = (R.get("checks") or {}).get("road") or {}
    flood = R["flood"] or {}
    row = {
        "planned_use": plans.label(plan),
        "overall": STATUS["failed" if v["rating"][0] == "unknown"
                          and v["failed"] else v["rating"][0]][1],
        "overall_detail": v["rating"][1],
        "county": (f"{R['county']} (unconfirmed)"
                   if R["county"] and R.get("county_source") == "wells"
                   else R["county"]),
        "parcel_id": parcel.get("parcel_id"),
        "acres": R["parcel_acres"] or R["inputs"]["acres"],
        "water_source": (f"Utility: {utility_name(systems[0])}" if systems
                         else "Private well"),
        "depth_to_water_ft": (round(facts["level_ft"])
                              if facts.get("level_ft") is not None else None),
        "well_cost_low": round(cost[0], -2) if cost else None,
        "well_cost_high": round(cost[1], -2) if cost else None,
        "septic_soils_very_limited": (round(soils.get("Very limited", 0), 2)
                                      if soils else "not checked"),
        "floodplain_share": (round(flood.get("sfha_share", 0), 3)
                             if flood.get("mapped") else
                             "not checked" if (not flood
                                               or flood.get("error"))
                             else None),
        "road_access": ("fronts " + ", ".join(road.get("roads") or [])
                        if road.get("fronts_road") else
                        "no frontage" if road and not road.get("error")
                        else "not checked"),
        "homesites_wells_low": ((R.get("private_low") or {}).get("max_lots")
                                if R["lots_ready"] else None),
        "homesites_wells": ((R["private"] or {}).get("max_lots")
                            if R["lots_ready"] else None),
        "homesites_public_water": ((R["public"] or {}).get("max_lots")
                                   if R["lots_ready"] else None),
        "road_frontage_ft": (round((R.get("frontage") or {}).get(
            "total_ft", 0)) if R.get("frontage") else None),
        "homesites_by_frontage": (
            f"{R['frontage']['lots_fewest']}-{R['frontage']['lots_most']}"
            if R.get("frontage") else None),
        "edwards_zone": ", ".join(sorted(edwards.SHORT.get(k, k) for k in
                                         (R.get("edwards_shares") or {}))),
        **price_columns(price_figures(R, v, asking_price_usd)),
        "buildable_cost_typical": (None if v["cost"].get("hidden")
                               else round(v["cost"]["typical"], -2)),
        "buildable_cost_p10": (None if v["cost"].get("hidden")
                               else round(v["cost"]["p10"], -2)),
        "buildable_cost_p90": (None if v["cost"].get("hidden")
                               else round(v["cost"]["p90"], -2)),
        "buildable_cost_confidence": v["cost"]["confidence"],
        "land_value": parcel.get("land_value"),
        "improvement_value": parcel.get("improvement_value"),
        "existing_buildings_likely": bool(v["cost"].get(
            "existing_buildings")),
        "annual_cost_low": (round(v["cost"]["annual_total"][0], -1)
                            if v["cost"]["annual_total"] else None),
        "annual_cost_high": (round(v["cost"]["annual_total"][1], -1)
                             if v["cost"]["annual_total"] else None),
        "top_risks": " | ".join(risk_text(a) for a in v["risks"]),
        # Lookups that couldn't run: those columns above read "not checked"
        # and the cards' status reads "failed", never a reassuring value.
        "lookups_not_checked": ", ".join(v["failed"]),
    }
    for question, label in TOPIC.items():
        a = by_q.get(question)
        row[f"status_{label.lower().replace(' & ', '_').replace(' ', '_')}"] = (
            display_status(a) if a else None)
    return row


def acreage_origin(R):
    """Where the tract's acreage comes from, in words: the appraisal roll's
    legal acreage, the parcel map's own area, or the mapped outline (when
    the record has no acreage)."""
    parcel = R.get("parcel") or {}
    if parcel.get("acres"):
        return ("appraisal roll" if parcel.get("acres_source") == "legal"
                else "parcel map area")
    return "area of the mapped outline"


def summary_rows(R, facts, checks):
    parcel = R["parcel"] or {}
    regulation = facts.get("regulation") or {}
    aquifers = regulation.get("majors") or regulation.get("minors") or []
    road = (checks or {}).get("road") or {}
    rows = [
        ("Location", f"{R['lat']:.5f}, {R['lon']:.5f}"),
        ("County", f"{R['county']} County" if R["county"] else "—"),
        ("Parcel ID", parcel.get("parcel_id") or "—"),
        ("Acreage", f"{R['parcel_acres']:,.2f} acres "
         f"({acreage_origin(R)})"
         if R["parcel_acres"] else
         (f"{R['inputs']['acres']:,.2f} acres (entered)"
          if R["inputs"]["acres"] else "unknown")),
        ("Appraisal", (parcel.get("appraisal_district") or "—").title()),
        ("Aquifer", aquifers[0] if aquifers else "none mapped"),
        ("Groundwater district", R["district_name"] or "none"),
        ("Well search radius", f"{facts['radius']:g} mi (driller reports "
         "used for the water figures)" if facts.get("radius") else "—"),
        ("Road frontage", ", ".join(road.get("roads") or []) or "none found"
         if road.get("fronts_road") else
         ("none found" if road and not road.get("error") else "not checked")),
    ]
    return rows


def report_payload(facts, R, answers, items, site_label, prepared_by=None,
                   logo_bytes=None, plan=plans.DEFAULT_PLAN,
                   asking_price_usd=None):
    lat, lon = R["lat"], R["lon"]
    parcel = R["parcel"] or {}
    checks = R.get("checks") or {}
    v = verdict(answers, facts, R, checks, plan)
    fig = price_figures(R, v, asking_price_usd)
    price_rows = ([(label, f"{value} ({note})")
                   for label, value, note in price_tiles(fig, R, plan)]
                  if fig else [])
    if fig:
        price_rows.insert(0, ("Asking price", _money(fig["price"])))
    return {
        "title": site_label or f"{lat:.4f}, {lon:.4f}",
        "lat": lat, "lon": lon, "rings": parcel.get("rings"),
        "flood_rings": (R["flood"] or {}).get("flood_rings"),
        "summary_rows": ([("Planned use", plans.label(plan))]
                         + price_rows + summary_rows(R, facts, checks)),
        "verdict": v,
        "answers": [{**a, "kind": display_status(a)}
                    for a in plans.ordered_answers(answers, plan)],
        "checklist": items,
        "prepared_by": prepared_by, "logo_bytes": logo_bytes,
        "data_as_of": (data_dates().get("wells_through")
                       or data_dates().get("wells")),
        "cost_note": COST_NOTE,
        "risk_text": risk_text,
    }


def _log_pdf(county, branded):
    """Usage log for a PDF download (runs in the script thread on click)."""
    usage.log("pdf_created", county=county, branded=branded)
    usage.log("pdf_downloaded", county=county)
    if features.flag("EMAIL_CAPTURE"):
        usage.save_email(st.session_state.get("lc_email"), county)


def render_report_download(facts, R, answers, items, site_label,
                           plan=plans.DEFAULT_PLAN):
    price = st.session_state.get(price_key(R["lat"], R["lon"]))
    st.markdown("#### Land report (PDF)")
    if not features.allowed("pdf_report"):
        st.info("The full PDF report is part of the paid plan.")
        return
    with st.container(border=True):
        branding = features.allowed("broker_branding")
        name_col, logo_col = st.columns(2)
        prepared_by = name_col.text_input(
            "Prepared by (optional)", key="lc_prepared_by",
            placeholder="Your name or brokerage") if branding else None
        logo = logo_col.file_uploader(
            "Logo (optional, PNG or JPG)", type=["png", "jpg", "jpeg"],
            key="lc_logo") if branding else None
        email_ok = True
        if features.flag("EMAIL_CAPTURE"):
            email = st.text_input(
                "Email (we'll use it only to follow up about the report)",
                key="lc_email", placeholder="you@example.com")
            email_ok = bool(re.match(r"[^@\s]+@[^@\s]+\.[^@\s]+$",
                                     email or ""))
        payload = report_payload(
            facts, R, answers, items, site_label,
            (prepared_by or "").strip() or None,
            logo.getvalue() if logo else None, plan, price)
        # One click: the PDF is built when the button is pressed (a
        # callable runs on its own thread, so no Streamlit calls inside).
        st.download_button(
            "📄 Download PDF report", data=lambda: pdf_report.build_pdf(
                payload),
            file_name=f"land_report_{R['lat']:.4f}_{R['lon']:.4f}.pdf",
            mime="application/pdf", type="primary", width="stretch",
            disabled=not email_ok, on_click=_log_pdf,
            args=(R["county"], bool(prepared_by or logo)),
            help="Builds the report with map imagery; takes a few seconds.")
        if not email_ok and features.flag("EMAIL_CAPTURE"):
            st.caption("Enter your email to download the PDF.")
    st.caption(
        "A screening summary from public records, not a survey, title "
        "opinion, engineering study or water test. Confirm every "
        "requirement with the agency named.")


def _report_parts(doc):
    style = re.search(r"<style>(.*?)</style>", doc, re.S)
    body = re.search(r"<body>(.*?)</body>", doc, re.S)
    return (style.group(1) if style else ""), (body.group(1) if body else "")


def buyer_report_html(facts, R, answers, items, site_label):
    e = html.escape
    lat, lon = R["lat"], R["lon"]
    title = site_label or f"{lat:.4f}, {lon:.4f}"
    cards = "".join(
        f"<div class='card'><div class='q'>{e(a['question'])}</div>"
        f"<div class='h'>{STATUS[display_status(a)][0]} "
        f"{e(STATUS[display_status(a)][1])} · {e(a['headline'])}</div>"
        + "".join(f"<p>{_md_inline(d)}</p>" for d in a["details"])
        + "</div>" for a in answers)
    todo = "".join(
        f"<li>☐ <b>{e(task)}</b> — {e(why)}<br><span class='fine'>Who: "
        f"{e(who)}</span></li>" for task, why, who in items)
    cost = (site_report.well_cost(facts))
    water_style, water_body = _report_parts(
        site_report.report_html(facts, cost, site_label))
    if R["lots_ready"]:
        dev_style, dev_body = _report_parts(fzp.report_html(
            lat, lon, R["parcel"], R["inputs"]["acres"], R["private"],
            R["public"], R["strategies"], R["district_name"], R["district"],
            R["assumptions"], R["local"], R["state"], R["soils"],
            R["septic_rules"], R["flood"], R["constraints"], R["terrain"]))
    else:
        dev_style, dev_body = "", ("<h2>Homesites</h2><p>Not estimated: "
                                   "no parcel record and no acreage entered."
                                   "</p>")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Land report — {e(title)}</title>
<style>
{water_style}
{dev_style}
 .card {{ border: 1px solid #ccc; border-radius: 8px; padding: 8px 14px;
         margin: 8px 0; break-inside: avoid; }}
 .card .q {{ color: #555; font-size: 12px; text-transform: uppercase;
            letter-spacing: .04em; }}
 .card .h {{ font-weight: 600; margin: 2px 0 4px; }}
 .card p {{ margin: 3px 0; }}
 ul.todo li {{ margin: 8px 0; list-style: none; }}
 .part {{ border-top: 3px solid #1b1b1b; margin-top: 36px; }}
</style></head><body>
<h1>Land report</h1>
<p class="sub">{e(title)} · {e(re.sub(r"[*]", "", tract_summary(R, facts)))}
· prepared {date.today():%B %d, %Y} · Texas Land Check</p>
<h2>Answers</h2>{cards}
<h2>Before you buy</h2><ul class="todo">{todo}</ul>
<div class="part">{water_body}</div>
<div class="part">{dev_body}</div>
</body></html>"""


def find_homesite(R, checks):
    """Best building spot (largest flat, flood-free area, nearest a road),
    from the slope grid, flood map and road lines already fetched."""
    cfg = load_config()["homesite"]
    road = checks.get("road") or {}
    return best_homesite(
        R.get("terrain"), (R.get("flood") or {}).get("flood_rings"),
        road.get("named_paths") if not road.get("error") else None,
        cfg["max_slope_pct"]["value"], cfg["pad_acres"]["value"])


LOTS_CFG_PATH = ROOT / "config/lots.yaml"


def measure_frontage(R, checks):
    """Road frontage and how many lots it fits without new roads."""
    parcel = R.get("parcel") or {}
    road = checks.get("road") or {}
    if not parcel.get("rings") or road.get("error"):
        return None
    cfg = load_config(LOTS_CFG_PATH)["frontage"]
    measured = frontage_ft(parcel["rings"], road.get("named_paths"),
                           cfg["road_buffer_m"]["value"])
    per_lot = (cfg["min_lot_frontage_ft"]["low"],
               cfg["min_lot_frontage_ft"]["high"])
    # A big lot can't be a narrow strip: its frontage is at least what a
    # lot of that area needs. (50 ft per lot is for town-size lots.)
    lot_acres = (R.get("private") or {}).get("lot_acres")
    if lot_acres:
        floor = min_frontage_for_area(
            lot_acres, cfg["max_lot_depth_to_width"]["value"])
        per_lot = (max(per_lot[0], floor), max(per_lot[1], floor))
    fewest, most = lots_by_frontage(measured["total_ft"], per_lot)
    # Frontage can't create lots the lot-size rules don't allow: cap at the
    # rule-based count, and remember what frontage alone would fit.
    by_frontage = most
    if R.get("lots_ready") and R.get("private"):
        most = min(most, R["private"]["max_lots"])
        fewest = min(fewest, most)
    return {**measured, "lots_fewest": fewest, "lots_most": most,
            "lots_by_frontage_only": by_frontage,
            "per_lot_ft": per_lot,
            "source": cfg["min_lot_frontage_ft"]["based_on"]}


def evaluate_site(wells, lat, lon, radius=5, year_range=(2001, 2100),
                  supply_only=True, plan=plans.DEFAULT_PLAN):
    """Every fact, answer and checklist item for one site. No rendering, so
    batch mode and the regression tests use exactly what the page shows."""
    N = gw.nearby(wells, lat, lon, radius, year_range, supply_only)
    R = fzp.compute(wells, lat, lon, radius, gw.within_radius)
    county = R["county"] or N["county"]
    facts = site_report.collect(wells, N["near"], lat, lon, radius, county,
                                N["dry_rate"], N["state_dry_rate"])
    parcel = R["parcel"] or {}
    checks = buyer_checks.run_all(
        lat, lon, fzp.rings_key(parcel) if parcel.get("rings") else None)
    R["checks"] = checks
    R["homesite"] = find_homesite(R, checks)
    R["frontage"] = measure_frontage(R, checks)
    return (facts, R, N, all_answers(facts, R, checks),
            plans.order_checklist(checklist(facts, R, N, checks, plan), plan))


SKELETON = (CARD_CSS + "<div class='lc-grid'>" + "".join(
    "<div class='lc-card unknown' style='opacity:.45'>"
    "<div class='lc-q'>Checking…</div><div class='lc-h'>&nbsp;</div>"
    "<p class='lc-d'>&nbsp;</p><p class='lc-d'>&nbsp;</p></div>"
    for _ in range(6)) + "</div>")

DETAIL_VIEWS = ["Water", "Septic & soils", "Flood, slopes & pipelines",
                "Lots & water systems", "Rules & contacts", "Drillers & data"]


def log_site(R, answers, facts=None):
    parcel = R["parcel"] or {}
    failed = failed_lookups(R, facts)
    statuses = {k: sum(display_status(a) == k for a in answers)
                for k in STATUS}
    match = parcel.get("match") or ("error" if R["parcel_error"] else "none")
    usage.log_once(f"site_{R['lat']}_{R['lon']}", "site_checked",
                   county=R["county"], parcel=match, failed=failed,
                   statuses=statuses,
                   edwards=bool(R.get("edwards_shares")))
    if match in ("none", "error"):
        usage.log_once(f"noparcel_{R['lat']}_{R['lon']}", "no_parcel",
                       county=R["county"], reason=match)


def render_details(wells, lith, facts, R, N, lat, lon, radius, year_range):
    st.markdown("#### The details")
    if not features.allowed("details"):
        st.info("Full details (well data, soils, slopes, lot layouts and "
                "rules) are part of the paid plan.")
        return
    # A horizontal radio (not tabs) so only the chosen section runs, and
    # the choice is known for the usage log.
    view = st.radio("Details", DETAIL_VIEWS, key="lc_view", horizontal=True,
                    label_visibility="collapsed")
    if view:
        usage.log_once(f"view_{view}_{lat}_{lon}", "detail_view",
                       county=R["county"], view=view)
    if view == DETAIL_VIEWS[0]:
        gw.render_water_details(wells, lith, N, facts, lat, lon, radius,
                                year_range)
    elif view == DETAIL_VIEWS[1]:
        fzp.render_soils(R["parcel"])
        fzp.render_septic_rules(R["septic_rules"], R["county"],
                                (R["private"] or {}).get("max_lots", 0))
    elif view == DETAIL_VIEWS[2]:
        fzp.render_constraints(R)
        st.divider()
        site_report.render_oil_gas(facts)
    elif view == DETAIL_VIEWS[3]:
        st.caption("Change the acreage or lot size here; the answers above "
                   "update.")
        input_col, yield_col = st.columns([2, 3])
        with input_col:
            fzp.render_inputs(R)
        with yield_col:
            fzp.render_lot_yield(R)
        st.markdown("##### Ways to supply water to the lots")
        fzp.render_strategies(R)
    elif view == DETAIL_VIEWS[4]:
        finding = edwards_finding(R)
        if finding:
            st.subheader("Edwards Aquifer rules")
            for text, cite in finding["lines"]:
                st.markdown(f"- {text}" + (f" *({cite})*" if cite else ""))
            st.caption(finding["source"])
        if water_context.available():
            gw.render_regulation_safe(lat, lon)
        else:
            st.caption("Boundary data isn't built yet.")
    elif view == DETAIL_VIEWS[5]:
        gw.render_drillers_and_data(N, lat, lon, radius, year_range)


# Raw land (no buildings on the appraisal roll), fronting a county road,
# with the district's well rules loaded: the report tells its whole story.
# Real tracts (verified against the parcel service) that show different
# outcomes: Hill Country wells and engineered septic; West Texas pipelines
# and hard water; East Texas on a rural water co-op.
EXAMPLES = (
    (30.76, -98.27, "53-acre tract near Burnet, TX (example)",
     "Hill Country: 53 acres, Burnet County"),
    (32.3, -101.5, "145-acre tract near Big Spring, TX (example)",
     "West Texas: 145 acres, Howard County"),
    (31.5, -94.9, "72-acre tract near Lufkin, TX (example)",
     "East Texas: 72 acres, Angelina County"),
)
EXAMPLE_TRACT = EXAMPLES[0][:3]


def _use_example(index=0):
    gw._set_site(*EXAMPLES[index][:3])


def render_start():
    """Fresh visit: nothing is checked until the user picks a place. Says
    what comes back, and offers real example tracts."""
    with st.container(border=True):
        st.markdown(
            "**Search an address above** (or paste coordinates) to screen a "
            "specific rural tract for one home. A county search gives "
            "area-wide context, not a property-specific answer.")
        a, b, c = st.columns(3)
        a.markdown("**A verdict**  \nWhether anything looks like a "
                   "deal-killer, and what to look into first.")
        b.markdown("**What it costs**  \nA range to make the tract "
                   "buildable: well or water line, septic, power, driveway.")
        c.markdown("**Who to call**  \nA checklist of due-diligence steps "
                   "with the office, phone and website for each.")
        districts, orders = coverage_counts()
        if districts or orders:
            bits = []
            if districts:
                bits.append(f"**{districts[0]} groundwater districts**"
                            f" (about {districts[2]:.0%} of recent well "
                            "drilling inside districts)")
            if orders:
                bits.append(f"**{orders} county septic orders**")
            st.caption("Local rules checked against the source text for "
                       + " and ".join(bits) + ". Elsewhere the state's "
                       "rules apply and the report says what we're missing.")
        st.caption("Try a real example tract:")
        for column, (_, _, _, label), index in zip(
                st.columns(len(EXAMPLES)), EXAMPLES, range(len(EXAMPLES))):
            column.button(label, on_click=_use_example, args=(index,),
                          key=f"lc_example_{index}",
                          use_container_width=True)


MIN_DISTRICT_SHARE = 0.10


@st.cache_data(show_spinner=False)
def county_districts(county, points):
    """Groundwater districts covering a county, from a sample of its well
    locations (share of sampled wells in each district)."""
    try:
        layers = water_context.load_boundaries()
    except FileNotFoundError:
        return []
    counts = {}
    for lat, lon in points:
        for feature in geo.locate(layers["gcd"], lon, lat):
            name = feature.get("DistrictName")
            counts[name] = counts.get(name, 0) + 1
    total = max(len(points), 1)
    # A county's driller reports include a few with the right county but
    # coordinates in a neighbouring one. A district counts for the county
    # only above this share of its wells (the same rule the static county
    # pages use), so one stray well can't put a district on the card.
    return sorted(((n, c / total) for n, c in counts.items()
                   if c / total >= MIN_DISTRICT_SHARE),
                  key=lambda kv: -kv[1])


def county_contact_lines(county, districts=()):
    """Markdown bullets: who to call in this county (appraisal district, tax
    office, TxDOT district, groundwater districts), phones and sites linked.
    districts is [(name, share)] as from county_districts()."""
    lines = []
    for row in county_contacts.directory(county):
        site = row["website"].removeprefix("https://").removeprefix(
            "http://").rstrip("/")
        lines.append(
            f"**{row['office']}** ({row['why'].lower()}): "
            + link_contacts(" · ".join(x for x in (row["phone"], site) if x)))
    # The district that holds most of the county's wells, plus any other
    # that covers a real share (not a sliver at the county line).
    keep = [d for i, d in enumerate(list(districts)[:3])
            if i == 0 or d[1] >= 0.1]
    for name, _ in keep:
        contact = gcd_contact(name)
        if contact:
            lines.append(f"**{name}** (well registration, permits and "
                         "spacing rules): "
                         + link_contacts(_contact_text(contact)))
    return lines


def render_area(wells, county):
    """A county was picked: county-wide figures only, then pick a tract."""
    summary = area_summary.county_summary(
        wells, county, site_report.state_distributions_range(wells))
    town = st.session_state.get("gw_town")
    if town and town.get("name"):
        st.info(
            f"**{html.escape(town['name'])} is a town, not a tract.** Pick "
            "your tract on the map below, or search its street address, "
            "coordinates or appraisal-district ID (for example, "
            "\"parcel 849736 Anderson\"). Below the map: what land buyers "
            f"should know about {html.escape(county)} County.")
        gw.render_candidate_prompt("town")
        pts = area_summary.county_wells(wells, county)
        gw.render_area_map(pts.sample(min(len(pts), 3000), random_state=0),
                           (town["lat"], town["lon"]), town=town)
    st.markdown(f"#### {html.escape(county)} County: what land buyers should "
                "know")
    if summary is None:
        st.info("No driller reports in this county yet. Search an address "
                "to check a specific tract.")
        return
    st.caption(
        f"County-wide figures from "
        f"{plural(summary['reports'], 'water-supply driller report')} "
        f"({summary['years'][0]}–{summary['years'][1]}). These describe the "
        "county, not any one property: **search an address or click a well "
        "near your tract below** for answers about a specific tract.")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Typical well depth",
              gw.fmt_ft(summary["depth_ft"]) if summary["depth_ft"] else "—")
    c2.metric("Typical depth to water",
              gw.fmt_ft(summary["level_ft"]) if summary["level_ft"] else "—")
    c3.metric("Dry holes",
              f"{summary['dry_rate']:.1%}" if summary["dry_rate"] is not None
              else "—")
    cost = summary["well_cost"]
    c4.metric("Typical new well",
              f"{_money(cost[0])}–{_money(cost[1])}" if cost else "—",
              help="Drilling, casing, pump, tank and line to the house, "
                   "using the county's typical well depths.")
    lines = []
    try:
        change = water_context.load_level_change()
        trend = water_context.water_level_trend(area_summary.county_level_change(
            change, county, water_context.MONITOR_SPAN_YEARS))
    except FileNotFoundError:
        trend = None
    if trend:
        lines.append(
            f"{STATUS[trend['status']][0]} **{trend['headline']}** In "
            f"{plural(trend['wells'], 'state-monitored well')} in the "
            f"county, water is typically {abs(trend['change_ft']):,.0f} ft "
            f"{'deeper' if trend['change_ft'] > 0 else 'shallower'} than in "
            f"2001–2010; {trend['declined_share']:.0%} declined.")
    sample = area_summary.county_wells(wells, county)
    sample = sample.sample(min(len(sample), 150), random_state=0)
    districts = county_districts(
        county, tuple(zip(sample["latitude"].round(4),
                          sample["longitude"].round(4))))
    if districts:
        names = [f"{n} ({share:.0%} of wells)" if len(districts) > 1 else n
                 for n, share in districts[:3]]
        lines.append("Groundwater district: " + "; ".join(names) + ".")
    else:
        lines.append("No groundwater district covers the sampled wells.")
    septic = fz.septic_rules_for(county)
    if septic.get("min_lot_private_well"):
        lines.append(
            f"Septic: at least {_acres(septic['min_lot_private_well'])} per "
            "homesite with its own well"
            + (" under the county's order." if septic.get("local") else
               " under state rules (county order not in our dataset)."))
    if county in (edwards.load_rules().get("counties") or []):
        lines.append("Parts of this county are on the Edwards Aquifer zones, "
                     "which add TCEQ rules for building and septic.")
    for line in lines:
        st.markdown(f"- {line}")
    who = county_contact_lines(county, districts)
    if who:
        st.markdown(f"##### Who to call in {html.escape(county)} County")
        for line in who:
            st.markdown(f"- {line}")
        st.caption("From the Texas Comptroller's county directory, TxDOT "
                   "and the groundwater districts. Offices change; confirm "
                   "before you rely on a number.")
    st.markdown("##### Pick a tract")
    if not town:
        gw.render_candidate_prompt("area")
        gw.render_area_map(sample, summary["center"])


def _save_plan():
    value = st.session_state.get("lc_plan")
    if plans.valid(value):
        st.session_state["_setting_lc_plan"] = value
        usage.log("plan_selected", plan=value)


def plan_control():
    """"What are you planning?" picker. Land check and Batch & compare share
    it (session key lc_plan, backed by _setting_lc_plan so a lost widget
    state or a cleared choice can't change the report). Returns the plan
    id."""
    gw._pin_setting("lc_plan", plans.DEFAULT_PLAN, plans.valid)
    st.segmented_control(
        "What are you planning for these tracts?", list(plans.PLANS),
        format_func=plans.label, key="lc_plan", on_change=_save_plan,
        selection_mode="single",
        help="The facts stay the same. The plan changes which four numbers "
             "lead, how the risks and cards are ordered, the cost wording "
             "and the checklist order.")
    plan = st.session_state.get("_setting_lc_plan", plans.DEFAULT_PLAN)
    st.caption(plans.get(plan)["blurb"])
    return plan


def apply_county_link(wells):
    """A link like ?county=Hays (from the county guide pages) opens the
    county summary. Once per session; only a county we have wells for is
    accepted, so an odd value is ignored, and a link that already carries a
    tract or an area wins."""
    ss = st.session_state
    if ss.get("_lc_county_linked"):
        return
    ss["_lc_county_linked"] = True
    name = st.query_params.get("county")
    if not name or "gw_lat" in ss or "gw_area" in ss or "gw_site_mode" in ss:
        return
    name = " ".join(str(name).split())[:60]
    if name.lower().endswith(" county"):
        name = name[:-7]
    centers = gw.county_centers(wells)
    hit = centers[centers["county"].astype(str).str.lower() == name.lower()]
    if hit.empty:
        return
    row = hit.iloc[0]
    gw._set_site(row["latitude"], row["longitude"], f"{row['county']} County",
                 mode="area", area=str(row["county"]))
    usage.log_once(f"county_link_{row['county']}", "county_link",
                   county=str(row["county"]))


def render(advanced=None):
    wells, lith = gw.load_or_stop()
    apply_county_link(wells)
    gw._init_site()
    restore_from_url()
    render_hero(wells)
    lat, lon, radius, year_range, supply_only = gw.site_settings(
        wells, advanced)
    mode = st.session_state.get("gw_site_mode", "tract")
    if mode == "none":
        render_start()
        sync_url(page=PAGE_NAME)
        return
    if mode == "area" and st.session_state.get("gw_area"):
        county = st.session_state["gw_area"]
        usage.log_once(f"area_{county}", "area_viewed", county=county)
        render_area(wells, county)
        sync_url(page=PAGE_NAME, area=county)
        return

    plan = plans.DEFAULT_PLAN
    placeholder = st.empty()
    placeholder.markdown(SKELETON, unsafe_allow_html=True)
    try:
        facts, R, N, answers, items = evaluate_site(
            wells, lat, lon, radius, year_range, supply_only, plan)
    except Exception as exc:
        placeholder.empty()
        usage.log("error", where="evaluate_site", kind=type(exc).__name__)
        st.error("Something went wrong checking this site. Try again, or "
                 "try a nearby point.")
        return
    placeholder.empty()
    site_label = gw.site_label_for(lat, lon)
    log_site(R, answers, facts)
    saved_on = example_snapshots.info((round(lat, 4), round(lon, 4)))
    if saved_on:
        st.caption(f"Saved example: the map lookups for this tract (parcel, "
                   f"flood, soils, slopes, pipelines, roads and others) were "
                   f"saved on {saved_on} so it loads instantly. Search your "
                   "own tract for live results.")
    render_overview(facts, R, N, answers, items, site_label, R["checks"],
                    plan)
    render_report_download(facts, R, answers, items, site_label, plan)

    st.divider()
    render_details(wells, lith, facts, R, N, lat, lon, radius, year_range)
    sync_url(**permalink_params(R, radius, plan))


# ---------------------------------------------------------
# PERMALINK: a shared link reproduces the same report
# ---------------------------------------------------------

URL_INPUTS = {"acres": float, "lot": float, "flood": int, "ease": int,
              "hpw": int, "price": lambda text: int(float(text))}


def permalink_params(R, radius, plan=plans.DEFAULT_PLAN):
    ss = st.session_state
    params = {"page": PAGE_NAME, "lat": f"{R['lat']:.4f}",
              "lon": f"{R['lon']:.4f}"}
    if ss.get("gw_radius_manual"):
        params["radius"] = radius  # automatic radii are recomputed
    if plan != plans.DEFAULT_PLAN:
        params["plan"] = plan
    price = ss.get(price_key(R["lat"], R["lon"]))
    if price:
        params["price"] = f"{price:g}"
    acres = ss.get(fzp.acres_key(R["lat"], R["lon"]))
    if acres is not None and (not R["parcel_acres"]
                              or abs(acres - R["parcel_acres"]) > 1e-6):
        params["acres"] = f"{acres:g}"
    defaults = {"lot": ("fz_target_lot", 1.0), "flood": ("fz_exclude_flood",
                                                         True),
                "ease": ("fz_easement_ft", 50), "hpw": ("fz_homes_per_well",
                                                        4)}
    for name, (key, default) in defaults.items():
        value = ss.get(key, default)
        if value != default:
            params[name] = (int(value) if isinstance(value, bool)
                            else f"{value:g}")
    as_of = data_dates().get("wells")
    if as_of:
        params["asof"] = as_of
    # No street address or parcel ID goes into the link (owner's rule: no
    # personal data in URLs). The coordinates and settings reproduce the
    # report; the title is rebuilt from the tract's county and acreage.
    return params


def restore_from_url():
    """Apply report inputs from a shared link once per session."""
    ss = st.session_state
    if ss.get("_lc_url_restored"):
        return
    ss["_lc_url_restored"] = True
    query = st.query_params
    lat, lon = ss.get("gw_lat"), ss.get("gw_lon")
    mapping = {"acres": fzp.acres_key(lat, lon), "lot": "fz_target_lot",
               "flood": "fz_exclude_flood", "ease": "fz_easement_ft",
               "hpw": "fz_homes_per_well"}
    if lat is not None:
        mapping["price"] = price_key(lat, lon)
    for name, key in mapping.items():
        if name in query:
            try:
                value = URL_INPUTS[name](query[name])
                ss[key] = bool(value) if name == "flood" else value
            except ValueError:
                pass
    if plans.valid(query.get("plan")):
        ss["_setting_lc_plan"] = query["plan"]
    as_of = data_dates().get("wells")
    if query.get("asof") and as_of and query["asof"] != as_of:
        ss["_lc_asof_note"] = (f"This link was made with data as of "
                               f"{query['asof']}; the data has since been "
                               f"updated (now {as_of}), so some answers may "
                               "differ.")
