"""Road access, city/ETJ and property tax, power and internet, wildfire and
protected species: the checks land buyers ask about most.

Lookups are cached for a week, run in parallel, time out quickly, and turn
any failure into a specific "not checked" reason instead of breaking the
page.
"""

import csv
import functools
import gzip
import json
import re
from pathlib import Path
from datetime import date

import streamlit as st

import lookup_cache
from broadband import describe
from common import run_in_threads
from costs.config import load_config
from matching import land_context as lc
from wording import and_list

TODAY = f"checked live {date.today().isoformat()}"
CHECKS_CFG = Path(__file__).resolve().parents[2] / "config/checks.yaml"
TIMEOUT = 15


def _rings(rings_key):
    return ([[list(pt) for pt in ring] for ring in rings_key]
            if rings_key else None)


@st.cache_data(ttl=7 * 24 * 3600, show_spinner=False)
def _road(lat, lon, rings_key):
    return lc.road_access(lat, lon, _rings(rings_key), timeout=TIMEOUT)


@st.cache_data(ttl=30 * 24 * 3600, show_spinner=False)
def _water(lat, lon):
    return lc.water_body(lat, lon, timeout=TIMEOUT)


@st.cache_data(ttl=7 * 24 * 3600, show_spinner=False)
def _city(lat, lon):
    return lc.city_status(lat, lon, timeout=TIMEOUT)


@st.cache_data(ttl=7 * 24 * 3600, show_spinner=False)
def _geo(lat, lon):
    near = load_config(CHECKS_CFG)["county"]["near_line_m"]["value"]
    return lc.census_geo(lat, lon, near, timeout=TIMEOUT)


@st.cache_data(ttl=7 * 24 * 3600, show_spinner=False)
def _electric(lat, lon):
    return lc.electric_provider(lat, lon, timeout=TIMEOUT)


@st.cache_data(ttl=7 * 24 * 3600, show_spinner=False)
def _habitat(lat, lon, rings_key):
    return lc.critical_habitat(lat, lon, _rings(rings_key), timeout=TIMEOUT)


@st.cache_data(ttl=7 * 24 * 3600, show_spinner=False)
def _wildfire(lat, lon, rings_key):
    return lc.wildfire_hazard(lat, lon, _rings(rings_key), timeout=TIMEOUT)


@st.cache_data(ttl=30 * 24 * 3600, show_spinner=False)
def _block(lat, lon):
    return lc.census_block(lat, lon, timeout=TIMEOUT)


WARBLER_CSV = (Path(__file__).resolve().parents[2]
               / "data/curated/warbler_range_counties.csv")
WARBLER_SOURCE = ("USFWS ECOS species profile, golden-cheeked warbler: "
                  "counties list (ecos.fws.gov/ecp/species/33)",
                  "retrieved 2026-12-13")


@functools.lru_cache(maxsize=1)
def warbler_counties():
    """({county FIPS}, {lowercase county names}) from the USFWS ECOS
    county list for the golden-cheeked warbler (Texas rows only). Empty
    sets when the file is missing, so the note simply doesn't appear."""
    if not WARBLER_CSV.exists():
        return set(), set()
    with WARBLER_CSV.open(newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle)
                if r.get("State Abbreviation") == "TX"]
    return ({r["County FIPS"] for r in rows},
            {r["County Name"].strip().lower() for r in rows})


def in_warbler_range(geo=None, county=None):
    """True when USFWS lists the warbler in the tract's county. Census
    county FIPS (from the geo lookup) wins; a county name is the fallback."""
    fips, names = warbler_counties()
    code = (geo or {}).get("county_fips") if isinstance(geo, dict) else None
    if code:
        return str(code) in fips
    name = (county or (geo or {}).get("county") or "")
    return str(name).replace(" County", "").strip().lower() in names


BROADBAND_DIR = Path(__file__).resolve().parents[2] / "data/processed/broadband"


