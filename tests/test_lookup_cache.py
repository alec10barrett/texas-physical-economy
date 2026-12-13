"""Saved last-good answers for live lookups, and failed checks listed apart
from real flags."""

from datetime import date, timedelta

import buyer_checks
import land_check as lc
import lookup_cache
import verdict as vd


def test_save_and_load_round_trip(tmp_path):
    key = (30.76, -98.27, None)
    assert lookup_cache.save("wildfire", key, {"class": 2}, tmp_path)
    result, saved_on = lookup_cache.load("wildfire", key, 30, tmp_path)
    assert result == {"class": 2} and saved_on == date.today().isoformat()


def test_old_or_missing_answers_are_not_used(tmp_path):
    key = (1, 2, None)
    assert lookup_cache.load("road", key, 30, tmp_path) is None
    lookup_cache.save("road", key, ["x"], tmp_path)
    later = date.today() + timedelta(days=31)
    assert lookup_cache.load("road", key, 30, tmp_path, today=later) is None
    assert lookup_cache.load("road", key, 45, tmp_path, today=later)


def test_unserializable_result_is_not_saved(tmp_path):
    assert lookup_cache.save("x", (1,), {"s": {1, 2}}, tmp_path) is False


def _run(monkeypatch, tmp_path, fn):
    monkeypatch.setattr(lookup_cache, "CACHE_DIR", tmp_path)
    monkeypatch.setitem(buyer_checks.LOOKUPS, "wildfire",
                        ("wildfire map", fn, True))
    monkeypatch.setattr(buyer_checks, "broadband_tables", lambda: None)
    for name in list(buyer_checks.LOOKUPS):
        if name != "wildfire":
            monkeypatch.setitem(buyer_checks.LOOKUPS, name,
                                (name, lambda *a: {"ok": 1}, False))
    return buyer_checks.run_all(30.76, -98.27, None)


def test_a_failed_lookup_falls_back_to_its_saved_answer(monkeypatch,
                                                        tmp_path):
    state = {"down": False}

    def wildfire(lat, lon, rings):
        if state["down"]:
            raise TimeoutError("timed out")
        return {"class": 2, "label": "low"}
    first = _run(monkeypatch, tmp_path, wildfire)
    assert first["wildfire"]["class"] == 2 and "_saved" not in first
    state["down"] = True
    second = buyer_checks.run_all(30.76, -98.27, None)
    assert second["wildfire"] == {"class": 2, "label": "low"}
    assert second["_saved"] == {"wildfire": date.today().isoformat()}


def test_a_failed_lookup_with_nothing_saved_still_fails(monkeypatch,
                                                        tmp_path):
    def down(lat, lon, rings):
        raise TimeoutError("timed out")
    out = _run(monkeypatch, tmp_path, down)
    assert out["wildfire"]["failed"] and "_saved" not in out


def test_cards_say_when_they_rest_on_a_saved_answer():
    answers = [{"question": "Wildfire and protected species?",
                "status": "good", "headline": "h", "details": []},
               {"question": "Oil, gas and mineral rights?",
                "status": "good", "headline": "h", "details": []}]
    lc.add_saved_notes(answers, {"wildfire": "2026-12-01"})
    assert "saved result from 2026-12-01" in answers[0]["details"][0]
    assert answers[1]["details"] == []


def card(status, failed=False, q="Flood, slopes, pipelines?"):
    return {"question": q, "status": status, "headline": "h",
            "failed": failed}


def test_failed_checks_can_be_kept_out_of_the_flag_list():
    answers = [card("check", q="Will it take a septic system?"),
               card("unknown", True, q="Wildfire and protected species?"),
               card("check", q="Will the water last?")]
    with_failed = vd.top_risks(answers)
    without = vd.top_risks(answers, include_failed=False)
    assert len(with_failed) == 3 and len(without) == 2
    assert all(not a.get("failed") for a in without)
