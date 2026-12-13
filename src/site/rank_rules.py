"""Pick which accepted passages a county page shows for each field.

Quote-only records hold every passage a reviewer accepted, including
definitions and sub-items. A page shows the few that most directly state
the requirement. Ranking is deterministic and uses only the quote and its
section label, so it can be explained and tested.
"""
import re

SHOW_PER_FIELD = 3
MIN_SCORE = 2          # below this a passage is filler, not the rule

# a heading word that says the passage is about this field
SECTION_HINT = {
    "registration_required": r"registrat|register|exempt",
    "drilling_permit_required": r"permit|exempt|drilling",
    "tract_size_rules": r"tract|acre|size|spacing|production|exempt",
    "spacing_property_line_ft": r"spacing|location|setback|distance",
    "spacing_other_wells_ft": r"spacing|location|setback|distance",
    "application_before_drilling": r"application|notice|permit|drilling",
    "production_limits": r"production|pumpage|limit|withdraw|allowable",
    "fees": r"\bfees?\b|payment|schedule",
}
DEFINITION = re.compile(
    r"^\W*(?:\(\w{1,3}\)\s*)?[\"“”']?[\w\s\-]{2,40}[\"“”']?\s*[-–—]?\s*"
    r"(?:shall\s+)?mean[s]?\b", re.I)
REQUIREMENT = re.compile(
    r"\b(?:shall|must|no person|is required|are required|prohibited|"
    r"may not|exempt)\b", re.I)
UNIT = re.compile(r"\b(?:feet|ft\.?|acres?|gallons?|gpm|\$\s?\d)", re.I)
MID_ENUM = re.compile(r"^\W*(?:\(?[a-z0-9]{1,3}[.)])\s")
FIRST_ENUM = re.compile(r"^\W*(?:\(a\)|\(1\)|1\.|a\)|A\.)\s")


def rank_key(field, item):
    q, sec = item.get("quote", ""), item.get("section", "") or ""
    s = 0
    if re.search(SECTION_HINT.get(field, "$^"), sec, re.I):
        s += 4
    if re.search(r"definition", sec, re.I) or DEFINITION.match(q):
        s -= 5
    if REQUIREMENT.search(q):
        s += 2
    if field in ("spacing_property_line_ft", "spacing_other_wells_ft",
                 "tract_size_rules", "production_limits", "fees") \
            and UNIT.search(q):
        s += 2
    if q[:1].islower() or (MID_ENUM.match(q) and not FIRST_ENUM.match(q)):
        s -= 4                                   # starts mid-thought
    if field == "fees" and not re.search(r"\bfees?\b|\$\s?\d", q, re.I):
        s -= 4
    if len(re.findall(r"\bRULE\s+\d|\bSECTION\s+\d", q)) > 1:
        s -= 2                                   # several rules in one quote
    if len(q) > 600:
        s -= 1
    return s


def pick(field, items, limit=SHOW_PER_FIELD):
    """Top `limit` items, best first; ties keep document order."""
    keep = [i for i in range(len(items)) if rank_key(field, items[i]) >= MIN_SCORE]
    keep.sort(key=lambda i: (-rank_key(field, items[i]), i))
    return [items[i] for i in keep[:limit]]


def display(rules):
    """{field: items} to show: ranked and capped for quote-only records,
    everything for older hand-curated ones. A passage is shown under one
    field only, the one it ranks highest for (ties: earlier field)."""
    if not rules.get("quotes_only"):
        return rules["fields"]
    fields = rules["fields"]
    owner = {}
    for f, items in fields.items():
        for it in items:
            k = (it.get("quote"), it.get("page"))
            sc = rank_key(f, it)
            if k not in owner or sc > owner[k][0]:
                owner[k] = (sc, f)
    out = {}
    for f, items in fields.items():
        mine = [it for it in items
                if owner[(it.get("quote"), it.get("page"))][1] == f]
        out[f] = pick(f, mine)
    return out
