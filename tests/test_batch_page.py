"""Batch & compare page, driven end to end with Streamlit's AppTest.

The slow parts (well data, the site evaluation, PDF building, geocoding)
are replaced with stubs so these run offline in a second or two.
"""

import os

from streamlit.testing.v1 import AppTest


def _batch_script():
    """Runs inside AppTest. Stubs the heavy calls, then renders the page."""
    import os
    import sys
    from unittest import mock

    sys.path[:0] = [os.environ["BC_TEST_SRC"] + "/src/visualization",
                    os.environ["BC_TEST_SRC"] + "/src"]
    import batch_page
    import land_check

    KEY_FIELDS = {k: None for k in (
        "overall county acres water_source depth_to_water_ft well_cost_low "
        "well_cost_high floodplain_share road_access homesites_wells_low "
        "homesites_wells homesites_public_water edwards_zone "
        "buildable_cost_typical buildable_cost_p10 buildable_cost_p90 "
        "buildable_cost_confidence annual_cost_low annual_cost_high "
        "top_risks").split()}
    KEY_FIELDS["overall"] = "Looks workable"

    calls = __import__("builtins").__dict__.setdefault("_bc_calls", [])

    radii = __import__("builtins").__dict__.setdefault("_bc_radii", [])

    def fake_evaluate(wells, lat, lon, radius=5, plan="build"):
        calls.append((lat, lon))
        radii.append(radius)
        if os.environ.get("BC_TEST_STOP_AT") == f"{lat:.4f}":
            # What Streamlit raises inside a run when the visitor clicks
            # something else (a rerun) or the session stops.
            import streamlit as st
            st.stop()
        return {}, {}, None, {}, []

    def fake_geocode(query):
        if "tulsa" in query.lower():
            return (36.154, -95.993, "100 MAIN ST, TULSA, OK, 74103")
        return (30.75, -98.23, "1200 COUNTY ROAD 140, BURNET, TX, 78611")

    with mock.patch.object(batch_page.gw, "load_wells", lambda: None), \
            mock.patch.object(batch_page.gw, "geocode_address", fake_geocode), \
            mock.patch.object(batch_page.gw, "parcel_for_address",
                              lambda *a, **k: None), \
            mock.patch.object(land_check, "evaluate_site", fake_evaluate), \
            mock.patch.object(land_check, "key_fields",
                              lambda facts, R, answers, plan="build", price=None: dict(KEY_FIELDS)), \
            mock.patch.object(land_check, "report_payload",
                              lambda *a, **k: {}), \
            mock.patch.object(batch_page.pdf_report, "build_pdf",
                              lambda payload: b"%PDF-stub"):
        batch_page.render()


CSV = (b"label,address,lat,lon\n"
       b"Tract A,,30.6624,-97.7604\n"
       b"Tract B,,31.1000,-99.3000\n")


def _app(monkeypatch):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    monkeypatch.setenv("BC_TEST_SRC", root)
    monkeypatch.setenv("TPEO_USAGE_LOG", "0")
    monkeypatch.setenv("TPEO_PAYWALL", "0")
    return AppTest.from_function(_batch_script, default_timeout=60)


def _check_button(at):
    return next(b for b in at.button if b.label.startswith("Check "))


def _results(at):
    """Saved results in file order, as the page shows them."""
    import pandas as pd
    saved = at.session_state["bc_rows"]
    return pd.DataFrame([saved[n] for n in sorted(saved)])


def test_batch_run_with_pdfs_finishes_without_error(monkeypatch):
    # Regression: the run stored its PDFs under the checkbox's widget key
    # ("bc_pdfs"), which raised StreamlitWidgetAlreadyInstantiatedError at
    # the end of every run.
    at = _app(monkeypatch).run()
    at.file_uploader(key="bc_file").upload("tracts.csv", CSV, "text/csv")
    at.run()
    at.checkbox(key="bc_pdfs").check()
    at.run()
    _check_button(at).click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("Checked 2 of 2" in s.value for s in at.success)
    assert at.session_state["bc_pdf_files"]
    labels = [b.label for b in at.get("download_button")]
    assert "Download PDF reports (ZIP)" in labels


# ---------------------------------------------------------
# Row checks before a run
# ---------------------------------------------------------

def _checks(csv_text):
    import io

    import pandas as pd

    import batch_page
    df = pd.read_csv(io.StringIO(csv_text), dtype=str)
    return batch_page.preview(df)


