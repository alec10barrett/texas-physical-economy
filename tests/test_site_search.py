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


SETTINGS = ["gw_lat", "gw_lon", "gw_radius", "gw_radius_manual", "gw_years", "gw_supply_only",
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
    at.checkbox(key="gw_radius_manual").check().run()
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
def test_town_name_opens_county_view_not_a_tract_check(
        offline, monkeypatch, query):
    asked = []

    def fake_city(name):
        asked.append(name)
        return DRIPPING if name.lower() == "dripping springs" else None

    monkeypatch.setattr(gw, "lookup_city", fake_city)
    monkeypatch.setattr(gw, "town_county", lambda lat, lon, centers: "Hays")
    at = _site_with_custom_settings()
    at.text_input(key="gw_search").input(query).run()
    assert not at.error
    # A town isn't a tract: the county view opens, centered on the town,
    # and no parcel report runs until a tract is picked.
    assert at.session_state["gw_site_mode"] == "area"
    assert at.session_state["gw_area"] == "Hays"
    assert at.session_state["gw_town"]["name"] == "Dripping Springs"
    assert (at.session_state["gw_lat"], at.session_state["gw_lon"]) == (
        30.1954, -98.0986)
    assert at.slider(key="gw_radius").value == 9
    assert asked and asked[0].lower() == "dripping springs"


def test_town_without_a_county_still_checks_the_center(offline, monkeypatch):
    monkeypatch.setattr(gw, "lookup_city", lambda name: DRIPPING)
    monkeypatch.setattr(gw, "town_county", lambda lat, lon, centers: None)
    at = _site_with_custom_settings()
    at.text_input(key="gw_search").input("Dripping Springs").run()
    assert at.session_state["gw_site_mode"] == "tract"
    assert at.session_state["gw_site_label"][2] == (
        "Center of Dripping Springs, TX")


def test_picking_a_point_after_a_town_clears_the_town(offline, monkeypatch):
    monkeypatch.setattr(gw, "lookup_city", lambda name: DRIPPING)
    monkeypatch.setattr(gw, "town_county", lambda lat, lon, centers: "Hays")
    at = AppTest.from_function(_app, default_timeout=30)
    at.run()
    at.text_input(key="gw_search").input("Dripping Springs").run()
    assert "gw_town" in at.session_state
    at.text_input(key="gw_search").input("30.2, -98.1").run()
    assert at.session_state["gw_site_mode"] == "tract"
    assert "gw_town" not in at.session_state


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


def test_radius_is_automatic_by_default_and_has_no_slider(offline):
    at = AppTest.from_function(_app, default_timeout=30)
    at.run()
    at.text_input(key="gw_search").input("30.8379, -98.3525").run()
    assert not at.exception
    assert at.session_state["gw_radius_manual"] is False
    assert not [s for s in at.slider if s.key == "gw_radius"]


def test_auto_radius_widens_only_until_enough_wells():
    import pandas as pd
    # Wells every ~0.14 mi north of the site (0.002 deg lat).
    def wells(n):
        return pd.DataFrame({
            "latitude": [30.0 + 0.002 * (i + 1) for i in range(n)],
            "longitude": [-98.0] * n, "year": [2020] * n,
            "water_supply_use": [True] * n, "location_error": [0] * n})
    # Plenty within 5 mi: keep the tight default.
    assert gw.auto_radius(wells(12), 30.0, -98.0) == (5, 12)
    # Sparse: widen to the cap, report what was found.
    sparse = wells(3)
    assert gw.auto_radius(sparse, 30.0, -98.0) == (25, 3)
    # Wells outside the year range don't count; non-supply wells don't.
    old = wells(12).assign(year=2001)
    assert gw.auto_radius(old, 30.0, -98.0, (2010, 2026)) == (25, 0)
    mon = wells(12).assign(water_supply_use=False)
    assert gw.auto_radius(mon, 30.0, -98.0) == (25, 0)


def test_auto_radius_picks_the_smallest_step_with_ten_wells():
    import pandas as pd
    # 4 wells inside 5 mi, 4 more between 5 and 7 mi, 4 more 7-10 mi.
    miles = [1, 2, 3, 4, 5.5, 6, 6.5, 6.9, 8, 9, 9.5, 9.9]
    frame = pd.DataFrame({
        "latitude": [30.0 + m / 69.0 for m in miles],
        "longitude": [-98.0] * len(miles), "year": [2020] * len(miles),
        "water_supply_use": [True] * len(miles),
        "location_error": [0] * len(miles)})
    assert gw.auto_radius(frame, 30.0, -98.0) == (10, 12)
