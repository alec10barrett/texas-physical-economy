"""Water-card rules: yield vs household need, percentile wording, small
samples, water-quality wording, and which aquifer local wells tap.

Pure Python (no Streamlit). Thresholds live in config/water.yaml; method
notes in docs/METHODOLOGY_WATER.md.
"""

import math
from functools import lru_cache
from pathlib import Path

import yaml

from wording import plural

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config/water.yaml"
REQUIRED = ("kind", "source_url", "based_on")
# Aquifer labels in the GWDB that don't name a formation.
NOT_AN_AQUIFER = {"Other", "Unassigned", "", None}


class WaterConfigError(ValueError):
    pass


def validate(data):
    problems = []
    for group, entries in data.items():
        for key, entry in (entries or {}).items():
            path = f"{group}.{key}"
            for field in REQUIRED:
                if not entry.get(field):
                    problems.append(f"{path}: missing {field}")
            if "value" in entry:
                if not isinstance(entry["value"], (int, float)):
                    problems.append(f"{path}: value is not a number")
            elif not all(isinstance(entry.get(k), (int, float))
                         for k in ("low", "high")):
                problems.append(f"{path}: needs value, or low and high")
            elif entry["low"] > entry["high"]:
                problems.append(f"{path}: low > high")
    if problems:
        raise WaterConfigError("; ".join(problems))
    return data


@lru_cache(maxsize=4)
def load_config(path=CONFIG_PATH):
    return validate(yaml.safe_load(Path(path).read_text()))


def rule(path, cfg=None):
    """'quality.min_wells' -> 5; ranges come back as (low, high)."""
    cfg = cfg or load_config()
    group, key = path.split(".")
    entry = cfg[group][key]
    return entry["value"] if "value" in entry else (entry["low"],
                                                    entry["high"])


# ---------------------------------------------------------
# YIELD
# ---------------------------------------------------------

def yield_shortfall(median_gpm, cfg=None):
    """Text warning when the typical nearby yield is under household need,
    else None."""
    if median_gpm is None or (isinstance(median_gpm, float)
                              and math.isnan(median_gpm)):
        return None
    low, high = rule("yield.household_need_gpm", cfg)
    if median_gpm >= low:
        return None
    return (f"Low yield: nearby wells typically produce about "
            f"{max(median_gpm, 0):,.0f} gallons a minute, below the "
            f"{low:g}–{high:g} a home needs. Plan on a storage tank "
            "(a few hundred gallons or more) filled slowly between uses, "
            "ask a driller whether a deeper well would produce more, and "
            "get a yield test on any existing well before closing.")


# ---------------------------------------------------------
# PERCENTILES (vs Texas water-supply wells)
# ---------------------------------------------------------

PERCENTILE_WORDS = {
    # key: (label, word when high, word when low)
    "pct_depth": ("Well depth", "deeper", "shallower"),
    "pct_level": ("Depth to water", "deeper", "shallower"),
    "pct_yield": ("Yield", "higher", "lower"),
}


def percentile_sentence(key, p):
    """'Yield: lower than 97% of Texas water-supply wells', so a low
    percentile reads as low. p is the share of Texas wells at or below the
    local value."""
    if p is None:
        return None
    label, high, low = PERCENTILE_WORDS[key]
    if p >= 0.5:
        return f"{label}: {high} than {p:.0%} of Texas water-supply wells"
    return f"{label}: {low} than {1 - p:.0%} of Texas water-supply wells"


# ---------------------------------------------------------
# SMALL SAMPLES
# ---------------------------------------------------------

def is_small(n, cfg=None):
    return n is not None and n < rule("samples.min_reports", cfg)


def wilson_interval(k, n, cfg=None):
    """90% Wilson score interval for k of n (None when n is 0)."""
    if not n:
        return None
    z = rule("samples.interval_z", cfg)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def dry_hole_text(k, n, cfg=None):
    """'0 of 12 (likely 0–17%)' for the dry-hole rate with its interval."""
    if not n:
        return None
    lo, hi = wilson_interval(k, n, cfg)
    return f"{k} of {n} ({k / n:.0%}; likely {lo * 100:.0f}–{hi:.0%})"


def small_sample_note(n, cfg=None):
    if not is_small(n, cfg):
        return None
    return (f"Limited data: only {plural(n, 'driller report')} nearby, so "
            "these typical values could be off. Ask a local driller what "
            "they find here.")


# ---------------------------------------------------------
# WATER QUALITY
# ---------------------------------------------------------

def years_text(first, last):
    if first is None:
        return "dates unknown"
    return f"{first}" if first == last else f"{first}–{last}"


def quality_call(n, above, cfg=None):
    """How strongly to word a lab-sample result. Returns one of
    'limited' (too few wells to say), 'often' (plan on treatment),
    'some' (test for it), 'ok'."""
    if n < rule("quality.min_wells", cfg):
        return "limited"
    share = above / n if n else 0
    if share >= rule("quality.often_share", cfg) and \
            n >= rule("quality.often_min_wells", cfg):
        return "often"
    if share >= rule("quality.flag_share", cfg):
        return "some"
    return "ok"


def was_were(n):
    return "was" if n == 1 else "were"


def sample_phrase(row):
    """'2 of 8 sampled wells (Trinity; samples 1999–2023)'. row needs
    n, above, first_year, last_year, aquifers."""
    aquifers = ", ".join(row.get("aquifers") or []) or "aquifer unknown"
    return (f"{row['above']} of {plural(row['n'], 'sampled well')} "
            f"({aquifers}; samples "
            f"{years_text(row.get('first_year'), row.get('last_year'))})")


# ---------------------------------------------------------
# WHICH AQUIFER LOCAL WELLS TAP
# ---------------------------------------------------------

def depth_window(depths, cfg=None):
    """(low ft, high ft) around local driller-reported depths, or None with
    too few depths."""
    depths = sorted(d for d in depths if d is not None and d == d and d > 0)
    if len(depths) < rule("aquifer_match.min_driller_depths", cfg):
        return None
    lo_f, hi_f = rule("aquifer_match.depth_window", cfg)

    def q(p):
        i = (len(depths) - 1) * p
        a, b = math.floor(i), math.ceil(i)
        return depths[a] + (depths[b] - depths[a]) * (i - a)
    return q(0.25) * lo_f, q(0.75) * hi_f


def match_aquifers(depths, gwdb_wells, cfg=None):
    """Aquifers the local driller wells most likely tap.

    depths: local driller-reported well depths (ft).
    gwdb_wells: iterable of (aquifer, well_depth_ft) for GWDB wells near the
      site (the GWDB assigns each well an aquifer).
    Returns {"aquifers": [...], "window": (lo, hi) or None,
             "matched_wells": int, "counts": {aquifer: n}}. "aquifers" is
    empty when it can't be told."""
    window = depth_window(depths, cfg)
    result = {"aquifers": [], "window": window, "matched_wells": 0,
              "counts": {}}
    if not window:
        return result
    counts = {}
    for aquifer, depth in gwdb_wells:
        if depth is None or depth != depth or aquifer in NOT_AN_AQUIFER:
            continue
        if window[0] <= depth <= window[1]:
            counts[aquifer] = counts.get(aquifer, 0) + 1
    total = sum(counts.values())
    result["counts"] = counts
    result["matched_wells"] = total
    if total < rule("aquifer_match.min_wells", cfg):
        return result
    share = rule("aquifer_match.min_share", cfg)
    result["aquifers"] = sorted(
        (a for a, c in counts.items() if c / total >= share),
        key=lambda a: -counts[a])
    return result
