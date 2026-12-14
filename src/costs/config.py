"""Load and validate config/costs.yaml. Every entry must carry a source URL
and a "based on" note; a range must have low <= high. Nothing here has a
default value: a missing field is an error, not a silent number."""

from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config/costs.yaml"
REQUIRED = ("unit", "kind", "source_url", "based_on")


class CostConfigError(ValueError):
    pass


def _entries(data, prefix=""):
    for key, value in data.items():
        if not isinstance(value, dict):
            continue
        path = f"{prefix}{key}"
        if "unit" in value or "low" in value or "value" in value:
            yield path, value
        else:
            yield from _entries(value, prefix=path + ".")


def validate(data):
    problems = []
    for path, entry in _entries({k: v for k, v in data.items()
                                 if isinstance(v, dict)}):
        for field in REQUIRED:
            if not entry.get(field):
                problems.append(f"{path}: missing {field}")
        if "value" in entry:
            if not isinstance(entry["value"], (int, float)):
                problems.append(f"{path}: value is not a number")
        elif not all(isinstance(entry.get(k), (int, float))
                     for k in ("low", "high")):
            problems.append(f"{path}: needs numeric low and high")
        elif entry["low"] > entry["high"]:
            problems.append(f"{path}: low > high")
        if entry.get("kind") not in ("price", "method"):
            problems.append(f"{path}: kind must be price or method")
    if problems:
        raise CostConfigError("; ".join(problems))
    return data


@lru_cache(maxsize=4)
def load_config(path=CONFIG_PATH):
    data = yaml.safe_load(Path(path).read_text())
    return validate(data)


GROUP_LABELS = {"homesite": "Building spot", "water": "Water",
                "septic": "Septic", "electric": "Electric",
                "driveway": "Driveway", "flood": "Flood", "slopes": "Slopes",
                "survey": "Survey", "existing_buildings": "Existing buildings",
                "contingency": "Contingency",
                "annual": "Every year", "distribution": "Headline estimate"}
UNIT_FORMATS = {"usd": "${:,.0f}", "usd_per_ft": "${:,.0f}/ft",
                "usd_per_year": "${:,.0f}/yr",
                "usd_per_pumping": "${:,.0f} per pumping",
                "share_of_subtotal": "{:.0%}", "share_of_tract": "{:.0%}",
                "share_of_steep_ground": "{:.0%} of the steep ground",
                "years": "{:g} years", "ft": "{:,.0f} ft",
                "acres": "{:g} acres", "reports": "{:,.0f} reports",
                "percent_slope": "{:g}% slope", "multiplier": "×{:g}",
                "percentile": "P{:g}", "draws": "{:,.0f}",
                "ratio": "{:g}×", "share of tract": "{:.0%}",
                "meters": "{:,.0f} m", "share of wells": "{:.0%}"}

CHECKS_PATH = ROOT / "config/checks.yaml"
CHECKS_LABELS = {"parcel": "Parcel record", "flood": "Flood and building site",
                 "septic": "Septic soils", "county": "County line",
                 "wells": "Dry holes"}


def checks_table():
    """The Land check's wording and verdict thresholds (config/checks.yaml)
    for the public Methodology page."""
    rows = assumptions_table(load_config(CHECKS_PATH), CHECKS_LABELS)
    for row in rows:
        row["Source"] = "Explained in the flag rules below"
    return rows


def assumptions_table(cfg=None, labels=None):
    """Rows for the public Methodology page: what each cost assumption is,
    its value or range, whether it's a published price or our method
    choice, and its source. No file paths."""
    cfg = cfg or load_config()
    rows = []
    for group, label in (labels or GROUP_LABELS).items():
        for _, entry in (cfg.get(group) or {}).items():
            fmt = UNIT_FORMATS.get(entry["unit"], "{:,}")
            value = (fmt.format(entry["value"]) if "value" in entry else
                     f"{fmt.format(entry['low'])}–{fmt.format(entry['high'])}"
                     if entry["low"] != entry["high"] else
                     fmt.format(entry["low"]))
            source = entry["source_url"]
            rows.append({
                "Area": label, "Assumption": entry["based_on"],
                "Value": value,
                "Type": ("Published price" if entry["kind"] == "price"
                         else "Our method"),
                "Source": (source if source.startswith("http")
                           else "Explained in the cost method below"),
            })
    return rows


def public_method_text(text):
    """The cost method doc for the public page: no title, and config key
    names shown as plain words ("`steep_share`" -> "steep share")."""
    import re
    text = re.sub(r"^# .*\n", "", text)
    text = re.sub(r"\s*\{#[a-z-]+\}", "", text)  # section anchors
    return re.sub(r"`([a-z_]+)`", lambda m: m.group(1).replace("_", " "),
                  text)


def public_sources_text(text):
    """The data-sources doc for the public page: repo paths, build-script
    names and internal-review notes are dropped, keeping what each dataset
    is, where it comes from and its limits."""
    import re
    lines = [ln for ln in text.splitlines()
             if "before redistribution or commercial use" not in ln]
    text = "\n".join(lines)
    text = re.sub(r"built by `[^`\n]*` into `[^`\n]*`", "processed by us", text)
    path = r"`[^`\n]*(?:/|\.py\b|\.csv\b|\.json\b)[^`\n]*`"
    # a parenthetical that only points at a file or script: drop it
    text = re.sub(r"\s*\(" + path + r"[^)\n]*\)", "", text)
    text = re.sub(path, "our data files", text)
    return text
