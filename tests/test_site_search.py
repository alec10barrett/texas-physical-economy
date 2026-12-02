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


@pytest.mark.parametrize("text, name", [
    ("Dripping Springs", "Dripping Springs"),
    ("Dripping Springs, TX", "Dripping Springs"),
    ("dripping springs tx", "dripping springs"),
    ("Dripping Springs, Texas", "Dripping Springs"),
    ("near Dripping Springs, TX", "Dripping Springs"),
    ("O'Donnell, TX", "O'Donnell"),
    ("San Antonio, Tex.", "San Antonio"),
    ("1200 County Road 140, Burnet", None),   # an address
    ("30.05, -99.14", None),
    ("", None),
])
def test_place_name(text, name):
    from matching.land_context import place_name
    assert place_name(text) == name


DRIPPING = {"name": "Dripping Springs", "lat": 30.1954, "lon": -98.0986,
            "population": 6587}


@pytest.mark.parametrize("query", ["Dripping Springs", "Dripping Springs, TX",
                                   "near dripping springs"])
def test_town_name_goes_to_town_center(offline, monkeypatch, query):
    asked = []

    def fake_city(name):
        asked.append(name)
        return DRIPPING if name.lower() == "dripping springs" else None

    monkeypatch.setattr(gw, "lookup_city", fake_city)
    at = _site_with_custom_settings()
    at.text_input(key="gw_search").input(query).run()
    assert not at.error
    assert (at.session_state["gw_lat"], at.session_state["gw_lon"]) == (
        30.1954, -98.0986)
    assert at.session_state["gw_site_mode"] == "tract"
    assert at.session_state["gw_site_label"][2] == (
        "Center of Dripping Springs, TX")
    assert at.slider(key="gw_radius").value == 9
    assert asked and asked[0].lower() == "dripping springs"


def test_county_with_state_suffix_is_a_county(offline):
    at = AppTest.from_function(_app, default_timeout=30)
    at.run()
    at.text_input(key="gw_search").input("Hays County, TX").run()
    assert at.session_state["gw_site_mode"] == "area"
    assert at.session_state["gw_area"] == "Hays"


def test_city_service_down_falls_back_to_address_search(offline, monkeypatch):
    def down(name):
        raise gw.requests.ConnectionError("down")

    monkeypatch.setattr(gw, "lookup_city", down)
    at = _site_with_custom_settings()
    before = _snapshot(at)
    at.text_input(key="gw_search").input("Dripping Springs").run()
    assert at.error and "No Texas match" in at.error[0].value
    assert _snapshot(at) == before


def test_census_places_include_unincorporated_communities(tmp_path):
    import places
    path = tmp_path / "tx_places.csv"
    path.write_text("name,kind,geoid,lat,lon,land_sq_mi\n"
                    "Driftwood,community,4821400,30.133072,-98.037292,9.1\n"
                    "Midway,city,1,31.0,-95.7,0.5\n"
                    "Midway,community,2,32.0,-97.0,4.0\n")
    places.load_places.cache_clear()
    found = places.find_place("driftwood", path)
    assert found["kind"] == "community" and found["lat"] == 30.133072
    assert places.find_place("Midway", path)["lat"] == 32.0  # larger one
    assert places.find_place("Spicewood", path) is None
    assert places.split_name("Driftwood CDP") == ("Driftwood", "community")
    assert places.split_name("Dripping Springs city") == (
        "Dripping Springs", "city")
    places.load_places.cache_clear()


def _use_point_twice():
    import sys
    sys.path[:0] = ["src", "src/visualization"]
    import streamlit as st
    import groundwater_page as gw
    st.session_state["gw_candidate"] = (30.5, -98.2, "A spot")
    gw._on_use_candidate()
    gw._on_use_candidate()  # already used: must not raise
    st.write(st.session_state["gw_lat"])


def test_use_this_point_twice_does_not_crash():
    at = AppTest.from_function(_use_point_twice, default_timeout=30).run()
    assert not at.exception, [e.value for e in at.exception]
