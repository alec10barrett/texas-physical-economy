"""What an asking price really buys: price per acre, price per buildable
acre, and the effective cost per buildable homesite.

    effective cost per homesite = (asking price + cost to make buildable
                                   x homesites) / homesites
                                = asking price / homesites + cost per homesite

Price per acre hides slope, floodplain, septic and well rules; this number
accounts for them. Pure Python (no Streamlit).

Inputs come from the Land check results: acres, buildable acres (after
flood, steep slopes and pipeline easements), the homesite range on wells
and septic, and the cost estimate (src/costs).
"""


def parse_price(value):
    """'$1,250,000', '1.25M', '450k' or a number -> dollars, or None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    text = str(value).strip().lower().replace("$", "").replace(",", "")
    if not text:
        return None
    scale = 1.0
    if text.endswith("m"):
        scale, text = 1_000_000.0, text[:-1]
    elif text.endswith("k"):
        scale, text = 1_000.0, text[:-1]
    try:
        number = float(text) * scale
    except ValueError:
        return None
    return number if number > 0 else None


def compute(price, acres, buildable_acres, lots_low, lots_high,
            cost_typical, buildings_on_record=False):
    """Price figures for one tract. Returns a dict, or None without a
    price.

    price_per_acre / price_per_buildable_acre: None when the acreage is
    unknown. per_homesite: (low, high) effective cost per homesite across
    the homesite range at the typical build cost; None when no homesite fits
    or when buildings are already on the tract (then 'cost to make
    buildable' doesn't apply). one_home: asking price plus the cost to make
    one homesite buildable, for a buyer who wants a single home."""
    price = parse_price(price)
    if price is None:
        return None
    per_acre = price / acres if acres else None
    per_buildable = (price / buildable_acres
                     if buildable_acres and buildable_acres > 0 else None)
    per_homesite, one_home = None, None
    if not buildings_on_record and lots_high and lots_high > 0:
        low = max(1, lots_low or lots_high)
        per_homesite = (price / lots_high + cost_typical,
                        price / low + cost_typical)
        one_home = price + cost_typical
    return {"price": price, "price_per_acre": per_acre,
            "price_per_buildable_acre": per_buildable,
            "per_homesite": per_homesite, "one_home": one_home,
            "cost_typical": cost_typical,
            "buildings_on_record": buildings_on_record,
            "buildable_share": (buildable_acres / acres
                                if acres and buildable_acres is not None
                                else None)}