@st.cache_resource
def broadband_tables():
    """(blocks, tracts, as_of) from the FCC summary, or None if not built."""
    manifest = BROADBAND_DIR / "manifest.json"
    if not manifest.exists():
        return None
    tables = {}
    for name in ("blocks", "tracts"):
        with gzip.open(BROADBAND_DIR / f"{name}.csv.gz", "rt") as handle:
            summaries = {}
            for row in csv.DictReader(handle):
                summary = {}
                for key, value in row.items():
                    if key == "geoid":
                        continue
                    if key == "provider_names":
                        summary[key] = json.loads(value or "[]")
                    elif key in ("locations", "providers"):
                        summary[key] = int(float(value))
                    else:
                        summary[key] = float(value)
                summaries[row["geoid"]] = summary
            tables[name] = summaries
    return (tables["blocks"], tables["tracts"],
            json.loads(manifest.read_text()).get("as_of_date"))


LOOKUPS = {
    "road": ("TxDOT road map", _road, True),
    "water": ("USGS water map", _water, False),
    "city": ("TxDOT city limits", _city, False),
    "geo": ("Census county and city lookup", _geo, False),
    "electric": ("electric territory map", _electric, False),
    "habitat": ("USFWS critical habitat map", _habitat, True),
    "wildfire": ("USDA Forest Service wildfire map", _wildfire, True),
    "block": ("Census block lookup", _block, False),
}


# What each lookup is called in a buyer's words: (the thing checked, the
# service that answers).
WHAT = {"road": ("road access", "TxDOT's road map"),
        "water": ("open water", "the USGS water map"),
        "city": ("city limits", "TxDOT's city-limits map"),
        "geo": ("the county and city cross-check",
                "the Census geocoder"),
        "electric": ("the electric provider", "the electric service-area "
                                              "map"),
        "habitat": ("protected habitat", "the USFWS critical habitat map"),
        "wildfire": ("wildfire hazard", "the Forest Service wildfire map"),
        "block": ("internet service", "the Census block lookup")}


def failure_sentence(service, kind=None):
    """"TxDOT's road map didn't respond. Try again in a minute." """
    if kind == "incomplete":
        return (f"{service} is being updated and looks incomplete. Try "
                "again later.")
    verb = "timed out" if kind == "timed out" else "didn't respond"
    return f"{service} {verb}. Try again in a minute."


def failed_answer(answer, question, what, service, kind=None, details=(),
                  sources=None, tab=None):
    """A card for a lookup that couldn't run: status unknown, a["failed"],
    and a headline that starts "Couldn't check"."""
    extra = {"tab": tab} if tab else {}
    a = answer(question, "unknown",
               f"Couldn't check {what}: {failure_sentence(service, kind)}",
               details, sources=sources, **extra)
    a["failed"] = True
    return a


def note_failed(a, text):
    """A card that found something but couldn't finish: say what's missing
    first (so it's never hidden under "More") and mark it failed."""
    a["details"].insert(0, "**Couldn't check:** " + text)
    a["shown"] = max(a.get("shown", 1), 2)
    a["failed"] = True
    return a


# How old a saved answer may be before it isn't used as a fallback (days).
# Maps that are fixed datasets can fall back far; maps that change monthly
# can't.
SAVED_MAX_DAYS = {"wildfire": 730, "habitat": 365, "road": 45, "city": 90,
                  "geo": 90, "electric": 90, "block": 365, "water": 365}


# Longest the checks wait for the services (all run at once); a slower one
# counts as timed out and uses its saved answer if there is one.
LOOKUP_DEADLINE_S = 25


