"""What the buyer plans to do with the land, and what that changes in the
Land check report.

A plan changes presentation, never facts: which four numbers lead, how the
"Look into first" list is ranked, how the cards and the checklist are
ordered, and how the cost box is worded. Every check still runs, and the
overall verdict doesn't depend on the plan.

Pure Python (no Streamlit). Question strings must match the cards' titles
in land_check.py (they are the keys in verdict.TOPIC).
"""

Q_WATER = "Can I get water?"
Q_QUALITY = "Is the water safe to drink?"
Q_LAST = "Will the water last?"
Q_EDWARDS = "Edwards Aquifer rules?"
Q_SEPTIC = "Will it take a septic system?"
Q_LOTS = "How many homesites could it hold?"
Q_ACCESS = "Is there road access?"
Q_POWER = "Power and internet?"
Q_LAND = "Flood, slopes, pipelines?"
Q_CITY = "City rules and property taxes?"
Q_MINERALS = "Oil, gas and mineral rights?"
Q_NATURE = "Wildfire and protected species?"

DEFAULT_PLAN = "build"

PLANS = {
    "build": {
        "label": "Build a home",
        "blurb": ("We lead with water, septic, road access and what it "
                  "costs to make the site buildable."),
        # Most important first; used to rank "Look into first".
        "risk_order": [Q_ACCESS, Q_WATER, Q_SEPTIC, Q_LAND, Q_QUALITY,
                       Q_LAST, Q_POWER, Q_EDWARDS, Q_CITY, Q_NATURE,
                       Q_MINERALS, Q_LOTS],
        "sections": [
            ("Water", [Q_WATER, Q_QUALITY, Q_LAST, Q_EDWARDS]),
            ("Building a home", [Q_SEPTIC, Q_ACCESS, Q_POWER, Q_LAND]),
            ("Land, law and rights", [Q_CITY, Q_MINERALS, Q_NATURE,
                                      Q_LOTS]),
        ],
        "tiles": ["water", "septic", "access", "cost"],
        "cost_title": "Cost to make it buildable (one homesite)",
        "cost_title_existing": ("Cost to make it buildable (one homesite, "
                                "if you build a new home)"),
        "cost_not_priced": [],
        # Upside lines shown (by card). None = all.
        "upside_from": [Q_WATER],
        # Checklist: first match in this list sets the order.
        "checklist_first": ["re-run", "legal access", "well driller",
                            "water connection", "call ", "test the water",
                            "septic", "floodplain", "pipeline",
                            "title search", "city of", "zone plan",
                            "edwards",
                            "platting", "ag valuation", "survey"],
    },
    "split": {
        "label": "Split into lots",
        "blurb": ("We lead with how many lots, how many fit along the "
                  "road, the district's well rules and platting."),
        "risk_order": [Q_LOTS, Q_ACCESS, Q_CITY, Q_EDWARDS, Q_WATER,
                       Q_SEPTIC, Q_LAND, Q_QUALITY, Q_LAST, Q_MINERALS,
                       Q_NATURE, Q_POWER],
        "sections": [
            ("Lots and rules", [Q_LOTS, Q_ACCESS, Q_CITY, Q_EDWARDS]),
            ("Water", [Q_WATER, Q_QUALITY, Q_LAST]),
            ("The land underneath", [Q_SEPTIC, Q_LAND, Q_MINERALS,
                                     Q_NATURE, Q_POWER]),
        ],
        "tiles": ["lots", "frontage", "district", "cost"],
        "cost_title": ("What each lot's buyer would spend to build (one "
                       "homesite)"),
        "cost_title_existing": ("What each lot's buyer would spend to "
                                "build (one homesite)"),
        "cost_not_priced": [
            "Internal roads, drainage, platting, engineering, and bringing "
            "utilities to the tract. These are the developer's costs and "
            "can outweigh the per-lot figures above."],
        "upside_from": None,
        "checklist_first": ["re-run", "legal access", "platting", "call ",
                            "title search", "pipeline", "zone plan",
                            "edwards",
                            "city of", "well driller", "water connection",
                            "septic", "floodplain", "test the water",
                            "survey", "ag valuation"],
    },
    "hold": {
        "label": "Hold or invest",
        "blurb": ("We lead with value, flood, minerals, taxes and road "
                  "access. Building costs show what a future buyer would "
                  "spend."),
        "risk_order": [Q_ACCESS, Q_LAND, Q_MINERALS, Q_CITY, Q_EDWARDS,
                       Q_NATURE, Q_WATER, Q_LOTS, Q_SEPTIC, Q_LAST,
                       Q_QUALITY, Q_POWER],
        "sections": [
            ("The land", [Q_LAND, Q_MINERALS, Q_NATURE, Q_ACCESS]),
            ("Taxes and rules", [Q_CITY, Q_EDWARDS, Q_LOTS]),
            ("Water and services", [Q_WATER, Q_QUALITY, Q_LAST, Q_SEPTIC,
                                    Q_POWER]),
        ],
        "tiles": ["value", "flood", "minerals", "access"],
        "cost_title": ("If you or a future buyer builds (one homesite)"),
        "cost_title_existing": ("If you or a future buyer builds a new "
                                "home (one homesite)"),
        "cost_not_priced": [],
        "upside_from": None,
        "checklist_first": ["re-run", "legal access", "title search", "pipeline",
                            "floodplain", "ag valuation", "city of",
                            "zone plan", "edwards", "survey", "well driller",
                            "water connection", "call ", "septic",
                            "test the water", "platting"],
    },
}


def get(plan):
    """The plan's definition; an unknown id falls back to the default."""
    return PLANS.get(plan) or PLANS[DEFAULT_PLAN]


def valid(plan):
    return plan in PLANS


def label(plan):
    return get(plan)["label"]


def risk_order(plan):
    return get(plan)["risk_order"]


def sections(plan):
    return get(plan)["sections"]


def ordered_answers(answers, plan):
    """Answer cards in the plan's section order, then any left over."""
    by_q = {a["question"]: a for a in answers}
    out = [by_q[q] for _, qs in sections(plan) for q in qs if q in by_q]
    placed = {id(a) for a in out}
    return out + [a for a in answers if id(a) not in placed]


def order_checklist(items, plan):
    """(task, why, who) items, reordered for the plan. The sort is stable,
    so items the plan doesn't name keep their order, after those it does."""
    keys = get(plan)["checklist_first"]

    def rank(item):
        task = item[0].lower()
        for i, key in enumerate(keys):
            if key in task:
                return i
        return len(keys)
    return sorted(items, key=rank)


def wanted_upside(answer, plan):
    """Whether this card's "opportunity" line belongs in the plan's Upside
    list."""
    allowed = get(plan)["upside_from"]
    return allowed is None or answer["question"] in allowed
