"""The share link reproduces a report without carrying an address or a
parcel ID (owner's rule: no personal data in URLs)."""

from streamlit.testing.v1 import AppTest


def _app():
    import json
    import sys
    sys.path[:0] = ["src", "src/visualization"]
    import streamlit as st
    import land_check
    st.session_state["gw_site_label"] = (30.76, -98.27,
                                         "1200 COUNTY ROAD 140, BURNET, TX")
    R = {"lat": 30.76, "lon": -98.27, "parcel_acres": 53.17,
         "parcel": {"parcel_id": "51518", "acres": 53.17,
                    "owner_type": "Individual"}}
    params = land_check.permalink_params(R, 5, "split")
    st.write(json.dumps(params))


def test_link_has_coordinates_and_settings_but_no_address_or_parcel_id():
    import json
    at = AppTest.from_function(_app, default_timeout=60).run()
    assert not at.exception, [e.value for e in at.exception]
    params = json.loads(at.markdown[0].value)
    assert params["lat"] == "30.7600" and params["lon"] == "-98.2700"
    assert params["plan"] == "split"
    assert "radius" not in params  # automatic radii are recomputed
    assert "label" not in params and "parcel" not in params
    blob = json.dumps(params).lower()
    for text in ("county road", "burnet", "51518", "individual"):
        assert text not in blob


def _county_link(query):
    at = AppTest.from_file("src/visualization/app.py", default_timeout=180)
    at.query_params.update(query)
    return at.run()


def test_county_link_opens_that_county_summary():
    at = _county_link({"county": "hays county"})
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["gw_site_mode"] == "area"
    assert at.session_state["gw_area"] == "Hays"
    assert any("Hays County: what land buyers should know" in m.value
               for m in at.markdown)


def test_county_link_ignores_unknown_value():
    at = _county_link({"county": "<script>alert(1)</script>"})
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["gw_site_mode"] == "none"
