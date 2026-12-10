"""Independent and internal-consistency checks for one audited tract.

run_checks(rec, tract) -> list of {check, outcome, detail, card}.
outcome: pass | fail | warn | info | not_checked
  pass          the check ran and agreed
  fail          the check ran and the app contradicts the independent
                source or itself (needs a human look)
  warn          suspicious but not provably wrong
  info          recorded for the reviewer, no verdict
  not_checked   the independent source failed or does not apply: this is
                NOT a pass
`card` is the card question the finding belongs to, or "ALL".
"""

import math
import re

Q_WATER = "Can I get water?"
Q_ROAD = "Is there road access?"
Q_LOTS = "How many homesites could it hold?"
Q_SEPTIC = "Will it take a septic system?"
Q_FLOOD = "Flood, slopes, pipelines?"
Q_QUALITY = "Is the water safe to drink?"
Q_LAST = "Will the water last?"
Q_CITY = "City rules and property taxes?"
Q_POWER = "Power and internet?"
Q_WILD = "Wildfire and protected species?"
Q_MIN = "Oil, gas and mineral rights?"

FAILED_TO_CARD = {"flood": Q_FLOOD, "pipelines": Q_FLOOD, "slopes": Q_FLOOD,
                  "soils": Q_SEPTIC, "road": Q_ROAD, "city": Q_CITY,
                  "electric": Q_POWER, "habitat": Q_WILD,
                  "wildfire": Q_WILD, "parcel": "ALL"}

DOUBT = re.compile(r"not enough|no data|couldn.t|could not|failed|"
                   r"unavailable|not checked|aren.t in our dataset|"
                   r"isn.t in our dataset|unknown|not covered", re.I)
JUNK = re.compile(r"\bnan\b|\(None\)|: None\b|\bNone ft\b|\$None|\$nan|"
                  r"\$-\d|\binf\b|-\d+(\.\d+)? acres")


def _norm(name):
    name = (name or "").lower()
    name = re.sub(r"\b(county|city|town of|village of|town|village)\b", "",
                  name)
    return re.sub(r"[^a-z]", "", name)


def _c(check, outcome, detail="", card="ALL", confidence=None):
    out = {"check": check, "outcome": outcome, "detail": detail,
           "card": card}
    if confidence:
        out["confidence"] = confidence
    return out