def run_all(lat, lon, rings_key):
    """{name: result or {"error": reason}} for every lookup, in parallel.
    A lookup that fails but has a saved answer for this exact place uses it;
    out["_saved"] then maps its name to the date the answer was saved."""
    lat, lon = round(lat, 5), round(lon, 5)
    saved_from = {}

    def job(name):
        _, fn, uses_rings = LOOKUPS[name]
        args = (lat, lon, rings_key) if uses_rings else (lat, lon)
        key = (lat, lon, rings_key if uses_rings else None)

        def run():
            try:
                result = fn(*args)
            except Exception:
                saved = lookup_cache.load(name, key, SAVED_MAX_DAYS.get(
                    name, 30))
                if saved is None or isinstance(saved[0], dict) and \
                        saved[0].get("error"):
                    raise
                saved_from[name] = saved[1]
                return saved[0]
            lookup_cache.save(name, key, result)
            return result
        return run

    names = [n for n in LOOKUPS if n != "block" or broadband_tables()]
    if rings_key is not None:
        # The open-water map only matters for a point with no tract outline
        # (is it a lake?). A parcel with an outline is land, so don't wait
        # on a slow service (10-25 s) or report its failure.
        names.remove("water")
    results = run_in_threads({name: job(name) for name in names},
                             deadline=LOOKUP_DEADLINE_S)
    out = {}
    for name, result in results.items():
        if isinstance(result, lc.RoadMapIncomplete):
            out[name] = {"error": str(result), "failed": True,
                         "kind": "incomplete"}
        elif isinstance(result, TimeoutError) and (saved := lookup_cache.load(
                name, (lat, lon, rings_key if LOOKUPS[name][2] else None),
                SAVED_MAX_DAYS.get(name, 30))) and not (
                isinstance(saved[0], dict) and saved[0].get("error")):
            out[name] = saved[0]
            saved_from[name] = saved[1]
        elif isinstance(result, Exception):
            label = LOOKUPS[name][0]
            text = str(result).lower()
            kind = ("timed out" if "timed out" in text or "timeout" in text
                    else "didn't respond")
            out[name] = {"error": f"The {label} service {kind}; try again "
                                  "in a minute.", "failed": True,
                         "kind": kind}
        else:
            out[name] = result
    if saved_from:
        out["_saved"] = saved_from
    return out


SOURCES = {
    "road": ("TxDOT Roadways (updated monthly); OpenStreetMap roads where "
             "TxDOT shows none", TODAY),
    "water": ("USGS National Hydrography Dataset", TODAY),
    "city": ("TxDOT City Boundaries; ETJ estimated from population, "
             "Tex. Loc. Gov't Code §42.021", TODAY),
    "geo": ("Census geocoder (county and incorporated place)", TODAY),
    "electric": ("PUC of Texas electric service areas (unofficial GIS)",
                 TODAY),
    "electric_fallback": ("HIFLD Electric Retail Service Territories "
                          "(EIA-861; whole-county shapes in places)", TODAY),
    "habitat": ("USFWS Final Critical Habitat", TODAY),
    "wildfire": ("USDA Forest Service Wildfire Hazard Potential 2023",
                 TODAY),
    "parcel": ("TxGIO StratMap Land Parcels (appraisal roll)", TODAY),
}


UPPER = {"Llc": "LLC", "Inc": "Inc.", "Coop": "Co-op", "Elec": "Electric",
         "Tx": "TX", "Wsc": "WSC", "Sud": "SUD", "Of": "of"}


def provider_name(name):
    """Readable utility name. All-caps names (HIFLD) are title-cased;
    'INC.' becomes 'Inc.' exactly once (never 'Inc..')."""
    name = (name or "").strip()
    if name.isupper():
        name = re.sub(r"\b([A-Za-z]+)\b\.?",
                      lambda m: UPPER.get(m.group(1).title(),
                                          m.group(1).title())
                      + ("." if m.group(0).endswith(".")
                         and not UPPER.get(m.group(1).title(), "")
                         .endswith(".") else ""),
                      name)
    return re.sub(r"\s+", " ", name).rstrip(",")


CORPORATE_SUFFIX = re.compile(
    r"(,?\s+(Inc\.?|LLC|L\.?P\.?|Corp\.?|Corporation|Company|Co\.))+$",
    re.IGNORECASE)


def short_provider(name):
    """'Oncor Electric Delivery Company LLC' -> 'Oncor Electric Delivery',
    for headlines; the full name stays in the card details."""
    full = provider_name(name)
    return CORPORATE_SUFFIX.sub("", full).strip() or full


def describe_provider(p):
    kind = {"cooperative": "co-op", "investor-owned": "investor-owned",
            "municipal": "city-owned"}.get(p.get("type"), "utility")
    return f"{kind}, {p['grid']}" if p.get("grid") else kind


def retail_choice(providers):
    """ERCOT retail choice applies where an investor-owned utility in ERCOT
    delivers power; not to co-ops, city utilities, or utilities outside
    ERCOT (e.g. Entergy Texas in MISO)."""
    return any(p.get("type") == "investor-owned"
               and "ERCOT" in (p.get("grid") or "").split("/")
               for p in providers)


def _err(result):
    return isinstance(result, dict) and result.get("error")


