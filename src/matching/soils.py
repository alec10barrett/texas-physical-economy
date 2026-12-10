"""Soil suitability for septic drain fields, from USDA NRCS soil survey data.

Source: NRCS Soil Data Access (SSURGO), https://sdmdataaccess.sc.egov.usda.gov
Interpretation: "ENG - Septic Tank Absorption Fields" (Not limited /
Somewhat limited / Very limited), rated for the major components of each
soil map unit, with the limiting features ("reasons") behind the rating.

Ratings describe soil limitations for a conventional absorption field;
they don't replace the on-site soil evaluation Texas requires, and a
"Very limited" soil can often still use an engineered system.
"""

import requests

from http_identity import USER_AGENT  # noqa: E402

from matching.service_guard import BadServiceReply

SDA_URL = "https://SDMDataAccess.sc.egov.usda.gov/Tabular/post.rest"
RULE = "ENG - Septic Tank Absorption Fields"
CLASSES = ["Not limited", "Somewhat limited", "Very limited", "Not rated"]
MAX_VERTICES = 800


def _query(sql, timeout):
    response = requests.post(SDA_URL, json={"query": sql,
                                            "format": "JSON+COLUMNNAME"},
                             timeout=timeout,
                             headers={"User-Agent": USER_AGENT})
    response.raise_for_status()
    if not response.text.strip():
        return []
    try:
        data = response.json()
    except ValueError as exc:
        raise BadServiceReply("reply wasn't JSON (maintenance page?)") \
            from exc
    if not isinstance(data, dict) or "error" in data:
        raise BadServiceReply("service error or unexpected reply")
    table = data.get("Table") or []
    if not table:
        return []
    header, rows = table[0], table[1:]
    return [dict(zip(header, row)) for row in rows]


def _wkt(rings):
    ring = list(rings[0])
    if len(ring) > MAX_VERTICES:  # keep queries small; area changes little
        step = len(ring) // MAX_VERTICES + 1
        ring = ring[::step]
    if ring[0] != ring[-1]:
        ring.append(ring[0])
    coords = ",".join(f"{x:.6f} {y:.6f}" for x, y, *_ in ring)
    return f"POLYGON(({coords}))"


def septic_suitability(rings, timeout=60):
    """Map units under the tract with their share of its area, septic
    rating and limiting reasons; plus a summary by rating class."""
    wkt = _wkt(rings)
    geom = f"geometry::STGeomFromText('{wkt}', 4326)"
    areas = _query(f"""
        SELECT P.mukey,
               SUM(P.mupolygongeo.STIntersection({geom}).STArea()) AS a
        FROM mupolygon P
        WHERE P.mupolygongeo.STIntersects({geom}) = 1
        GROUP BY P.mukey""", timeout)
    if not areas:
        # "No soil map here" is only believable if the service can still
        # answer a plain question: ask for one known row.
        if not _query("SELECT TOP 1 areasymbol FROM legend", timeout):
            raise BadServiceReply("the soil service returned nothing for a "
                                  "known-good query")
        return None
    total = sum(float(r["a"]) for r in areas) or 1.0
    share = {r["mukey"]: float(r["a"]) / total for r in areas}
    keys = ",".join(f"'{k}'" for k in share)

    comps = _query(f"""
        SELECT mu.mukey, mu.muname, c.cokey, c.compname, c.comppct_r,
               ci.interphrc AS rating
        FROM mapunit mu
        JOIN component c ON c.mukey = mu.mukey AND c.majcompflag = 'Yes'
        LEFT JOIN cointerp ci ON ci.cokey = c.cokey
             AND ci.mrulename = '{RULE}' AND ci.ruledepth = 0
        WHERE mu.mukey IN ({keys})""", timeout)
    if not comps:
        return None  # map units with no rated components: nothing to say
    reasons = _query(f"""
        SELECT c.mukey, ci.rulename, MAX(ci.interphr) AS severity
        FROM cointerp ci JOIN component c ON c.cokey = ci.cokey
        WHERE c.mukey IN ({keys}) AND c.majcompflag = 'Yes'
          AND ci.mrulename = '{RULE}' AND ci.ruledepth <> 0
          AND ci.interphr > 0
        GROUP BY c.mukey, ci.rulename""", timeout)

    units = {}
    for row in comps:
        unit = units.setdefault(row["mukey"], {
            "mukey": row["mukey"], "name": row["muname"],
            "share": share.get(row["mukey"], 0.0), "by_class": {},
        })
        rating = row["rating"] or "Not rated"
        pct = float(row["comppct_r"] or 0)
        unit["by_class"][rating] = unit["by_class"].get(rating, 0) + pct
    for unit in units.values():
        unit["rating"] = (max(unit["by_class"], key=unit["by_class"].get)
                          if unit["by_class"] else "Not rated")
        unit["reasons"] = sorted(
            {r["rulename"] for r in reasons if r["mukey"] == unit["mukey"]
             and float(r["severity"] or 0) >= 0.5})

    summary = {c: 0.0 for c in CLASSES}
    reason_share = {}
    for unit in units.values():
        summary[unit["rating"]] = summary.get(unit["rating"], 0) + unit["share"]
        for reason in unit["reasons"]:
            reason_share[reason] = reason_share.get(reason, 0) + unit["share"]
    return {
        "units": sorted(units.values(), key=lambda u: -u["share"]),
        "summary": summary,
        "reasons": sorted(reason_share.items(), key=lambda kv: -kv[1]),
    }


def plain_reason(rulename):
    """Short, readable label for an NRCS limiting-feature rule name."""
    text = rulename.lower()
    for key, label in [
        ("percolation", "slow percolation"),
        ("bedrock", "shallow bedrock"),
        ("cemented", "cemented pan"),
        ("ground water", "high water table"),
        ("pond", "ponding"),
        ("flood", "flooding"),
        ("slope", "steep slopes"),
        ("filter", "poor filtering (seepage risk)"),
        ("seepage", "seepage risk"),
        ("subsidence", "subsidence"),
        ("large stones", "large stones"),
    ]:
        if key in text:
            return label
    return rulename
