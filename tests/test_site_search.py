"""Site search and site settings (groundwater_page), run in Streamlit's
AppTest with a tiny well table and no network."""

import pytest
from streamlit.testing.v1 import AppTest

import groundwater_page as gw


def _app():
    import pandas as pd
    import streamlit as st

    import groundwater_page as gw

    wells = pd.DataFrame({
        "county": ["Burnet", "Hays"], "latitude": [30.80, 30.00],
        "longitude": [-98.30, -98.00], "year": [2001, 2025]})
    gw._init_site()
    gw.render_search_box(wells)
    if not st.session_state.get("hide_settings"):
        gw.site_settings(wells, st.sidebar)


SETTINGS = ["gw_lat", "gw_lon", "gw_radius", "gw_years", "gw_supply_only",
            "gw_site_label", "gw_site_mode", "gw_area"]


def _snapshot(at):
    return {key: at.session_state[key] if key in at.session_state else None
            for key in SETTINGS}


@pytest.fixture
def offline(monkeypatch):
    """No network: the address geocoder and city lookup find nothing."""
    monkeypatch.setattr(gw, "geocode_address", lambda query: None)
    monkeypatch.setattr(gw.usage, "log", lambda *a, **k: None)
    if hasattr(gw, "lookup_city"):
        monkeypatch.setattr(gw, "lookup_city", lambda name: None)


def _site_with_custom_settings():
    at = AppTest.from_function(_app, default_timeout=30)
    at.run()
    at.text_input(key="gw_search").input("30.8379, -98.3525").run()
    at.slider(key="gw_radius").set_value(9).run()
    at.slider(key="gw_years").set_value((2005, 2020)).run()
    at.checkbox(key="gw_supply_only").uncheck().run()
    assert at.session_state["gw_lat"] == 30.8379
    assert at.session_state["gw_radius"] == 9
    return at


@pytest.mark.parametrize("query", [
    "Nowhere Special, TX",        # address/city with no match
    "40.0, -75.0",                # coordinates outside Texas
])
def test_failed_search_changes_nothing(offline, query):
    at = _site_with_custom_settings()
    before = _snapshot(at)
    at.text_input(key="gw_search").input(query).run()
    assert at.error, "a failed search should say so"
    assert _snapshot(at) == before
    assert at.slider(key="gw_radius").value == 9


def test_settings_survive_a_run_without_their_widgets(offline):
    """Streamlit drops a widget's state when a run doesn't draw it (another
    page, an interrupted rerun). The report's settings must not fall back
    to the slider minimum (1 mi) when the widgets come back."""
    at = _site_with_custom_settings()
    at.session_state["hide_settings"] = True
    at.run()
    at.session_state["hide_settings"] = False
    at.run()
    assert at.slider(key="gw_radius").value == 9
    assert tuple(at.slider(key="gw_years").value) == (2005, 2020)
    assert at.checkbox(key="gw_supply_only").value is False
    at.text_input(key="gw_search").input("Nowhere Special").run()
    assert at.slider(key="gw_radius").value == 9


def test_successful_search_keeps_radius(offline):
    at = _site_with_custom_settings()
    at.text_input(key="gw_search").input("30.70, -98.20").run()
    assert at.session_state["gw_lat"] == 30.7
    assert at.slider(key="gw_radius").value == 9