STATE_ROUTE = re.compile(
    r"\b(Interstate|US Highway|State Highway|Farm-to-Market|Ranch Road|"
    r"State Loop)\b|\((?:IH|US|SH|FM|RM|SL|BU|SS)\s?\d+[A-Z]?\)|"
    r"^(?:IH|US|SH|FM|RM|SL)\s?\d+[A-Z]?$", re.IGNORECASE)

DRIVEWAY_NOTE = ("A road maintained by the state (an interstate, US or "
                 "state highway, or a farm- or ranch-to-market road) usually "
                 "needs a TxDOT driveway permit for a new driveway. Ask "
                 "TxDOT's local district office before you count on the "
                 "access point.")


def state_roads(names):
    """The names among a tract's road list that look state-maintained."""
    return [n for n in names if STATE_ROUTE.search(n or "")]


def access_answer(checks, has_outline, answer):
    q = "Is there road access?"
    road = checks.get("road")
    src = [SOURCES["road"]]
    if _err(road) or road is None:
        what, service = WHAT["road"]
        return failed_answer(
            answer, q, what, service, (road or {}).get("kind"),
            [(road or {}).get("error"),
             "Until it runs, don't assume the tract has legal access: ask "
             "the seller for the recorded access and check the title "
             "commitment."], sources=src)
    caveat = ("A road on the map isn't the same as legal access: confirm a "
              "recorded right to use it (dedicated public road or "
              "easement) in the title commitment and survey.")
    if not has_outline:
        # A point isn't a tract: touching a road line says nothing about
        # whether a parcel here has frontage or a legal right to the road.
        near = (f" The nearest mapped road is "
                + (road["roads"][0] if road["roads"][0] != lc.GENERIC_ROAD
                   else "one with no name on the map")
                + (f", about {road['nearest_m'] * 3.281:,.0f} ft away"
                   if road.get("nearest_m") else "") + "."
                if road.get("roads") else "")
        return answer(q, "unknown",
                      "Road frontage can't be judged without a tract "
                      "outline.",
                      ["No tract outline was found at this point, so "
                       "there's no boundary to measure against the road "
                       "map." + near, caveat], sources=src)
    if road["fronts_road"]:
        where = "The tract"
        named = [r for r in road["roads"] if r != lc.GENERIC_ROAD]
        return answer(q, "good",
                      (f"Fronts a public road: {', '.join(named)}."
                       if named else "Fronts a road on TxDOT's map (it "
                       "has no name there)."),
                      [f"{where} touches a road in TxDOT's statewide road "
                       "map (state, county and city roads).",
                       DRIVEWAY_NOTE if state_roads(road["roads"]) else None,
                       caveat],
                      sources=src)
    # No public road on TxDOT's map touches the tract. That is a reason to
    # confirm access, not proof there is none: private, ranch and
    # subdivision roads and recorded easements aren't in that map.
    gap = (("The nearest mapped road is "
            + (road["roads"][0] if road["roads"][0] != lc.GENERIC_ROAD
               else "one with no name on the map")
            + f", about {road['nearest_m'] * 3.281:,.0f} ft away.")
           if road["nearest_m"] is not None and road.get("roads") else
           "No public road is mapped within about a mile.")
    osm = road.get("osm_fronts")
    if osm:
        names = sorted({r["name"] for r in osm if r["name"] != lc.GENERIC_ROAD})
        label = ", ".join(names) if names else "an unnamed road"
        private = any(r.get("private") for r in osm)
        track = all(r.get("track") for r in osm)
        kind = ("a road marked private on OpenStreetMap" if private else
                "a dirt or ranch track on OpenStreetMap" if track else
                "a road on OpenStreetMap")
        return answer(
            q, "check",
            f"Touches {label}, which isn't a TxDOT public road: confirm "
            "legal access.",
            [f"TxDOT's public road map shows no road at this tract, but "
             f"OpenStreetMap shows {kind} ({label}) along the boundary. "
             "OpenStreetMap is volunteer-mapped and doesn't say who owns "
             "the road or whether you may use it. Ask the seller for the "
             "recorded access (a county road, a dedicated street, or an "
             "easement) and check it in the title commitment.", caveat],
            sources=src)
    note = ("" if road.get("osm_checked") else
            " OpenStreetMap couldn't be checked either." if
            road.get("osm_error") else "")
    return answer(
        q, "check",
        "No public road mapped at this tract: confirm legal access.",
        ["No public road mapped here; confirm legal access (a recorded "
         "easement) before anything else. Private, ranch and subdivision "
         "roads and easements aren't on TxDOT's map, so this may be a gap "
         "in the map, not a missing road. " + gap + note, caveat],
        sources=src)


