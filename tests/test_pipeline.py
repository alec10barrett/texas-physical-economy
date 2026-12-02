"""Data pipeline engine: due logic, staging, publishing, rollback, checks,
bulk download and housekeeping. No network except a local test server."""

import http.server
import json
import threading
import zipfile
from datetime import timedelta
from pathlib import Path

import pytest

from pipeline import core
from pipeline.checks import csv_check, file_check
from pipeline.core import Source, Step

BUILD = '''
import sys, pathlib
out = pathlib.Path("data/processed/thing"); out.mkdir(parents=True, exist_ok=True)
(out / "out.csv").write_text("a,b\\n" + "\\n".join(f"{i},{i}" for i in range(%d)) + "\\n")
'''


def make_root(tmp_path, old_rows=100):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "data/processed/thing").mkdir(parents=True)
    (root / "data/raw").mkdir(parents=True)
    (root / "data/processed/thing/out.csv").write_text(
        "a,b\n" + "\n".join(f"{i},{i}" for i in range(old_rows)) + "\n")
    return root


def source(rows, min_rows=1, **kw):
    return Source(
        id="thing", name="Thing", tier=1, max_age_days=7,
        steps=[Step(["src/build.py"], where="stage", retries=0)],
        protect=["data/processed/thing"],
        checks=[csv_check("data/processed/thing/out.csv", min_rows, ["a"])],
        **kw), BUILD % rows


def run(src, code, root, tmp_path, state=None, **kw):
    (root / "src/build.py").write_text(code)
    state = state if state is not None else {"sources": {}}
    entry = core.run_source(
        src, state, root=root, log_dir=tmp_path / "logs",
        backup_dir=tmp_path / "backup", stage_dir=tmp_path / "stage", **kw)
    return entry, state


# ---------------------------------------------------------------- due?

def test_is_due_reasons():
    s = Source("x", "X", 1, max_age_days=7)
    st = {"sources": {"x": {"last_success": core.iso(), "fingerprint": {"n": 1}}}}
    assert core.is_due(s, {}, None) == (True, "never built")
    assert core.is_due(s, st, {"n": 1}) == (False, "up to date")
    assert core.is_due(s, st, {"n": 2}) == (True, "upstream changed")
    assert core.is_due(s, st, None) == (False, "up to date")   # probe failed
    assert core.is_due(s, st, {"n": 1}, force=True) == (True, "forced")
    later = core.now() + timedelta(days=8)
    assert core.is_due(s, st, {"n": 1}, moment=later)[1].startswith("older")


def test_order_puts_inputs_first_and_rejects_cycles():
    a = Source("a", "A", 1, 1, needs=["b"])
    b = Source("b", "B", 1, 1, needs=["c"])
    c = Source("c", "C", 1, 1)
    assert [s.id for s in core.order([a, b, c])] == ["c", "b", "a"]
    assert [s.id for s in core.order([a, b, c], {"a"})] == ["a"]
    x, y = Source("x", "X", 1, 1, needs=["y"]), Source("y", "Y", 1, 1,
                                                       needs=["x"])
    with pytest.raises(core.PipelineError):
        core.order([x, y])


def test_dependent_is_due_when_an_input_was_rebuilt():
    dep = Source("dep", "Dep", 1, 14, needs=["inp"])
    state = {"sources": {"inp": {"last_success": core.iso(), "builds": 2},
                         "dep": {"last_success": core.iso(),
                                 "fingerprint": {"inp": 1}}}}
    fp = core.input_fingerprint(dep, state)
    assert core.is_due(dep, state, fp) == (True, "upstream changed")
    state["sources"]["dep"]["fingerprint"] = fp
    assert core.is_due(dep, state, fp) == (False, "up to date")


# ---------------------------------------------------------------- staging

def test_good_build_is_published_and_the_old_copy_kept(tmp_path):
    root = make_root(tmp_path, old_rows=100)
    src, code = source(rows=300)
    entry, state = run(src, code, root, tmp_path)
    assert entry["result"] == "ok"
    live = (root / "data/processed/thing/out.csv").read_text().splitlines()
    assert len(live) == 301
    assert state["sources"]["thing"]["metrics"][
        "data/processed/thing/out.csv:rows"] == 300
    # old copy kept; rollback puts it back
    assert (tmp_path / "backup/thing/data/processed/thing/out.csv").exists()
    assert core.rollback(src, root, tmp_path / "backup")
    assert len((root / "data/processed/thing/out.csv").read_text()
               .splitlines()) == 101
    assert not (tmp_path / "stage/thing").exists()      # stage cleaned up


def test_failed_check_publishes_nothing(tmp_path):
    root = make_root(tmp_path, old_rows=100)
    src, code = source(rows=3, min_rows=50)
    before = (root / "data/processed/thing/out.csv").read_text()
    entry, state = run(src, code, root, tmp_path)
    assert entry["result"] == "failed" and "3 rows" in entry["error"]
    assert (root / "data/processed/thing/out.csv").read_text() == before
    assert state["sources"]["thing"]["last_error"]
    assert not (tmp_path / "stage/thing").exists()


