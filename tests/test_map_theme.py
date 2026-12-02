"""Map basemaps follow the viewer's light/dark theme."""

import common


def test_light_by_default_outside_a_running_app():
    assert common.is_dark_theme() is False
    assert common.basemap() == "carto-positron"
    assert common.basemap("open-street-map") == "open-street-map"
    assert common.map_line_color("#1b64be") == "#1b64be"


def test_dark_theme_uses_dark_tiles_and_light_lines(monkeypatch):
    monkeypatch.setattr(common, "is_dark_theme", lambda: True)
    assert common.basemap() == "carto-darkmatter"
    assert common.basemap("open-street-map") == "carto-darkmatter"
    assert common.map_line_color("#1b64be") != "#1b64be"


def test_texas_map_layout_follows_theme(monkeypatch):
    import plotly.graph_objects as go
    fig = common.texas_map_layout(go.Figure())
    assert fig.layout.map.style == "carto-positron"
    monkeypatch.setattr(common, "is_dark_theme", lambda: True)
    fig = common.texas_map_layout(go.Figure())
    assert fig.layout.map.style == "carto-darkmatter"