ETJ_NOTE = ("Since Sept. 1, 2023, landowners in most ETJs can petition to "
            "be released (Tex. Loc. Gov't Code §§42.101–42.105, SB 2038); "
            "the law has been challenged in court, so ask the city.")


def _place_key(name):
    """'Galveston city' / 'GALVESTON' / 'Galveston County' -> 'galveston'."""
    name = (name or "").lower()
    name = re.sub(r"\b(county|city|town of|village of|town|village)\b", "",
                  name)
    return re.sub(r"[^a-z]", "", name)


def city_tax_answer(checks, parcel, answer, parcel_failed=False):
    q = "City rules and property taxes?"
    city = checks.get("city")
    lines, status = [], "good"
    src = [SOURCES["city"]]
    if _err(city) or city is None:
        what, service = WHAT["city"]
        return failed_answer(
            answer, q, what, service, (city or {}).get("kind"),
            [(city or {}).get("error"),
             "Ask the county whether the tract is inside a city or its "
             "extraterritorial jurisdiction (ETJ), since that changes "
             "which platting and building rules apply."], sources=src)
    elif city.get("inside_city"):
        headline = f"Inside the city limits of {city['inside_city']}."
        lines.append("The city's development rules, building permits and "
                     "subdivision rules apply, and city sewer may be "
                     "required instead of septic. Texas cities regulate "
                     "land use in different ways (Houston, for one, has no "
                     "zoning ordinance), so ask the city's planning office "
                     "what applies.")
        status = "check"
    elif city.get("etj_city"):
        headline = (f"Probably in {city['etj_city']}'s extraterritorial "
                    "jurisdiction (ETJ).")
        lines.append(
            "The ETJ is the area just outside a city's limits where the "
            "city can still regulate how land is divided. "
            f"About {city['city_distance_mi']:,.1f} mi outside the city "
            f"limits; a city this size can regulate subdivision up to "
            f"{city['etj_reach_mi']:g} mi out. In an ETJ the city's platting "
            "rules usually apply along with the county's. This is an "
            "estimate from the city's population: it ignores overlapping "
            "ETJs of nearby cities, annexation agreements and ETJ "
            "releases. " + ETJ_NOTE)
        status = "check"
    else:
        headline = "Outside city limits and probably outside any ETJ."
        lines.append("County rules apply to platting, septic and floodplain; "
                      "Texas counties generally don't zone.")
    geo = checks.get("geo")
    geo_failed = _err(geo)
    first = []   # lines that lead the card
    if geo_failed:
        src.append(SOURCES["geo"])
    elif geo:
        src.append(SOURCES["geo"])
        census_place, tx_city = geo.get("place"), city.get("inside_city")
        if _place_key(census_place) != _place_key(tx_city) and (
                census_place or tx_city):
            headline = ("Sources disagree on whether this is inside city "
                        "limits: ask the city.")
            status = "check"
            first.append(
                "The Census says this point is "
                + (f"inside {census_place}" if census_place else
                   "not inside any incorporated city")
                + ", but TxDOT's city map says "
                + (f"inside {tx_city}" if tx_city else
                   "it's outside every city's limits")
                + ". TxDOT's city polygons can lag annexations. Ask the "
                  "city which applies; nothing below about the city or its "
                  "extraterritorial jurisdiction (ETJ) should be relied "
                  "on until you do.")
            lines = []
        if geo.get("other_county"):
            status = "check"
            first.append(
                f"Near the {geo['county']}/{geo['other_county']} County line "
                f"(another county is within about {geo['near_m']:g} m): the "
                f"land may continue into {geo['other_county']} County. Each "
                "county has its own appraisal district, rules and septic "
                "authority, so confirm which county each part of the tract "
                "is in.")
        pcounty = (parcel or {}).get("county")
        if pcounty and _place_key(pcounty) != _place_key(geo.get("county")):
            status = "check"
            first.append(
                f"The parcel record says {pcounty} County but the Census "
                f"puts this point in {geo['county']} County: ask the "
                "appraisal district which county's records apply.")
    if (parcel or {}).get("match") == "nearest":
        status = "check"
        first.append(
            "No parcel contains the exact point; the appraisal record "
            "below is for the nearest parcel, "
            f"{parcel.get('match_distance_m', 0)} m away. Confirm it's the "
            "tract you mean (check the map and the parcel ID).")
    lines = first + lines
    if parcel:
        src.append(SOURCES["parcel"])
        code = (parcel.get("land_use_code") or "").upper()
        district = (parcel.get("appraisal_district") or "").title()
        value = parcel.get("market_value")
        land, imp = parcel.get("land_value"), parcel.get("improvement_value")
        if land and not imp and value and abs(land - value) < 1:
            split = "all land; no buildings or other improvements recorded"
        else:
            split = "; ".join(p for p in [
                f"land ${land:,.0f}" if land else None,
                (f"buildings and other improvements ${imp:,.0f}"
                 + (f", built {parcel['year_built']}"
                    if parcel.get("year_built") else "")) if imp else
                ("no improvement value recorded" if land else None)] if p)
        who = district or "The county appraisal district"
        year = (f" for tax year {parcel['tax_year']}"
                if parcel.get("tax_year") else "")
        tax_line = (f"{who} values the tract at ${value:,.0f}{year}"
                    + (f" ({split})" if split else "") + "."
                    if value else f"Appraisal record: {who}{year}.")
        lines.append(tax_line)
        if value:
            lines.append("That is the appraisal district's value, not a "
                         "sale price: Texas doesn't require sale prices to "
                         "be disclosed, and district values often lag the "
                         "market.")
        if code.startswith("D1") or code == "D":
            status = "check" if status == "good" else status
            lines.append(
                "Coded as agricultural/open-space land, so it's probably "
                "taxed at ag value. If you change the use (for example, stop "
                "the ag use or build homes), a rollback tax recaptures the "
                "tax savings for the prior 3 years (Tex. Tax Code §23.55; "
                "no interest since HB 3833, 2021). A sale alone doesn't "
                "trigger it, but you must keep qualifying use and may need "
                "to reapply.")
    elif parcel_failed:
        # The city part is answered; the tax part could not be looked up.
        note = ("The statewide parcel service didn't respond, so the "
                "appraisal record (value, tax year, ag use) wasn't checked. "
                "Try again in a minute.")
        if status == "good":
            return failed_answer(
                answer, q, "property taxes",
                "the statewide parcel service", None,
                [headline] + lines, sources=src)
        lines.insert(0, "**Couldn't check:** " + note)
        a = answer(q, status, headline, lines, sources=src)
        a["failed"] = True
        a["shown"] = 2
        return a
    a = answer(q, status, headline, lines, sources=src)
    if (geo or {}).get("other_county") and not _err(geo):
        a["risk_text"] = (f"Near the {geo['county']}/{geo['other_county']} "
                          "County line: the land may continue into "
                          f"{geo['other_county']} County.")
    elif (parcel or {}).get("match") == "nearest":
        a["risk_text"] = ("No parcel contains the exact point; the record "
                          "is for the nearest parcel.")
    elif ((parcel or {}).get("land_use_code") or "").upper().startswith(
            "D1") or ((parcel or {}).get("land_use_code") or "").upper() == "D":
        a["risk_text"] = ("taxed as ag land: ending the ag use (stopping, "
                          "or building homes) triggers a rollback bill for "
                          "the prior 3 years of tax savings.")
    if geo_failed:
        what, service = WHAT["geo"]
        text = ("the Census geocoder didn't respond, so the city limits, the "
                "county and any nearby county line weren't cross-checked. "
                "Try again in a minute.")
        if a["status"] == "good":
            return failed_answer(answer, q, what, service, geo.get("kind"),
                                 [headline] + lines, sources=src)
        note_failed(a, text)
    return a