def test_preview_marks_each_row():
    checks = _checks(
        "label,address,lat,lon\n"
        "Good coords,,30.6624,-97.7604\n"
        "Good address,\"1200 County Road 140, Burnet, TX\",,\n"
        "Oklahoma,\"100 Main St, Tulsa, OK 74103\",,\n"
        "Oklahoma by name,\"100 Main St, Tulsa, Oklahoma\",,\n"
        "Out-of-state ZIP,\"100 Main St, Springfield 62701\",,\n"
        "Words,,thirty,-97.7\n"
        "Swapped,,-97.7604,30.6624\n"
        "No minus,,30.6624,97.7604\n"
        "Half,,30.66,\n"
        "Empty,,,\n"
        "Tulsa coords,,36.154,-95.993\n")
    status = dict(zip(checks["label"], checks["status"]))
    assert status == {
        "Good coords": "Ready", "Good address": "Ready",
        "Oklahoma": "Outside Texas", "Oklahoma by name": "Outside Texas",
        "Out-of-state ZIP": "Outside Texas",
        "Words": "Can't read", "Swapped": "Can't read",
        "No minus": "Can't read", "Half": "Can't read",
        "Empty": "Can't read", "Tulsa coords": "Outside Texas"}
    note = dict(zip(checks["label"], checks["note"]))
    assert "Oklahoma" in note["Oklahoma"]
    assert "isn't a number" in note["Words"]
    assert "swapped" in note["Swapped"]
    assert "minus" in note["No minus"]


def test_texas_addresses_with_state_words_are_not_flagged():
    import batch_page
    for address in ("12 Oklahoma Ave, Wichita Falls, TX 76301",
                    "500 Louisiana St, Houston, Texas",
                    "1 Main St, El Paso, TX 88510",
                    "County Road 140, Burnet"):
        assert batch_page.address_problem(address) is None, address


def test_outline_contains_texas_and_not_neighbors():
    import batch_page
    inside = {"Texarkana TX": (33.43, -94.05), "El Paso": (31.76, -106.49),
              "Brownsville": (25.90, -97.50), "Laredo": (27.51, -99.50),
              "Amarillo": (35.22, -101.83), "Presidio": (29.56, -104.37),
              "Dalhart": (36.06, -102.52), "Denison": (33.75, -96.54),
              "Orange": (30.09, -93.74), "Galveston": (29.30, -94.80)}
    outside = {"Tulsa": (36.154, -95.993), "Ardmore OK": (34.17, -97.13),
               "Durant OK": (33.99, -96.39), "Altus OK": (34.64, -99.33),
               "Guymon OK": (36.68, -101.48),
               "Shreveport LA": (32.5, -93.75),
               "Lake Charles LA": (30.23, -93.22),
               "Hobbs NM": (32.70, -103.14), "Clovis NM": (34.40, -103.2),
               "Las Cruces NM": (32.31, -106.78),
               "Monterrey MX": (25.67, -100.31)}
    for name, (lat, lon) in inside.items():
        assert batch_page.in_texas(lat, lon), name
    for name, (lat, lon) in outside.items():
        assert not batch_page.in_texas(lat, lon), name


def test_every_texas_well_record_is_inside_the_outline():
    from pathlib import Path

    import pandas as pd
    import pytest

    import batch_page
    path = (Path(__file__).resolve().parents[1]
            / "data/processed/water_context/gwdb_wells.csv")
    if not path.exists():
        pytest.skip("well records not available")
    wells = pd.read_csv(path, usecols=["latitude", "longitude"]).dropna()
    missed = [(lat, lon) for lat, lon in wells.itertuples(index=False)
              if not batch_page.in_texas(lat, lon)]
    assert not missed, missed[:10]