def _num_ok(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def _cards(rec):
    return {c["question"]: c for c in rec.get("cards") or []}


def _text(rec):
    parts = []
    for c in rec.get("cards") or []:
        parts.append(c.get("headline") or "")
        parts.extend(c.get("details") or [])
    for t in rec.get("tiles") or []:
        parts.extend(str(x) for x in t)
    for t in rec.get("checklist") or []:
        parts.extend(str(x) for x in t)
    return "\n".join(parts)


def run_checks(rec, tract):
    out = []
    if rec.get("crashed"):
        return [_c("evaluation", "fail", "app crashed: " + rec["crashed"])]
    out += census_checks(rec)
    out += elevation_checks(rec)
    out += county_line_checks(rec)
    out += consistency_checks(rec)
    out += cost_checks(rec)
    out += expectation_checks(rec, tract.get("expect") or {})
    return out


# ------------------------------------------------------------ (a)(c) census

def census_checks(rec):
    out = []
    ind = rec.get("independent") or {}
    census = ind.get("census") or {}
    R = rec.get("R") or {}
    parcel = rec.get("parcel") or {}
    if census.get("error") or not census.get("county"):
        return [_c("census_county", "not_checked",
                   census.get("error") or "no county", "ALL")]
    ccounty = census["county"]
    if R.get("county") and _norm(R["county"]) != _norm(ccounty):
        out.append(_c("census_county", "fail",
                      f"app county {R['county']} vs Census {ccounty}"))
    else:
        out.append(_c("census_county", "pass", f"{ccounty}"))
    if parcel.get("county"):
        if _norm(parcel["county"]) != _norm(ccounty):
            out.append(_c("parcel_county_vs_census", "fail",
                          f"parcel county {parcel['county']} vs Census "
                          f"{ccounty}: county-line or attribution problem"))
        else:
            out.append(_c("parcel_county_vs_census", "pass"))
    city = (rec.get("checks") or {}).get("city") or {}
    if (rec.get("checks") or {}).get("city") is None:
        out.append(_c("city_vs_census_place", "not_checked",
                      "app city lookup missing", Q_CITY))
    else:
        place = census.get("place")
        inside = city.get("inside_city")
        city_card = next((c for c in rec.get("cards") or []
                          if c.get("question") == Q_CITY), None) or {}
        says_disagree = "sources disagree" in (
            city_card.get("headline") or "").lower()
        if says_disagree and place and not inside:
            out.append(_c("city_vs_census_place", "pass",
                          f"Census: inside {place}; the app says the "
                          "sources disagree and to ask the city", Q_CITY))
        elif place and not inside:
            out.append(_c("city_vs_census_place", "fail",
                          f"Census: inside incorporated place {place}; "
                          f"app says outside city limits "
                          f"(ETJ: {city.get('etj_city')})", Q_CITY))
        elif inside and not place:
            out.append(_c("city_vs_census_place", "fail",
                          f"app: inside {inside}; Census: no incorporated "
                          f"place at the point", Q_CITY))
        elif inside and place and _norm(inside) != _norm(place):
            out.append(_c("city_vs_census_place", "fail",
                          f"app {inside} vs Census {place}", Q_CITY))
        else:
            out.append(_c("city_vs_census_place", "pass",
                          inside or "unincorporated", Q_CITY))
        if city.get("etj_city"):
            out.append(_c("etj_claim", "info",
                          f"app says probably in {city['etj_city']} ETJ; "
                          "ETJ boundaries are not published in any "
                          "dataset used here, so this is unverified",
                          Q_CITY))
    return out


# -------------------------------------------------------------- (b) elevation

def elevation_checks(rec):
    out = []
    ind = rec.get("independent") or {}
    el = ind.get("elevation") or {}
    terrain = (rec.get("R") or {}).get("terrain") or {}
    if el.get("error") or el.get("elevation_ft") is None:
        return [_c("usgs_elevation", "not_checked",
                   el.get("error") or "no elevation", Q_FLOOD)]
    if not terrain or (rec.get("R") or {}).get("terrain_error"):
        return [_c("usgs_elevation", "not_checked",
                   "app has no terrain for this tract", Q_FLOOD)]
    z = el["elevation_ft"]
    lo, hi = terrain.get("elev_min_ft"), terrain.get("elev_max_ft")
    if _num_ok(lo) and _num_ok(hi):
        if lo - 30 <= z <= hi + 30:
            out.append(_c("usgs_elevation", "pass",
                          f"USGS {z:.0f} ft inside app range "
                          f"{lo:.0f}-{hi:.0f} ft", Q_FLOOD))
        else:
            out.append(_c("usgs_elevation", "fail",
                          f"USGS {z:.0f} ft outside app range "
                          f"{lo:.0f}-{hi:.0f} ft", Q_FLOOD))
    grid = ind.get("elevation_grid_ft") or []
    relief = terrain.get("relief_ft")
    steep30 = (terrain.get("steep_share") or {}).get("30")
    if len(grid) >= 5 and _num_ok(relief):
        g = max(grid) - min(grid)
        if relief < g - 15:
            out.append(_c("usgs_relief", "fail",
                          f"app relief {relief:.0f} ft but 9 USGS points "
                          f"span {g:.0f} ft", Q_FLOOD))
        elif _num_ok(steep30) and steep30 > 0.10 and g < 10:
            out.append(_c("usgs_relief", "warn",
                          f"app says {steep30:.0%} steeper than 30% but "
                          f"9 USGS points span only {g:.0f} ft", Q_FLOOD))
        else:
            out.append(_c("usgs_relief", "pass",
                          f"app relief {relief:.0f} ft; 9-point USGS "
                          f"span {g:.0f} ft", Q_FLOOD))
    elif _num_ok(relief):
        out.append(_c("usgs_relief", "not_checked",
                      "tract too large or grid lookups failed", Q_FLOOD))
    return out


# ------------------------------------------------------------- county line

def county_line_checks(rec):
    out = []
    ind = rec.get("independent") or {}
    line = ind.get("county_line")
    if line is None:
        return [_c("county_line", "not_checked",
                   "county-line probe not run", "ALL")]
    other = line.get("other_county")
    near = line.get("distance_m")
    corners = line.get("bbox_corner_counties") or []
    census = ind.get("census") or {}
    base = census.get("county")
    parcel = rec.get("parcel") or {}
    acres = parcel.get("acres") or 0
    crosses = [c for c in corners if c and base and _norm(c) != _norm(base)]
    if other is None and not crosses:
        return [_c("county_line", "pass",
                   "no other county within 500 m or at the parcel bbox "
                   "corners")]
    neighbor = other or crosses[0]
    text = _text(rec).lower()
    mentions = (neighbor.lower() in text or "county line" in text
                or "continues" in text or "across the line" in text)
    detail = (f"other county {neighbor}: "
              + (f"{near} m away" if other else "parcel bbox reaches it")
              + f"; parcel {acres:g} acres")
    if mentions:
        out.append(_c("county_line", "info", detail + "; report mentions "
                      "it"))
    elif acres >= 5 or not acres:
        out.append(_c("county_line", "fail",
                      detail + "; report never tells the buyer the land "
                      "may continue into another county (separate "
                      "appraisal district, county rules, septic authority)"))
    else:
        out.append(_c("county_line", "info", detail))
    return out


# ------------------------------------------------------ (d) consistency

def consistency_checks(rec):
    out = []
    R = rec.get("R") or {}
    cards = _cards(rec)
    verdict = rec.get("verdict") or {}
    failed = rec.get("failed_lookups") or []
    parcel = rec.get("parcel") or {}

    # --- lookups that failed vs a clear card
    for name in failed:
        q = FAILED_TO_CARD.get(name, "ALL")
        c = cards.get(q)
        if c and c["status"] == "good":
            out.append(_c("failed_lookup_vs_good", "fail",
                          f"{name} lookup failed but card is 'good'", q))
    rating = (verdict.get("rating") or [None, ""])
    counts = verdict.get("counts") or {}
    recount = {k: sum(c["status"] == k for c in rec.get("cards") or [])
               for k in ("good", "check", "problem", "unknown", "info")}
    if counts and counts != recount:
        out.append(_c("verdict_counts", "fail",
                      f"verdict counts {counts} vs cards {recount}"))
    if rating[0] == "good" and recount.get("problem"):
        out.append(_c("verdict_vs_cards", "fail", "good with a problem"))
    if rating[0] == "good" and failed:
        out.append(_c("verdict_vs_cards", "fail",
                      f"'No red flags' while lookups failed: {failed}"))
    if rating[0] in ("good",) and recount.get("unknown", 0) >= 1:
        out.append(_c("verdict_vs_unknown", "fail",
                      f"verdict '{rating[1]}' while "
                      f"{recount['unknown']} card(s) are 'not enough "
                      "data' (unknown cards are not counted)"))
    elif rating[0] in ("check", "problem") and recount.get("unknown", 0) \
            >= 3 and "no data" not in rating[1] \
            and "couldn't run" not in rating[1]:
        out.append(_c("verdict_vs_unknown", "warn",
                      f"verdict ignores {recount['unknown']} cards with "
                      "no data"))

    # --- good card next to contradicting text
    for q, c in cards.items():
        if c["status"] == "good":
            body = " ".join(c.get("details") or [])
            m = DOUBT.search(body)
            if m:
                out.append(_c("good_card_with_doubt", "warn",
                              f"'good' card contains '{m.group(0)}'", q))
        # junk values
        blob = c["headline"] + " " + " ".join(c.get("details") or [])
        m = JUNK.search(blob)
        if m:
            out.append(_c("junk_value", "fail",
                          f"'{m.group(0)}' in card text", q))

    # --- impossible numbers anywhere in the numeric record
    bad = []

    def scan(x, path=""):
        if isinstance(x, dict):
            for k, v in x.items():
                scan(v, f"{path}.{k}")
        elif isinstance(x, list):
            for i, v in enumerate(x):
                scan(v, f"{path}[{i}]")
        elif isinstance(x, str) and x in ("nan", "inf", "-inf"):
            bad.append(f"{path}={x}")
        elif isinstance(x, (int, float)) and not isinstance(x, bool):
            if not math.isfinite(x):
                bad.append(f"{path}={x}")
    scan(R, "R")
    scan(rec.get("cost"), "cost")
    scan(rec.get("key_fields"), "fields")
    for k in ("acres", "market_value", "land_value", "improvement_value"):
        v = parcel.get(k)
        if _num_ok(v) and v < 0:
            bad.append(f"parcel.{k}={v}")
    if bad:
        out.append(_c("impossible_numbers", "fail", "; ".join(bad[:6])))

    # --- shares
    soils = (R.get("soils") or {}).get("summary") or {}
    if soils:
        total = sum(v for v in soils.values() if _num_ok(v))
        if not 0.97 <= total <= 1.03:
            out.append(_c("soil_shares_sum", "fail",
                          f"soil shares sum to {total:.2f}", Q_SEPTIC))
        else:
            out.append(_c("soil_shares_sum", "pass", f"{total:.2f}",
                          Q_SEPTIC))
    flood = R.get("flood") or {}
    for key in ("sfha_share", "floodway_share"):
        v = flood.get(key)
        if _num_ok(v) and not 0 <= v <= 1.0001:
            out.append(_c("flood_share_range", "fail", f"{key}={v}",
                          Q_FLOOD))
    steep = (R.get("terrain") or {}).get("steep_share") or {}
    if steep and not (steep.get("10", 1) >= steep.get("15", 0) - 1e-9
                      >= steep.get("30", 0) - 2e-9):
        out.append(_c("steep_shares_order", "fail", str(steep), Q_FLOOD))

    # --- lots
    out += lot_checks(rec, R, cards, parcel)

    # --- tiles vs cards
    tiles = {t[0]: t for t in rec.get("tiles") or [] if len(t) >= 2}
    w = tiles.get("Water")
    wc = cards.get(Q_WATER)
    if w and wc:
        tile_public = "public" in str(w[1]).lower()
        card_public = ("serves this area" in wc["headline"]
                       or "service area covers" in wc["headline"])
        if tile_public != card_public:
            out.append(_c("tile_vs_card_water", "fail",
                          f"tile '{w[1]}' vs card '{wc['headline']}'",
                          Q_WATER))
    r = tiles.get("Road access")
    rc = cards.get(Q_ROAD)
    if r and rc:
        tile_front = str(r[1]).lower().startswith("fronts")
        card_front = rc["headline"].lower().startswith("fronts")
        if tile_front != card_front:
            out.append(_c("tile_vs_card_road", "fail",
                          f"tile '{r[1]}' vs card '{rc['headline']}'",
                          Q_ROAD))
    s = tiles.get("Septic")
    sc = cards.get(Q_SEPTIC)
    if s and sc:
        tile_eng = "engineered" in str(s[1]).lower()
        card_eng = "engineered" in sc["headline"].lower()
        both_ask_city = (str(s[1]).lower().startswith("ask the city")
                         and sc["headline"].lower().startswith(
                             "ask the city"))
        if tile_eng != card_eng and not both_ask_city:
            out.append(_c("tile_vs_card_septic", "fail",
                          f"tile '{s[1]}' vs card '{sc['headline']}'",
                          Q_SEPTIC))

    # --- septic headline vs the soil shares behind it
    sc2 = cards.get(Q_SEPTIC)
    if sc2 and sc2["status"] == "good" and soils:
        ok_share = (soils.get("Not limited", 0) or 0) + (
            soils.get("Somewhat limited", 0) or 0)
        if ok_share < 0.5:
            out.append(_c("septic_good_but_soils_poor", "fail",
                          f"card says '{sc2['headline']}' but only "
                          f"{ok_share:.0%} of the soil is rated fair or "
                          f"good (not rated: {soils.get('Not rated')})",
                          Q_SEPTIC))

    # --- private-well water quality shown as a risk on public water
    wq, wa = cards.get(Q_QUALITY), cards.get(Q_WATER)
    if wq and wa and ("serves this area" in wa["headline"]
                      or "service area covers" in wa["headline"]) \
            and wq["status"] in ("problem",):
        out.append(_c("quality_problem_on_public_water", "warn",
                      "water-quality 'problem' comes from private wells "
                      "nearby, but the report says a utility serves the "
                      "tract", Q_QUALITY))

    # --- 'too small' wording vs acreage
    lc = cards.get(Q_LOTS)
    acres_now = R.get("parcel_acres") or (R.get("inputs") or {}).get("acres")
    if lc and "too small" in lc["headline"].lower() and _num_ok(acres_now):
        rule = (R.get("private") or {}).get("rule_min_acres") or 0
        if acres_now >= max(2 * rule, 5):
            out.append(_c("too_small_wording", "fail",
                          f"'{lc['headline']}' for a {acres_now:g}-acre "
                          f"parcel (rule minimum {rule} ac; buildable "
                          f"{R.get('buildable')} ac): the real limit is "
                          "flood/pipeline/slope exclusion, not size",
                          Q_LOTS))
    if lc and R.get("lots_ready") and (wa or {}).get("status") == "unknown" \
            and _num_ok((R.get("private") or {}).get("max_lots")) \
            and R["private"]["max_lots"] >= 10 \
            and "ceiling" not in lc["headline"].lower():
        out.append(_c("lots_with_unknown_water", "warn",
                      f"{R['private']['max_lots']} homesites on wells "
                      "while the water card says there are too few wells "
                      "to judge a private well", Q_LOTS))

    # --- zoning claim in cities that have none
    city0 = (rec.get("checks") or {}).get("city") or {}
    if city0.get("inside_city") == "Houston" and lc \
            and "zoning" in lc["headline"].lower():
        out.append(_c("houston_zoning", "fail",
                      "headline says homesites are 'set by Houston's "
                      "zoning'; Houston has no zoning ordinance", Q_LOTS))

    # --- rounding artefacts: '0% ... floodplain' next to a problem
    fc = cards.get(Q_FLOOD)
    if fc and re.search(r"(^|\s)0% of the tract in the 100-year",
                        fc["headline"]):
        out.append(_c("zero_percent_floodplain", "fail",
                      f"'{fc['headline']}' (status {fc['status']})",
                      Q_FLOOD))

    # --- parcel sanity: acreage vs appraised land value
    pa, lv = parcel.get("acres"), parcel.get("land_value")
    lots_head = " ".join(c.get("headline", "") for c in
                         rec.get("cards") or []
                         if c.get("question") == Q_LOTS).lower()
    if _num_ok(pa) and pa >= 1000 and _num_ok(lv) and lv / pa < 100 \
            and "parcel record looks wrong" not in lots_head:
        out.append(_c("parcel_value_sanity", "warn",
                      f"{pa:,.0f} acres with land value ${lv:,.0f} "
                      "(under $100/acre): the parcel polygon or acreage "
                      "is probably wrong", Q_LOTS))

    # --- 'from the appraisal roll' when the parcel has no acreage
    if not parcel.get("acres"):
        for i in (rec.get("cost") or {}).get("items") or []:
            if "appraisal roll" in (i.get("based_on") or ""):
                out.append(_c("acreage_source_claim", "fail",
                              f"{i['key']}: says acres are 'from the "
                              "appraisal roll' but the parcel has no "
                              "acreage (it is the mapped outline)",
                              "COST BOX"))
                break

    # --- no parcel at all but the report reads as a normal tract
    if not parcel and not any(
            w in _text(rec).lower() for w in
            ("no mapped tract outline", "enter acreage", "couldn't check",
             "isn't inside a parcel", "parcel record")):
        out.append(_c("no_parcel_not_said", "fail",
                      "no parcel found, report never says so"))
    elif not parcel:
        txt = _text(rec).lower()
        cost_tile = " ".join(str(x) for t in rec.get("tiles") or []
                             for x in t if "ost" in str(t[0]))
        if "~$" in cost_tile or ("buildable" in txt and not (
                rec.get("cost") or {}).get("hidden")):
            out.append(_c("no_parcel_priced", "warn",
                          "no parcel/outline, but the report still shows "
                          "a 'cost to make buildable' headline and "
                          "road/water/power answers for the bare point"))
    if parcel.get("match") == "nearest":
        txt = _text(rec).lower()
        if "nearest" not in txt.replace("nearest road", "").replace(
                "nearest mapped road", "") \
                and "next to" not in txt:
            out.append(_c("nearest_parcel_not_said", "warn",
                          f"the point is not inside a parcel; the app "
                          f"used the nearest one "
                          f"({parcel.get('match_distance_m')} m away) "
                          "and the report does not say so"))

    # --- urban: septic and well priced inside a city
    city = (rec.get("checks") or {}).get("city") or {}
    items = {i["key"]: i for i in (rec.get("cost") or {}).get("items")
             or []}
    if city.get("inside_city") and "septic" in items:
        out.append(_c("city_sewer_vs_septic_cost", "warn",
                      f"inside {city['inside_city']} city limits but the "
                      "cost box prices a new septic system as if no "
                      "sewer", Q_SEPTIC))
    return out


def lot_checks(rec, R, cards, parcel):
    out = []
    private = R.get("private") or {}
    low = R.get("private_low") or {}
    public = R.get("public") or {}
    acres = R.get("parcel_acres") or (R.get("inputs") or {}).get("acres")
    buildable = R.get("buildable")
    if R.get("lots_ready") and not R.get("parcel_acres"):
        out.append(_c("lots_without_acreage", "warn",
                      f"no parcel acreage but lots computed from "
                      f"inputs.acres={(R.get('inputs') or {}).get('acres')}",
                      Q_LOTS))
    ml, ll, pl = (private.get("max_lots"), low.get("max_lots"),
                  public.get("max_lots"))
    if all(_num_ok(v) for v in (ml, ll)):
        if ll > ml:
            out.append(_c("homesite_range_order", "fail",
                          f"low {ll} > high {ml}", Q_LOTS))
        if _num_ok(pl) and pl < ml:
            out.append(_c("homesite_range_order", "fail",
                          f"public-water lots {pl} < private-well lots "
                          f"{ml}", Q_LOTS))
    la = private.get("lot_acres")
    if _num_ok(ml) and _num_ok(la) and _num_ok(buildable) and ml > 0:
        if ml * la > buildable * 1.02 + 0.01:
            out.append(_c("lots_vs_acreage", "fail",
                          f"{ml} lots x {la} ac = {ml * la:.1f} ac > "
                          f"{buildable:.1f} buildable", Q_LOTS))
    rule = private.get("rule_min_acres")
    if _num_ok(ml) and ml > 0 and _num_ok(rule) and _num_ok(la) \
            and la < rule - 1e-6:
        out.append(_c("lots_vs_rule", "fail",
                      f"lot {la} ac below rule minimum {rule} ac", Q_LOTS))
    if _num_ok(acres) and acres < 1.0 and _num_ok(ml) and ml >= 1 \
            and not (R.get("regulation") or {}).get("systems"):
        out.append(_c("tiny_parcel_lots", "warn",
                      f"{acres} acres on wells/septic yields {ml} lots",
                      Q_LOTS))
    fr = R.get("frontage") or {}
    if fr:
        if fr.get("lots_fewest", 0) > fr.get("lots_most", 0):
            out.append(_c("frontage_lots_order", "fail", str(fr), Q_LOTS))
        pf = fr.get("per_lot_ft") or [None, None]
        tf = fr.get("total_ft")
        if _num_ok(tf) and all(_num_ok(p) and p > 0 for p in pf):
            if fr.get("lots_most", 0) > tf / pf[0] + 1:
                out.append(_c("frontage_math", "fail",
                              f"{fr.get('lots_most')} lots from {tf:.0f} "
                              f"ft at {pf[0]:.0f} ft/lot", Q_LOTS))
    # the card headline's numbers vs the computed values
    c = cards.get(Q_LOTS)
    if c:
        m = re.search(r"about ([\d,]+)(?:[–-]([\d,]+))? homesites",
                      c["headline"])
        if m and _num_ok(ml):
            lo = int(m.group(1).replace(",", ""))
            hi = int((m.group(2) or m.group(1)).replace(",", ""))
            if hi != ml and lo != ll and hi != ll:
                out.append(_c("lots_headline_vs_numbers", "warn",
                              f"headline {lo}-{hi} vs computed "
                              f"{ll}-{ml}", Q_LOTS))
    return out


# --------------------------------------------------------------------- cost

def cost_checks(rec):
    out = []
    cost = rec.get("cost") or {}
    items = cost.get("items") or []
    road = (rec.get("checks") or {}).get("road") or {}
    parcel = rec.get("parcel") or {}
    R = rec.get("R") or {}
    for i in items + (cost.get("annual") or []):
        lo, hi = i.get("low"), i.get("high")
        if not (_num_ok(lo) and _num_ok(hi)) or lo < 0 or hi < lo:
            out.append(_c("cost_item_range", "fail",
                          f"{i.get('key')}: {lo}..{hi}", "COST BOX"))
    p10, t, p90 = cost.get("p10"), cost.get("typical"), cost.get("p90")
    if all(_num_ok(v) for v in (p10, t, p90)):
        if not p10 - 1 <= t <= p90 + 1:
            out.append(_c("cost_total_order", "fail",
                          f"p10 {p10:.0f} typical {t:.0f} p90 {p90:.0f}",
                          "COST BOX"))
        # headline total vs item sums
        lo_sum = sum(i["low"] for i in items if _num_ok(i.get("low")))
        hi_sum = sum(i["high"] for i in items if _num_ok(i.get("high")))
        if t < lo_sum * 0.6 - 1 or t > hi_sum + 1:
            out.append(_c("cost_total_vs_items", "warn",
                          f"typical {t:.0f} vs item range "
                          f"{lo_sum:.0f}-{hi_sum:.0f}", "COST BOX"))
    keyed = {i["key"]: i for i in items}
    drive = keyed.get("driveway")
    if drive and road.get("fronts_road") and drive["high"] > 25000:
        out.append(_c("driveway_vs_road", "warn",
                      f"driveway up to ${drive['high']:,.0f} though the "
                      "tract fronts a road", "COST BOX"))
    if drive and road and not road.get("fronts_road") \
            and not road.get("error") and drive["low"] < 500:
        out.append(_c("driveway_vs_road", "warn",
                      "tract has no road frontage but the driveway line "
                      "is cheap", "COST BOX"))
    if not R.get("parcel_acres") and items and not cost.get("hidden"):
        out.append(_c("cost_without_acreage", "warn",
                      "cost lines priced with no parcel acreage",
                      "COST BOX"))
    imp = parcel.get("improvement_value")
    if cost.get("existing_buildings") and (imp is None or imp < 25000):
        out.append(_c("existing_buildings_weak", "warn",
                      f"'existing buildings' flagged on improvement "
                      f"value {imp}", "COST BOX"))
    if (not cost.get("existing_buildings")) and imp and imp >= 100000:
        out.append(_c("existing_buildings_missed", "warn",
                      f"improvement value ${imp:,.0f} but no existing "
                      "buildings flagged", "COST BOX"))
    return out


# ------------------------------------------------------ (e) expectations

def _expect_value(exp):
    return exp["value"] if isinstance(exp, dict) else exp


def expectation_checks(rec, expect):
    out = []
    if not expect:
        return out
    R = rec.get("R") or {}
    checks = rec.get("checks") or {}
    cards = _cards(rec)
    electric = checks.get("electric") or []
    elec_text = " ".join(e.get("name", "") for e in electric
                         if isinstance(e, dict))
    grids = {e.get("grid") for e in electric if isinstance(e, dict)
             and e.get("grid")}
    for key, exp in expect.items():
        val = _expect_value(exp)
        conf = exp.get("confidence") if isinstance(exp, dict) else None
        if key == "grid":
            if not electric:
                out.append(_c("expect_grid", "not_checked",
                              "no electric provider returned", Q_POWER,
                              conf))
            elif val == "not ERCOT":
                ok = "ERCOT" not in grids
                out.append(_c("expect_grid", "pass" if ok else "fail",
                              f"app grids {sorted(grids)}; expected not "
                              "ERCOT", Q_POWER, conf))
            else:
                ok = val in grids
                out.append(_c("expect_grid", "pass" if ok else "fail",
                              f"app grids {sorted(grids) or 'none'}; "
                              f"expected {val}", Q_POWER, conf))
        elif key == "electric_any_of":
            ok = any(s.lower() in elec_text.lower() for s in val)
            out.append(_c("expect_electric",
                          "pass" if ok else "fail",
                          f"app: {elec_text or 'none'}; expected one of "
                          f"{val}", Q_POWER, conf))
        elif key == "gcd_any_of":
            name = R.get("district_name") or ""
            ok = any(s.lower() in name.lower() for s in val)
            out.append(_c("expect_gcd", "pass" if ok else "fail",
                          f"app district: {name or 'none'}; expected one "
                          f"of {val}", Q_WATER, conf))
        elif key == "aquifer_any_of":
            reg = R.get("regulation") or {}
            fact_reg = (rec.get("facts") or {}).get("regulation") or {}
            names = " ".join((reg.get("majors") or [])
                             + (reg.get("minors") or [])
                             + (fact_reg.get("majors") or [])
                             + (fact_reg.get("minors") or []))
            ok = any(s.lower() in names.lower() for s in val)
            out.append(_c("expect_aquifer", "pass" if ok else "fail",
                          f"app aquifers: {names or 'none'}; expected "
                          f"{val}", Q_WATER, conf))
        elif key == "edwards_zone":
            zones = " ".join((R.get("edwards_shares") or {}).keys())
            ok = val.lower() in zones.lower()
            out.append(_c("expect_edwards", "pass" if ok else "fail",
                          f"app zones: {zones or 'none'}; expected "
                          f"{val}", "Edwards Aquifer rules?", conf))
        elif key == "oil_gas_active":
            c = cards.get(Q_MIN)
            quiet = c and "little or no" in c["headline"].lower()
            ok = (not quiet) if val else bool(quiet)
            out.append(_c("expect_oil_gas", "pass" if ok else "fail",
                          f"minerals card: {c['headline'] if c else None}",
                          Q_MIN, conf))
        elif key == "mostly_floodplain":
            share = (R.get("flood") or {}).get("sfha_share")
            if not (R.get("flood") or {}).get("mapped") \
                    or not _num_ok(share):
                out.append(_c("expect_floodplain", "not_checked",
                              "flood not mapped / lookup failed",
                              Q_FLOOD, conf))
            else:
                ok = (share > 0.5) == bool(val)
                out.append(_c("expect_floodplain", "pass" if ok else "fail",
                              f"app SFHA share {share:.0%}; expected "
                              f"mostly floodplain={val}", Q_FLOOD, conf))
    return out