def internet_line(block):
    """(status, text) for internet service at the tract's census block."""
    tables = broadband_tables()
    if not tables:
        return ("unknown", "FCC broadband data isn't loaded in this app. "
                            "Check the exact address on the National "
                            "Broadband Map (broadbandmap.fcc.gov).")
    if _err(block):
        return ("failed", "Couldn't check internet service: the Census "
                          "block lookup didn't respond. Try again in a "
                          "minute, or check the address at "
                          "broadbandmap.fcc.gov.")
    if not isinstance(block, str):
        return ("unknown", "Internet: the Census block lookup found no "
                           "block for this point, so service wasn't "
                           "checked. Check broadbandmap.fcc.gov.")
    blocks, tracts, as_of = tables
    return describe(blocks.get(block), tracts.get(block[:11]), as_of)


def utilities_answer(checks, answer):
    q = "Power and internet?"
    electric = checks.get("electric")
    lines, src = [], [SOURCES["electric"]]
    if _err(electric) or electric is None:
        what, service = WHAT["electric"]
        internet = internet_line(checks.get("block"))
        return failed_answer(
            answer, q, what, service, (electric or {}).get("kind"),
            [(electric or {}).get("error"),
             "Ask neighbors or the county which utility serves the area, "
             "and what a new line extension costs.", internet[1]],
            sources=src)
    elif not electric:
        status, headline = "check", "No electric provider mapped here."
        lines.append("Ask neighbors or the county which utility serves the "
                     "area, and what a new line extension costs.")
    else:
        status = "good"
        puc = all(p.get("source") == "puc" for p in electric)
        names = [f"{provider_name(p['name'])} ({describe_provider(p)})"
                 + (f", {p['phone']}" if p.get("phone") else "")
                 for p in electric]
        short = [short_provider(p["name"]) for p in electric]
        if len(electric) == 1:
            headline = f"Electric service: {short[0]}"
            lines.append(f"Provider: {names[0]}.")
        elif len(electric) == 2:
            headline = f"Electric service: {short[0]} or {short[1]}"
        else:
            headline = (f"Electric service: {len(electric)} providers map "
                        "here")
        if len(electric) > 1:
            lines.append(
                "Mapped providers: " + "; ".join(names[:4]) + ". "
                + ("Where service areas overlap, more than one utility may "
                   "have the right to serve; ask each which has lines near "
                   "the tract." if puc else
                   "This territory map uses whole-county shapes in places, "
                   "so confirm which one serves the tract."))
        headline = headline.rstrip(".") + "."
        if retail_choice(electric):
            lines.append("In ERCOT's competitive areas the investor-owned "
                         "utility owns the wires and you choose a retail "
                         "electric provider.")
        # Must agree with the cost estimate's electric line (src/costs).
        lines.append("The cost estimate covers a line from the road to the "
                     "house site, assuming the provider's lines run along "
                     "the road. If it has to extend its lines to reach the "
                     "tract, that's extra and not priced: ask the provider "
                     "for a quote.")
        if puc:
            lines.append("The PUC calls these maps unofficial (its official "
                         "maps are on file by county), so confirm with the "
                         "provider.")
        else:
            src = [SOURCES["electric_fallback"]]
    lost = []
    if any(p.get("partial") for p in (electric or [])):
        lost.append("One of the PUC's three electric layers (co-ops, "
                    "investor-owned, city-owned) didn't respond, so another "
                    "provider may serve this tract and be missing here. "
                    "Try again in a minute.")
    internet = internet_line(checks.get("block"))
    lines.append(internet[1])
    if internet[0] in ("good", "check"):
        lines.append("Satellite internet (such as Starlink) isn't counted "
                     "above. It's usually offered in rural areas, but "
                     "check the provider's availability for the exact "
                     "address.")
    if internet[0] == "failed":
        lost.append(internet[1])
    if internet[0] in ("check", "unknown") and status == "good":
        status = internet[0]
    if internet[0] == "unknown":
        # The status stays "unknown" so the gap counts in the tally, but the
        # headline says which half is missing: power was found, internet
        # wasn't checked.
        headline = headline.rstrip(".") + ". Internet wasn't checked."
    if broadband_tables():
        src.append(("FCC National Broadband Map", broadband_tables()[2]))
    a = answer(q, "check" if lost and status == "good" else status,
               headline, lines, sources=src)
    if lost:
        a["details"].insert(0, "**Couldn't check:** " + " ".join(lost))
        a["shown"] = 2
        a["failed"] = True
    return a


