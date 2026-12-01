"""Company-name normalization shared by the pipeline and the app.

No dependencies beyond the standard library so profiling scripts and the
Streamlit app use exactly the same rules.
"""

import re

_LEGAL_SUFFIX = re.compile(
    r"(\s+(inc|incorporated|llc|l l c|ltd|limited|co|company|corp|"
    r"corporation|lp|llp|pllc|pc|and|the))+$"
)
_DBA = re.compile(r"\s+(d\s*/?\s*b\s*/?\s*a|doing business as)\s+",
                  re.IGNORECASE)


def company_key(name):
    """Deterministic matching key: case, punctuation, whitespace, '&',
    parenthetical asides, and trailing legal suffixes are ignored. No fuzzy
    or typo matching."""
    if not isinstance(name, str):
        return ""
    text = re.sub(r"\([^)]*\)", " ", name.lower())
    text = text.replace("&", " and ")
    # Periods and apostrophes join ("W.E.S.T." -> "west", "Bull's" ->
    # "bulls"); other punctuation separates ("PINNERGY,LTD" -> "pinnergy ltd").
    text = re.sub(r"[.'’`\"]", "", text)
    text = re.sub(r"[^\w\s]", " ", text)
    text = " ".join(text.split())
    return _LEGAL_SUFFIX.sub("", text).strip() or text


def name_parts(name):
    """A name plus its legal and 'doing business as' parts, e.g.
    'Alamo Environmental dba Vortex Drilling' -> both halves."""
    if not isinstance(name, str):
        return []
    parts = [name]
    split = _DBA.split(name)
    if len(split) >= 3:
        parts += [split[0], split[-1]]
    return parts


_KEEP_UPPER = {"LLC", "LP", "LLP", "PLLC", "PC", "USA", "US", "TX", "II",
               "III", "IV", "DBA", "LTD."}
_SUFFIX_CASE = {"INC": "Inc", "INC.": "Inc.", "CO": "Co", "CO.": "Co.",
                "CORP": "Corp", "CORP.": "Corp.", "LTD": "Ltd",
                "LTD.": "Ltd.", "DBA": "dba", "AND": "and", "OF": "of",
                "THE": "the"}
_VOWELS = set("AEIOUY")


def _title_token(token, first):
    upper = token.upper()
    if upper in _SUFFIX_CASE and not (first and upper in {"AND", "OF",
                                                          "THE"}):
        return _SUFFIX_CASE[upper]
    if upper in _KEEP_UPPER or any(ch.isdigit() for ch in token):
        return upper
    letters = [ch for ch in upper if ch.isalpha()]
    # Short consonant-only tokens are usually initials: "BDS", "JKL".
    if letters and len(letters) <= 4 and not (set(letters) & _VOWELS):
        return upper
    titled = token.capitalize()
    titled = re.sub(r"^Mc([a-z])", lambda m: "Mc" + m.group(1).upper(),
                    titled)
    titled = re.sub(r"(['’])([a-z])", lambda m: m.group(1)
                    + m.group(2).upper(), titled)
    titled = re.sub(r"([-/])([a-z])", lambda m: m.group(1)
                    + m.group(2).upper(), titled)
    return titled


def display_case(name):
    """Readable casing for names stored in ALL CAPS ('DELTA DRILLERS' ->
    'Delta Drillers'); mixed-case names are returned unchanged."""
    if not isinstance(name, str):
        return name
    letters = [ch for ch in name if ch.isalpha()]
    if not letters or any(ch.islower() for ch in letters):
        return name
    tokens = name.split()
    return " ".join(_title_token(t, i == 0) for i, t in enumerate(tokens))


def best_display_name(totals):
    """Pick a display name from {variant: reports}: the most-reported
    variant written in mixed case, else the top variant re-cased."""
    ordered = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    for name, _ in ordered:
        letters = [ch for ch in name if ch.isalpha()]
        if any(ch.islower() for ch in letters) and any(
                ch.isupper() for ch in letters):
            return " ".join(name.split())
    return display_case(" ".join(ordered[0][0].split()))
