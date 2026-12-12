"""Build checks: a build that produces an empty, truncated or reshaped file
must be rolled back, not published.

Each factory returns check(root, prev_metrics) -> (errors, metrics).
"""

import csv
import gzip
import json
from pathlib import Path

DEFAULT_MAX_DROP = 0.20      # a table may not shrink by more than this
csv.field_size_limit(10**7)


def _open_text(path):
    path = Path(path)
    if path.suffix == ".gz":
        return gzip.open(path, "rt", newline="", encoding="utf-8",
                         errors="replace")
    return open(path, newline="", encoding="utf-8", errors="replace")


def count_rows(path):
    with _open_text(path) as handle:
        return max(sum(1 for _ in handle) - 1, 0)


def header(path):
    with _open_text(path) as handle:
        return next(csv.reader(handle), [])


def csv_check(rel, min_rows=1, columns=(), max_drop=DEFAULT_MAX_DROP):
    """The CSV exists, has the columns, at least min_rows rows, and hasn't
    shrunk by more than max_drop since the last good build."""
    key = f"{rel}:rows"

    def check(root, prev):
        path = Path(root) / rel
        if not path.exists():
            return [f"{rel} is missing"], {}
        errors = []
        have = set(header(path))
        missing = [c for c in columns if c not in have]
        if missing:
            errors.append(f"{rel} lacks columns {missing}")
        rows = count_rows(path)
        if rows < min_rows:
            errors.append(f"{rel} has {rows:,} rows (expected at least "
                          f"{min_rows:,})")
        before = prev.get(key)
        if before and rows < before * (1 - max_drop):
            errors.append(f"{rel} shrank from {before:,} to {rows:,} rows "
                          f"(more than {max_drop:.0%})")
        return errors, {key: rows}
    return check


def json_check(rel, keys=()):
    """The JSON file parses and has the top-level keys."""
    def check(root, prev):
        path = Path(root) / rel
        if not path.exists():
            return [f"{rel} is missing"], {}
        try:
            data = json.loads(path.read_text())
        except ValueError:
            return [f"{rel} isn't valid JSON"], {}
        missing = [k for k in keys if k not in data]
        return ([f"{rel} lacks keys {missing}"] if missing else []), {}
    return check


def file_check(rel, min_bytes=1):
    key = f"{rel}:bytes"

    def check(root, prev):
        path = Path(root) / rel
        if not path.exists():
            return [f"{rel} is missing"], {}
        size = path.stat().st_size
        errors = [] if size >= min_bytes else [
            f"{rel} is only {size:,} bytes"]
        return errors, {key: size}
    return check


def county_site_check(rel="data/processed/site"):
    """Facts for all 254 counties, a rendered page for each, and the count
    of indexable pages hasn't fallen by more than 20% (a lost rules file
    would otherwise quietly deindex the site)."""
    key = f"{rel}:indexable"

    def check(root, prev):
        base = Path(root) / rel
        try:
            counties = json.loads(
                (base / "county_facts/index.json").read_text())["counties"]
        except (OSError, ValueError, KeyError):
            return [f"{rel}/county_facts/index.json is missing"], {}
        errors = []
        if len(counties) != 254:
            errors.append(f"{len(counties)} counties (expected 254)")
        pages = [c for c in counties
                 if not (base / "public/texas" / c["slug"] / "index.html"
                         ).exists()]
        if pages:
            errors.append(f"{len(pages)} county pages weren't rendered")
        n = sum(1 for c in counties if c["indexable"])
        before = prev.get(key)
        if before and n < before * (1 - DEFAULT_MAX_DROP):
            errors.append(f"indexable pages fell from {before} to {n}")
        return errors, {key: n}
    return check