def test_a_collapsing_table_is_rejected(tmp_path):
    root = make_root(tmp_path)
    src, code = source(rows=300)
    _, state = run(src, code, root, tmp_path)               # 300 rows built
    small_src, small = source(rows=100)                     # then 100 rows
    entry, _ = run(small_src, small, root, tmp_path, state=state, force=True)
    assert entry["result"] == "failed" and "shrank" in entry["error"]
    assert len((root / "data/processed/thing/out.csv").read_text()
               .splitlines()) == 301


def test_crashing_script_leaves_live_data_alone(tmp_path):
    root = make_root(tmp_path)
    src, _ = source(rows=5)
    before = (root / "data/processed/thing/out.csv").read_text()
    entry, _ = run(src, "raise SystemExit(3)", root, tmp_path)
    assert entry["result"] == "failed" and "failed (3)" in entry["error"]
    assert (root / "data/processed/thing/out.csv").read_text() == before


def test_unchanged_source_is_skipped_and_dry_run_changes_nothing(tmp_path):
    root = make_root(tmp_path)
    src, code = source(rows=300)
    _, state = run(src, code, root, tmp_path, fingerprint={"v": 1})
    skipped, _ = run(src, code, root, tmp_path, state=state,
                     fingerprint={"v": 1})
    assert skipped["result"] == "skipped"
    dry, _ = run(src, code, root, tmp_path, state=state,
                 fingerprint={"v": 2}, dry_run=True)
    assert dry["result"] == "would run"


def test_run_all_rebuilds_a_dependent_after_its_input(tmp_path, monkeypatch):
    root = make_root(tmp_path)
    (root / "src/build.py").write_text(BUILD % 20)
    inp = Source("inp", "Input", 1, 7, steps=[
        Step(["src/build.py"], where="stage", retries=0)],
        protect=["data/processed/thing"],
        checks=[csv_check("data/processed/thing/out.csv", 1)])
    dep = Source("dep", "Dependent", 1, 7, needs=["inp"], steps=[
        Step(["src/build.py"], where="stage", retries=0)],
        protect=["data/processed/thing"],
        checks=[csv_check("data/processed/thing/out.csv", 1)])
    monkeypatch.setattr(core, "log_run", lambda e, *a, **k: None)
    state_file = tmp_path / "state.json"
    kw = dict(state_path=state_file, root=root, log_dir=tmp_path / "logs",
              lock_file=tmp_path / "run.lock",
              backup_dir=tmp_path / "backup", stage_dir=tmp_path / "stage")
    first = core.run_all([inp, dep], **kw)
    assert [e["result"] for e in first] == ["ok", "ok"]
    again = core.run_all([inp, dep], **kw)
    assert [e["result"] for e in again] == ["skipped", "skipped"]
    forced = core.run_all([inp, dep], ids={"inp"}, force=True, **kw)
    assert forced[0]["result"] == "ok"
    after = core.run_all([inp, dep], **kw)
    assert [e["result"] for e in after] == ["skipped", "ok"]   # dep follows inp


# ---------------------------------------------------------------- checks

def test_csv_check_catches_missing_columns_and_files(tmp_path):
    f = tmp_path / "t.csv"
    f.write_text("a,b\n1,2\n3,4\n")
    assert csv_check("t.csv", 2, ["a", "b"])(tmp_path, {})[0] == []
    assert "lacks columns" in csv_check("t.csv", 1, ["z"])(tmp_path, {})[0][0]
    assert "at least 5" in csv_check("t.csv", 5)(tmp_path, {})[0][0]
    assert "missing" in csv_check("nope.csv")(tmp_path, {})[0][0]
    errors, m = csv_check("t.csv")(tmp_path, {"t.csv:rows": 100})
    assert "shrank" in errors[0] and m == {"t.csv:rows": 2}
    assert file_check("t.csv", 1000)(tmp_path, {})[0]


# ---------------------------------------------------------------- housekeeping

def test_latest_complete_pull_ignores_sample_runs(tmp_path):
    from twdb_raw import latest_complete_wells_jsonl

    def pull(stamp, total, got):
        (tmp_path / f"twdb_well_reports_{stamp}.jsonl").write_text("{}\n")
        (tmp_path / f"twdb_well_reports_{stamp}.manifest.json").write_text(
            json.dumps({"total_source_object_ids": total,
                        "downloaded_records": got}))
    pull("20261101T000000Z", 700000, 700000)
    pull("20261129T000000Z", 715000, 5000)         # a --limit sample
    assert latest_complete_wells_jsonl(tmp_path).name.startswith(
        "twdb_well_reports_20261101")
    with pytest.raises(FileNotFoundError):
        latest_complete_wells_jsonl(tmp_path / "empty")


