"""The Land check verdict: overall rating, risks and opportunities.

Pure functions over answer cards (dicts with question, status, headline,
and optional "risk_text" / "opportunity"). No Streamlit.
"""

from wording import plural, word

# Most important first, for ordering risks of the same severity.
RISK_ORDER = ["Is there road access?", "Can I get water?",
              "How many homesites could it hold?",
              "Flood, slopes, pipelines?", "Will it take a septic system?",
              "Edwards Aquifer rules?", "Is the water safe to drink?",
              "Will the water last?", "City rules and property taxes?",
              "Wildfire and protected species?",
              "Oil, gas and mineral rights?", "Power and internet?"]

TOPIC = {"Is there road access?": "Access",
         "Can I get water?": "Water supply",
         "How many homesites could it hold?": "Homesites",
         "Flood, slopes, pipelines?": "Land",
         "Will it take a septic system?": "Septic",
         "Edwards Aquifer rules?": "Edwards Aquifer",
         "Is the water safe to drink?": "Water quality",
         "Will the water last?": "Water levels",
         "City rules and property taxes?": "City & taxes",
         "Wildfire and protected species?": "Wildfire & habitat",
         "Oil, gas and mineral rights?": "Minerals",
         "Power and internet?": "Power"}


def display_status(a):
    """What a card's pill, color and tally say. A card whose lookup failed
    (a["failed"], set when a live service didn't answer) reads "failed"
    ("Couldn't check") instead of "unknown" ("Not enough data"), which stays
    for data that genuinely isn't there. A failed card that still found
    something (check/problem) keeps that status."""
    if a.get("failed") and a["status"] == "unknown":
        return "failed"
    return a["status"]


def risk_text(a):
    """How a card reads in the risk list. A card can say what the limit is
    (risk_text) instead of repeating its headline."""
    return (f"{TOPIC.get(a['question'], a['question'])}: "
            f"{a.get('risk_text') or a['headline']}")


def top_risks(answers, n=3, order=None, include_failed=True):
    """The flagged cards that matter most. order: question titles, most
    important first (the plan's); default RISK_ORDER. include_failed=False
    leaves out lookups that couldn't run (the page lists those apart, so the
    count of flags and the list agree)."""
    rank = {q: i for i, q in enumerate(order or RISK_ORDER)}
    # A lookup that couldn't run is something to act on (reload, or ask the
    # agency): it ranks after likely problems and before other items.
    flagged = [a for a in answers
               if a["status"] in ("problem", "check")
               or (include_failed and display_status(a) == "failed")]
    flagged = [a for a in flagged if include_failed
               or display_status(a) != "failed"]
    tier = {"problem": 0, "failed": 1, "check": 2}
    flagged.sort(key=lambda a: (tier[display_status(a)],
                                rank.get(a["question"], 99)))
    return flagged[:n]


def uncertainty_items(answers, order=None):
    """Checks that are missing data or failed, ranked for the chosen plan."""
    rank = {q: i for i, q in enumerate(order or RISK_ORDER)}
    items = [a for a in answers
             if a["status"] == "unknown" or a.get("failed")]
    return sorted(items, key=lambda a: rank.get(a["question"], 99))


def opportunities(answers, wanted=None):
    """Upside worth knowing (lot potential, public water), as text. wanted:
    a function that says whether a card's upside belongs (the plan's)."""
    return [a["opportunity"] for a in answers
            if a.get("opportunity") and (wanted is None or wanted(a))]


def rating(answers, failed=0):
    """Overall verdict. failed = number of lookups that didn't complete
    (service errors); the verdict then says it covers only what ran, so a
    failed flood or road check can't read as "no deal-killers". Cards with
    "not enough data" are named in the headline too: a tract whose water,
    soils or homesites are unknown can't read as clear."""
    counts = {k: sum(a["status"] == k for a in answers)
              for k in ("good", "check", "problem", "unknown", "info")}
    failed = max(failed, sum(bool(a.get("failed")) for a in answers))
    # Cards with no data (the failed ones are said separately).
    nodata = sum(a["status"] == "unknown" and not a.get("failed")
                 for a in answers)
    nodata_text = (f"{nodata} {'checks' if nodata != 1 else 'check'} "
                   f"{'have' if nodata != 1 else 'has'} no data"
                   if nodata else "")
    caveat = (f" ({plural(failed, 'check')} couldn't run — use Retry below)"
              if failed else "")
    scope = "completed" if failed else "had data"
    if counts["problem"]:
        return ("problem", f"{plural(counts['problem'], 'possible deal-killer')}"
                " — look closely before you buy."
                + (f" Also, {nodata_text}." if nodata else "")
                + caveat), counts
    if counts["check"]:
        n = counts["check"]
        items = f"{n} item{'s' * (n != 1)} to look into"
        text = (f"No deal-killers found in the checks that {scope}, but "
                f"{items}" if failed or nodata else
                f"No deal-killers found in the records we checked, but "
                f"{items}")
        text += (f" and {nodata_text}" if nodata else "") + "."
        return ("check", text + caveat), counts
    if failed or nodata:
        return ("unknown", "Not a clear all-clear: no red flags in the "
                f"checks that {scope}"
                + (f", but {nodata_text}" if nodata else "") + "."
                + caveat), counts
    return ("good", "No red flags in the public records we checked. This is a screening, not a clearance."), counts
