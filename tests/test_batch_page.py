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

    def fake_evaluate(wells, lat, lon):
        calls.append((lat, lon))
        if os.environ.get("BC_TEST_FAIL_AT") == f"{lat:.4f}":
            raise KeyboardInterrupt("simulated stop")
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
                              lambda facts, R, answers: dict(KEY_FIELDS)), \
            mock.patch.object(land_check, "report_payload",
                              lambda *a, **k: {}), \
            mock.patch.object(batch_page.pdf_report, "build_pdf",
                              lambda payload: b"%PDF-stub"):
        batch_page.render()


CSV = (b"label,address,lat,lon\n"
       b"Tract A,,30.6624,-97.7604\n"
       b"Tract B,,31.1000,-99.3000\n")


def _app():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.environ["BC_TEST_SRC"] = root
    os.environ["TPEO_USAGE_LOG"] = "0"
    os.environ["TPEO_PAYWALL"] = "0"
    return AppTest.from_function(_batch_script, default_timeout=60)


def _check_button(at):
    return next(b for b in at.button if b.label.startswith("Check "))


def test_batch_run_with_pdfs_finishes_without_error():
    # Regression: the run stored its PDFs under the checkbox's widget key
    # ("bc_pdfs"), which raised StreamlitWidgetAlreadyInstantiatedError at
    # the end of every run.
    at = _app().run()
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