def nature_answer(checks, edwards_present, answer, county=None):
    q = "Wildfire and protected species?"
    fire, habitat = checks.get("wildfire"), checks.get("habitat")
    lines, status = [], "good"
    src = [SOURCES["wildfire"], SOURCES["habitat"]]
    lost = []  # [(lookup, kind)] for lookups that couldn't run
    if _err(fire):
        lost.append(("wildfire", fire.get("kind")))
        lines.append(fire["error"])
    elif fire:
        label = fire["label"] or "unknown"
        shares = fire.get("shares") or {}
        spread = ""
        if fire.get("samples", 1) > 1 and len(shares) > 1:
            ranked = sorted(shares.items(), key=lambda kv: -kv[1])
            spread = (" (across the tract: "
                      + ", ".join(f"{share:.0%} {name}"
                                  for name, share in ranked))
        if spread and "non-burnable" in shares:
            spread += ("; non-burnable covers roads, buildings, bare ground "
                       "and open water, which can't carry fire")
        spread += ")" if spread else ""
        if fire["class"] in (4, 5):
            status = "check"
            lines.append(f"Wildfire hazard: {label}{spread}. Expect higher "
                         "insurance cost; clear brush around buildings "
                         "(Texas A&M Forest Service TxWRAP has local "
                         "detail).")
        else:
            lines.append(f"Wildfire hazard: {label}{spread}.")
    else:
        # The map answered but has no rating at this point.
        lines.append("Wildfire hazard: the Forest Service map has no rating "
                     "at this point, so it wasn't checked. Ask your "
                     "insurer.")
        status = "unknown"
    if _err(habitat):
        lost.append(("habitat", habitat.get("kind")))
        lines.append(habitat["error"])
    elif habitat:
        if habitat["on_tract"]:
            status = "problem"
            lines.append("Designated critical habitat on the tract for: "
                         + ", ".join(habitat["on_tract"]) + ". Projects "
                         "with federal permits or funding need USFWS "
                         "consultation.")
        elif habitat["nearby"]:
            status = "check" if status in ("good", "unknown") else status
            lines.append(f"Critical habitat within {habitat['miles']:g} mi "
                         "for: " + ", ".join(habitat["nearby"]) + ".")
        else:
            lines.append(f"No designated critical habitat within "
                         f"{habitat['miles']:g} mi.")
    warbler = in_warbler_range(
        checks.get("geo") if isinstance(checks.get("geo"), dict) else None,
        county)
    if warbler:
        src.append(WARBLER_SOURCE)
        if status in ("good", "unknown") and not lost:
            status = "check"
        lines.append(
            "USFWS lists the golden-cheeked warbler (federally endangered) "
            "in this county. The species has no designated critical habitat, "
            "so the critical habitat map can't show it, and this is a county "
            "list, not a map of habitat on this tract. Clearing mature "
            "oak–juniper woodland can still need review: ask a qualified "
            "biologist or the US Fish and Wildlife Service before "
            "clearing." + (" Caves in this area can also hold protected "
                           "karst invertebrates." if edwards_present
                           else ""))
    elif edwards_present:
        lines.append("In this part of Central Texas, clearing oak–juniper "
                     "woodland can affect golden-cheeked warbler habitat "
                     "(endangered, no mapped critical habitat), and caves "
                     "can hold protected karst invertebrates. A biologist's "
                     "survey before clearing is common.")
    lines = [t for t in lines if t]
    if lost:
        names = and_list([WHAT[n][0] for n, _ in lost])
        services = and_list([WHAT[n][1] for n, _ in lost])
        kinds = {k for _, k in lost}
        kind = kinds.pop() if len(kinds) == 1 else None
        if status in ("check", "problem"):
            # A real finding stands; what couldn't run is said first.
            a = answer(q, status,
                       {"check": "Some wildfire or habitat items to look "
                                 "into.",
                        "problem": "Protected habitat on the tract."}[status],
                       lines, sources=src)
            a["details"].insert(
                0, f"**Couldn't check** {names}: "
                   f"{failure_sentence(services, kind)}")
            a["shown"] = 2
            a["failed"] = True
            return a
        return failed_answer(answer, q, names, services, kind, lines,
                             sources=src)
    headline = {"good": "No wildfire flags or designated critical habitat.",
                "check": "Some wildfire or habitat items to look into.",
                "problem": "Protected habitat on the tract.",
                "unknown": "Wildfire hazard has no rating here."}[status]
    return answer(q, status, headline, lines, sources=src)