def test_only_ready_rows_are_run(monkeypatch):
    import builtins
    builtins._bc_calls = []
    at = _app(monkeypatch).run()
    csv = (b"label,address,lat,lon\n"
           b"Good,,30.6624,-97.7604\n"
           b"Oklahoma,\"100 Main St, Tulsa, OK 74103\",,\n"
           b"Words,,thirty,-97.7\n"
           b"Address,\"1200 County Road 140, Burnet, TX\",,\n")
    at.file_uploader(key="bc_file").upload("tracts.csv", csv, "text/csv")
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    preview = at.dataframe[0].value
    assert list(preview["Status"]) == ["✅ Ready", "⛔ Outside Texas",
                                       "⚠️ Can't read", "✅ Ready"]
    button = _check_button(at)
    assert button.label == "Check 2 tracts"
    button.click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert builtins._bc_calls == [(30.6624, -97.7604), (30.75, -98.23)]
    assert [s.value for s in at.success] == [
        "Checked 2 of 2 tracts. 2 rows were skipped before the run "
        "(outside Texas or unreadable)."]
    results = _results(at)
    assert results["error"].isna().sum() == 2
    assert results["error"].str.startswith("Skipped").sum() == 2


def test_address_that_geocodes_outside_texas_is_not_run(monkeypatch):
    import builtins
    builtins._bc_calls = []
    at = _app(monkeypatch).run()
    # No state in the text, so it passes the preview, but the geocoder
    # matches Tulsa: the run must refuse it.
    csv = b"label,address\nSneaky,\"100 Main St, Tulsa\"\n"
    at.file_uploader(key="bc_file").upload("tracts.csv", csv, "text/csv")
    at.run()
    _check_button(at).click()
    at.run()
    assert not at.exception
    assert builtins._bc_calls == []
    results = _results(at)
    assert "outside Texas" in results["error"].iloc[0]


# ---------------------------------------------------------
# Partial results
# ---------------------------------------------------------

FOUR = (b"label,lat,lon\n"
        b"T1,30.10,-97.70\n"
        b"T2,30.20,-97.70\n"
        b"T3,30.30,-97.70\n"
        b"T4,30.40,-97.70\n")


def test_stopped_run_keeps_finished_rows_and_can_resume(monkeypatch):
    import builtins
    builtins._bc_calls = []
    monkeypatch.setenv("BC_TEST_STOP_AT", "30.3000")
    at = _app(monkeypatch).run()
    at.file_uploader(key="bc_file").upload("tracts.csv", FOUR, "text/csv")
    at.run()
    _check_button(at).click()
    at.run()
    # The run stopped on T3; T1 and T2 are saved.
    assert list(_results(at)["label"]) == ["T1", "T2"]

    # Next rerun (e.g. after the visitor clicked something): the finished
    # rows are shown, with a note and a button to finish the rest.
    monkeypatch.delenv("BC_TEST_STOP_AT")
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert any("stopped after 2 of 4" in w.value for w in at.warning)
    assert not at.success
    resume = next(b for b in at.button if b.label.startswith("Finish"))
    assert resume.label == "Finish the remaining 2 tracts"
    builtins._bc_calls = []
    resume.click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    # Only the unfinished rows ran again.
    assert builtins._bc_calls == [(30.3, -97.7), (30.4, -97.7)]
    assert list(_results(at)["label"]) == ["T1", "T2", "T3", "T4"]
    assert not at.warning
    assert any("Checked 4 of 4" in s.value for s in at.success)


def test_new_file_clears_old_results(monkeypatch):
    at = _app(monkeypatch).run()
    at.file_uploader(key="bc_file").upload("tracts.csv", FOUR, "text/csv")
    at.run()
    _check_button(at).click()
    at.run()
    assert len(_results(at)) == 4
    at.file_uploader(key="bc_file").set_value(("other.csv", CSV, "text/csv"))
    at.run()
    assert "bc_rows" not in at.session_state
    assert not at.success


def test_one_radius_for_the_whole_run_from_the_sidebar(monkeypatch):
    """Every tract in a run uses the sidebar radius at the start; finishing
    a stopped run reuses it even if the slider moved since."""
    import builtins
    builtins._bc_calls, builtins._bc_radii = [], []
    monkeypatch.setenv("BC_TEST_STOP_AT", "30.3000")
    at = _app(monkeypatch).run()
    at.slider(key="gw_radius").set_value(8)
    at.file_uploader(key="bc_file").upload("tracts.csv", FOUR, "text/csv")
    at.run()
    _check_button(at).click()
    at.run()
    monkeypatch.delenv("BC_TEST_STOP_AT")
    at.slider(key="gw_radius").set_value(3)
    at.run()
    next(b for b in at.button if b.label.startswith("Finish")).click()
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert set(builtins._bc_radii) == {8}
    assert list(_results(at)["radius_mi"]) == [8, 8, 8, 8]
    assert any("now 3 mi" in i.value for i in at.info)
