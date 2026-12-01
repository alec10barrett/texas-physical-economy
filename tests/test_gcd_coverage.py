"""District rules coverage and the YAML rules adder."""

import sys
from pathlib import Path

import pytest
import yaml

from gcd_coverage import coverage_rows, coverage_summary, searches_by_district

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/profiling"))
import add_gcd_rules  # noqa: E402


def test_coverage_needs_rules_and_params():
    rows = coverage_rows(["A GCD", "B GCD", "C GCD"], {"A GCD", "B GCD"},
                         {"A GCD"}, {"A GCD": 60, "B GCD": 30, "C GCD": 10},
                         {"C GCD": 5})
    by = {r["district"]: r for r in rows}
    assert by["A GCD"]["covered"] and not by["B GCD"]["covered"]
    # uncovered: most-searched first, then by wells
    assert [r["district"] for r in rows if not r["covered"]] == ["C GCD",
                                                                "B GCD"]
    assert by["C GCD"]["priority"] == 1
    s = coverage_summary(rows)
    assert s["covered"] == 1 and s["district_share"] == pytest.approx(1 / 3)
    assert s["well_share"] == pytest.approx(0.6)
    assert s["search_share"] == 0.0


def test_searches_split_by_where_county_wells_are():
    out = searches_by_district({"Burnet": 10},
                               {"Burnet": {"Central Texas GCD": 3,
                                           "Other GCD": 1}})
    assert out == {"Central Texas GCD": 7.5, "Other GCD": 2.5}


def entry(**kw):
    base = yaml.safe_load((ROOT / "config/gcd_rules_template.yaml")
                          .read_text())
    base.update(kw)
    return base


def test_template_is_rejected_until_filled_in(tmp_path):
    problems = add_gcd_rules.validate(entry(), {"Mesa UWCD"}, tmp_path)
    assert any("isn't a TWDB district name" in p for p in problems)
    assert any("no PDF" in p for p in problems)


def test_valid_entry(tmp_path):
    (tmp_path / "mesa-uwcd.pdf").write_bytes(b"%PDF")
    e = entry(district_name="Mesa UWCD", slug="mesa-uwcd")
    assert add_gcd_rules.validate(e, {"Mesa UWCD"}, tmp_path) == []


def test_feasibility_must_cite_a_quoted_field(tmp_path):
    (tmp_path / "mesa-uwcd.pdf").write_bytes(b"%PDF")
    e = entry(district_name="Mesa UWCD", slug="mesa-uwcd")
    e["feasibility"]["sources"] = {"spacing": "spacing_other_wells_ft / R1"}
    problems = add_gcd_rules.validate(e, {"Mesa UWCD"}, tmp_path)
    assert any("doesn't quote" in p for p in problems)


def test_params_refused_when_cited_quote_failed_verification():
    e = entry(district_name="Mesa UWCD", slug="mesa-uwcd")
    record, problems = add_gcd_rules.params_record(e, verified_fields=set())
    assert record is None and "wasn't found in the PDF" in problems[0]
    record, problems = add_gcd_rules.params_record(
        e, verified_fields={"tract_size_rules"})
    assert problems == [] and record["min_lot_acres"] == 2
    assert set(record) >= set(add_gcd_rules.PARAMS) | {"sources", "notes"}
