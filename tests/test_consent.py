"""Consent mechanism: verbatim storage, versioning, no personal fields, and
the gate (off by default)."""

import sqlite3
from pathlib import Path

import pytest

import consent
import usage

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "src/visualization/app.py"


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "u.sqlite"
    monkeypatch.setattr(usage, "DB_PATH", path)
    return path


def test_text_is_parsed_from_the_doc_and_has_both_parts():
    assert consent.BODY and consent.CHECKBOX
    assert consent.TEXT == consent.BODY + "\n\n" + consent.CHECKBOX
    assert "COUNSEL" not in consent.TEXT  # drafting notes never shown


def test_version_changes_with_any_wording_change():
    a = consent.version_of(consent.TEXT)
    assert a == consent.CONSENT_VERSION and len(a) == 12
    assert consent.version_of(consent.TEXT + " ") != a
    assert consent.version_of(consent.TEXT.replace("not", "NOT", 1)) != a


def test_missing_markers_mean_no_text():
    assert consent.parse("no markers here") == ("", "")


def test_record_consent_stores_text_verbatim(db):
    odd = "Line one\n\n  indented ’quoted’ § text\n"
    assert consent.record_consent(text=odd, session="abc123")
    row = sqlite3.connect(db).execute(
        "select ts, session, version, text from consents").fetchone()
    assert row[3] == odd
    assert row[1] == "abc123"
    assert row[2] == consent.version_of(odd)
    assert row[0].endswith("+00:00")


def test_table_has_no_personal_fields(db):
    consent.record_consent()
    cols = [r[1] for r in sqlite3.connect(db).execute(
        "pragma table_info(consents)")]
    assert cols == ["ts", "session", "version", "text"]


def test_table_is_created_lazily(db):
    conn = sqlite3.connect(db)
    usage.log("x")  # opens the usage db
    names = {r[0] for r in conn.execute(
        "select name from sqlite_master where type='table'")}
    assert "consents" not in names
    consent.record_consent()
    names = {r[0] for r in conn.execute(
        "select name from sqlite_master where type='table'")}
    assert "consents" in names


def test_default_flag_is_off(monkeypatch):
    import features
    monkeypatch.delenv("TPEO_REQUIRE_CONSENT", raising=False)
    assert features.DEFAULTS["REQUIRE_CONSENT"] is False


def _gate_app():
    import streamlit as st
    import consent as c
    st.session_state.setdefault("nav_page", "Land check")
    page = st.session_state["nav_page"]
    c.render_gate(page)
    st.write("TOOL SHOWN")


def _run_gate(db, page="Land check"):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_function(_gate_app, default_timeout=30)
    at.session_state["nav_page"] = page
    return at.run()


def _texts(at):
    return " ".join(m.value for m in at.markdown)


def test_gate_blocks_until_checkbox_and_continue(db):
    at = _run_gate(db)
    assert "TOOL SHOWN" not in _texts(at)
    assert at.button(key="consent_go").disabled
    at.checkbox(key="consent_box").check().run()
    assert not at.button(key="consent_go").disabled
    at.button(key="consent_go").click().run()
    assert "TOOL SHOWN" in _texts(at)
    n = sqlite3.connect(db).execute("select count(*) from consents"
                                    ).fetchone()[0]
    assert n == 1
    # remembered for the session: rerun does not ask or record again
    at.run()
    assert "TOOL SHOWN" in _texts(at)
    assert sqlite3.connect(db).execute(
        "select count(*) from consents").fetchone()[0] == 1


def test_gate_ignores_other_pages(db):
    at = _run_gate(db, page="Terms & sources")
    assert "TOOL SHOWN" in _texts(at)


def test_batch_page_is_gated(db):
    at = _run_gate(db, page="Batch & compare")
    assert "TOOL SHOWN" not in _texts(at)


def test_failed_save_does_not_let_through(db, monkeypatch):
    monkeypatch.setattr(usage, "save_consent", lambda *a, **k: False)
    at = _run_gate(db)
    at.checkbox(key="consent_box").check().run()
    at.button(key="consent_go").click().run()
    assert "TOOL SHOWN" not in _texts(at)
    assert any("couldn't save" in e.value for e in at.error)


@pytest.mark.skipif(not (ROOT / "data/processed").exists()
                    or len(list((ROOT / "data/processed").glob("*"))) < 3,
                    reason="data folders not present")
def test_full_app_flag_off_and_on(db, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("TPEO_USAGE_DB", str(db))
    monkeypatch.setenv("TPEO_USAGE_LOG", "0")
    monkeypatch.delenv("TPEO_REQUIRE_CONSENT", raising=False)
    at = AppTest.from_file(str(APP), default_timeout=120).run()
    assert not at.exception
    assert not [c for c in at.checkbox if c.key == "consent_box"]
    monkeypatch.setenv("TPEO_REQUIRE_CONSENT", "1")
    at = AppTest.from_file(str(APP), default_timeout=120).run()
    assert not at.exception
    assert [c for c in at.checkbox if c.key == "consent_box"]
    at.session_state["nav_page"] = "Terms & sources"
    at.run()
    assert not [c for c in at.checkbox if c.key == "consent_box"]
