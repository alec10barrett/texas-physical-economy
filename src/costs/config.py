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
