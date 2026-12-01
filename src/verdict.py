"""The Land check verdict: overall rating, risks and opportunities.

Pure functions over answer cards (dicts with question, status, headline,
and optional "risk_text" / "opportunity"). No Streamlit.
"""

from wording import plural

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


def risk_text(a):
    """How a card reads in the risk list. A card can say what the limit is
    (risk_text) instead of repeating its headline."""
    return (f"{TOPIC.get(a['question'], a['question'])}: "
            f"{a.get('risk_text') or a['headline']}")


def top_risks(answers, n=3):
    rank = {q: i for i, q in enumerate(RISK_ORDER)}
    flagged = [a for a in answers if a["status"] in ("problem", "check")]
    flagged.sort(key=lambda a: (a["status"] != "problem",
                                rank.get(a["question"], 99)))
    return flagged[:n]


def opportunities(answers):
    """Upside worth knowing (lot potential, public water), as text."""
    return [a["opportunity"] for a in answers if a.get("opportunity")]


def rating(answers):
    counts = {k: sum(a["status"] == k for a in answers)
              for k in ("good", "check", "problem", "unknown")}
    if counts["problem"]:
        return ("problem", f"{plural(counts['problem'], 'possible deal-killer')}"
                " — look closely before you buy."), counts
    if counts["check"]:
        return ("check", "No deal-killers found, but some items to "
                         "check."), counts
    return ("good", "No red flags found in public records."), counts
