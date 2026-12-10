"""The public accuracy page: renders from docs/accuracy/backtest_results.json,
gates its claims on the numbers, shows counts only for the audit."""

import copy
import json
import os
import sys
from pathlib import Path

from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("AP_TEST_ROOT", str(ROOT))
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "src/visualization")]


def _script():
    import os
    import sys
    sys.path[:0] = [os.environ["AP_TEST_ROOT"] + "/src/visualization",
                    os.environ["AP_TEST_ROOT"] + "/src"]
    from accuracy_page import render_accuracy_page
    render_accuracy_page(os.environ.get("AP_RESULTS") or None,
                         os.environ.get("AP_AUDIT") or None)


def _run(results, audit, monkeypatch):
    monkeypatch.setenv("AP_RESULTS", str(results or ""))
    monkeypatch.setenv("AP_AUDIT", str(audit or ""))
    at = AppTest.from_function(_script, default_timeout=60)
    at.run()
    return at


def _text(at):
    parts = [e.value for e in at.markdown] + [e.value for e in at.caption]
    parts += [e.value for e in at.info] + [e.value for e in at.header]
    parts += [e.value for e in at.subheader]
    return "\n".join(parts)


def ci(v, lo, hi):
    return {"value": v, "lo": lo, "hi": hi}


def fake_results(n=1000):
    shown = {
        "n": n, "cal_n": n, "x80": ci(110, 100, 120), "mae": ci(40, 35, 45),
        "within50ft": ci(.58, .53, .62),
        "within25ft": ci(.38, .35, .42), "within25ft_county": .27,
        "within25ft_state": .13, "within50ft_county": .47,
        "within50ft_state": .27, "within100ft": ci(.79, .75, .82),
        "within100ft_county": .69, "within100ft_state": .51,
        "skill_county": ci(.30, .23, .36),
        "cover50": ci(.56, .54, .59), "cover80": ci(.83, .81, .84)}
    return {
        "meta": {"cutoff": "2025-06-30", "sample_size": n,
                 "test_pool_wells": 22000, "training_wells": 400000,
                 "run_date": "2026-12-10",
                 "test_wells_by_region": {"A": 1, "B": 1}},
        "depth": {"estimate_shown": shown,
                  "by_region": {"Hill Country": {**shown, "n": 500}},
                  "by_neighbor_count": {},
                  "coverage_of_test_wells": {
                      "share_with_50_or_more_reports": .93,
                      "share_with_20_or_more_reports": .98}},
        "level": {"estimate_shown": {**shown, "x80": ci(63, 56, 77)}},
        "yield": {"estimate_shown": {
            "n": n, "cal_n": n, "within_factor2": ci(.73, .71, .76),
            "skill_county": ci(0.0, -0.1, 0.16),
            "skill_factor_county": ci(0.0, 0.0, 0.16),
            "cover50": ci(.55, .5, .6), "cover80": ci(.8, .77, .83)}},
        "aquifer": {"top_ranked_correct_share": .893,
                    "top_ranked_correct_ci": [.88, .90],
                    "naive_most_common_aquifer_share": .898}}


def write(tmp_path, res):
    p = tmp_path / "backtest_results.json"
    p.write_text(json.dumps(res))
    return p


def test_missing_file_shows_neutral_message(tmp_path, monkeypatch):
    at = _run(tmp_path / "nope.json", tmp_path, monkeypatch)
    assert not at.exception
    text = _text(at)
    assert "not published yet" in text
    assert "80% of wells" not in text
    assert not at.dataframe


def test_page_renders_headlines_from_the_json(tmp_path, monkeypatch):
    at = _run(write(tmp_path, fake_results()), tmp_path, monkeypatch)
    assert not at.exception
    text = _text(at)
    assert "within 110 ft" in text and "100 ft to 120 ft" in text
    assert "1,000 wells" in text
    assert "within 63 ft" in text                      # depth to water
    assert "factor of two" in text and "73%" in text
    assert "2025-06-30" in text
    assert "30% smaller" in text                       # skill vs county, CI > 0
    assert at.dataframe                                # region table