def test_prune_keeps_the_newest_complete_pulls(tmp_path):
    from ingestion.prune_raw_wells import prune
    for stamp, got in [("20261101T000000Z", 10), ("20261108T000000Z", 10),
                       ("20261115T000000Z", 10), ("20261120T000000Z", 3)]:
        (tmp_path / f"twdb_well_reports_{stamp}.jsonl").write_text("{}")
        (tmp_path / f"twdb_well_reports_{stamp}.manifest.json").write_text(
            json.dumps({"total_source_object_ids": 10,
                        "downloaded_records": got}))
    removed = prune(tmp_path, keep=2)
    left = sorted(p.name for p in tmp_path.glob("*.jsonl"))
    assert left == ["twdb_well_reports_20261108T000000Z.jsonl",
                    "twdb_well_reports_20261115T000000Z.jsonl"]
    assert len(removed) == 2


# ---------------------------------------------------------------- bulk download

class _Server(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture
def served(tmp_path):
    site = tmp_path / "site"
    site.mkdir()
    handler = lambda *a, **k: _Server(*a, directory=str(site), **k)  # noqa: E731
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield site, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def make_zip(path, tables):
    with zipfile.ZipFile(path, "w") as z:
        for name, size in tables.items():
            z.writestr(name, "x" * size)


def test_bulk_download_swaps_atomically_and_skips_when_unchanged(
        tmp_path, served, monkeypatch):
    from ingestion import fetch_twdb_bulk as bulk
    site, url = served
    make_zip(site / "T.zip", {"T/Main.txt": 5000, "T/Other.txt": 3000})
    cfg = {"url": f"{url}/T.zip", "manifest": tmp_path / "m/manifest.json",
           "target": tmp_path / "live/T", "required": {"T/Main.txt": 1000},
           "extras": []}
    monkeypatch.setitem(bulk.DATASETS, "t", cfg)
    (tmp_path / "live/T").mkdir(parents=True)
    (tmp_path / "live/T/old.txt").write_text("old")
    assert bulk.fetch("t") is True
    assert (tmp_path / "live/T/T/Main.txt").exists()
    assert not (tmp_path / "live/T/old.txt").exists()
    assert not (tmp_path / "live/T.old").exists()
    manifest = json.loads(cfg["manifest"].read_text())
    assert manifest["remote"]["length"] and "text files dated" in manifest[
        "zip_last_modified"]
    assert bulk.fetch("t") is False                          # unchanged
    assert bulk.fetch("t", force=True) is True


def test_truncated_bulk_download_leaves_live_data_untouched(
        tmp_path, served, monkeypatch):
    from ingestion import fetch_twdb_bulk as bulk
    site, url = served
    make_zip(site / "T.zip", {"T/Main.txt": 50})            # too small
    cfg = {"url": f"{url}/T.zip", "manifest": tmp_path / "m/manifest.json",
           "target": tmp_path / "live/T", "required": {"T/Main.txt": 1000},
           "extras": []}
    monkeypatch.setitem(bulk.DATASETS, "t", cfg)
    (tmp_path / "live/T").mkdir(parents=True)
    (tmp_path / "live/T/keep.txt").write_text("keep")
    with pytest.raises(RuntimeError, match="truncated or reshaped"):
        bulk.fetch("t")
    assert (tmp_path / "live/T/keep.txt").read_text() == "keep"
    assert not cfg["manifest"].exists()
    assert not list((tmp_path / "live").glob(".*work"))      # temp cleaned


def test_running_app_notices_new_data(tmp_path):
    import data_version

    class FakeStreamlit:
        cleared = 0

        class _C:
            def __init__(self, outer):
                self.outer = outer

            def clear(self):
                self.outer.cleared += 1
        def __init__(self):
            self.cache_data = self._C(self)
            self.cache_resource = self._C(self)

    marker, st = tmp_path / "state.json", FakeStreamlit()
    data_version._seen["version"] = None
    assert not data_version.clear_caches_if_changed(st, marker)   # baseline
    marker.write_text("{}")
    assert data_version.clear_caches_if_changed(st, marker)       # published
    assert st.cleared == 2                                        # both caches
    assert not data_version.clear_caches_if_changed(st, marker)   # once only
    data_version._seen["version"] = None


def test_freshness_table_uses_plain_words():
    from datetime import datetime, timezone
    import methodology_page as mp
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    state = {"sources": {
        "a": {"name": "Water quality", "tier": 1, "max_age_days": 14,
              "last_success": "2026-12-08T00:00:00Z"},
        "b": {"name": "Boundaries", "tier": 1, "max_age_days": 7,
              "last_success": "2026-11-20T00:00:00Z"},
        "c": {"name": "Wells", "tier": 1, "max_age_days": 14,
              "last_success": "2026-12-01T00:00:00Z",
              "last_attempt": "2026-12-09T00:00:00Z", "last_error": "boom"},
        "d": {"name": "Never built", "tier": 1}}}
    rows = {r["Data set"]: r["Status"] for r in mp.freshness_rows(state, now)}
    assert rows == {"Water quality": "Current",
                    "Boundaries": "Overdue for refresh",
                    "Wells": "Last refresh failed; showing the previous data"}
    assert mp.freshness_rows({}) == []