def test_numbers_change_with_the_json(tmp_path, monkeypatch):
    res = fake_results()
    res["depth"]["estimate_shown"]["x80"] = ci(222, 200, 250)
    text = _text(_run(write(tmp_path, res), tmp_path, monkeypatch))
    assert "within 222 ft" in text and "within 110 ft" not in text


def test_claims_are_gated_on_the_numbers(tmp_path, monkeypatch):
    # interval spans zero -> no "smaller than" claim for yield; says so
    text = _text(_run(write(tmp_path, fake_results()), tmp_path, monkeypatch))
    assert "Yield: the app was no better than simply using the median" in text
    assert "was not measurably better than the county median" in text
    # aquifer no better than naive is stated
    assert "no better than guessing the most common aquifer" in text
    # tiny sample -> no headline numbers at all
    text = _text(_run(write(tmp_path, fake_results(n=50)), tmp_path, monkeypatch))
    assert "within 110 ft" not in text
    assert "too small to publish" in text
    # a worse-than-baseline interval is called worse, never "smaller"
    bad = fake_results()
    bad["depth"]["estimate_shown"]["skill_county"] = ci(-.2, -.3, -.1)
    text = _text(_run(write(tmp_path, bad), tmp_path, monkeypatch))
    assert "WORSE" in text and "Well depth: the median error" not in text


def test_calibration_wording_follows_the_numbers():
    import accuracy_page as ap
    rows = ap.calibration_rows(fake_results())
    assert "slightly wide" in ap.calibration_sentence(rows).split("depth ")[1]
    narrow = copy.deepcopy(fake_results())
    narrow["depth"]["estimate_shown"]["cover50"] = ci(.40, .36, .44)
    narrow["depth"]["estimate_shown"]["cover80"] = ci(.70, .66, .74)
    s = ap.calibration_sentence(ap.calibration_rows(narrow))
    assert "slightly narrow" in s.split("depth ")[1].split(";")[0]


def test_audit_shows_counts_only(tmp_path, monkeypatch):
    audit = tmp_path / "audit"
    audit.mkdir()
    tracts = [{"id": "secret_tract_1", "lat": 30.123456, "lon": -98.654321,
               "region": "Hill Country", "verdict": {"rating": ["problem", "x"]},
               "parcel": {"owner": "JANE Q OWNER"}},
              {"id": "secret_tract_2", "lat": 31.0, "lon": -99.0,
               "region": "Gulf Coast", "verdict": {"rating": ["check", "y"]}}]
    (audit / "results.json").write_text(json.dumps(tracts))
    (audit / "results.csv").write_text(
        "tract_id,grade\nsecret_tract_1,correct\nsecret_tract_1,wrong\n"
        "secret_tract_2,plausible-unverified\n")
    (audit / "SUMMARY.md").write_text(
        "# x\n\n## Systematic problems, ranked\n\n"
        "1. **A road missing from the map becomes a red problem** (12 of 50).\n"
        "   detail line with `secret_tract_1`\n\n"
        "## The five worst individual findings\n\n"
        "1. **A point in a lake** (`secret_tract_1`).\n")
    at = _run(write(tmp_path, fake_results()), audit, monkeypatch)
    assert not at.exception
    text = _text(at)
    assert "2 tracts" in text and "1 \"possible deal-killer\"" in text
    assert "1 checked and correct" in text
    assert "A road missing from the map becomes a red problem" in text
    for leak in ("secret_tract", "30.1234", "-98.654", "JANE", "OWNER",
                 "A point in a lake"):
        assert leak not in text
    assert "before the fixes" in text
    # the after-fixes file takes over when present
    (audit / "results_after_fixes.json").write_text(json.dumps(tracts[:1]))
    text = _text(_run(write(tmp_path, fake_results()), audit, monkeypatch))
    assert "re-run after the fixes" in text


def test_real_files_render_without_error(monkeypatch):
    at = _run(None, None, monkeypatch)
    assert not at.exception
    text = _text(at)
    assert "How accurate is this?" in text
    if (ROOT / "docs/accuracy/backtest_results.json").exists():
        assert "80% of wells" in text
