"""The public-water boundaries can be refreshed independently of GWDB."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/visualization"))
import build_water_context as build  # noqa: E402
import water_context  # noqa: E402


def test_build_service_areas_simplifies_and_keeps_source_status(
        tmp_path, monkeypatch):
    source = tmp_path / "source.geojson"
    source.write_text(json.dumps({
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {
                "pwsName": "Test Water System", "PWSId": "TX0123456",
                "STATUS": "Not Started", "surveyYear": 2026,
                "Source": "System", "unused": "drop me",
            },
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[ -98.0, 30.0], [-97.9, 30.0],
                                 [-97.9, 30.1], [-98.0, 30.0]]],
            },
        }],
    }))
    monkeypatch.setattr(build, "LAYERS", {
        **build.LAYERS, "pws_service_areas": source})
    monkeypatch.setattr(build, "OUT", tmp_path / "processed")

    build.build_service_areas()

    output = json.loads((tmp_path / "processed/boundaries/"
                         "pws_service_areas.geojson").read_text())
    feature = output["features"][0]
    assert feature["properties"] == {
        "pwsName": "Test Water System", "PWSId": "TX0123456",
        "STATUS": "Not Started", "surveyYear": 2026, "Source": "System",
    }
    assert feature["geometry"]["type"] == "MultiPolygon"


def test_service_area_build_requires_downloaded_input(tmp_path, monkeypatch):
    monkeypatch.setattr(build, "LAYERS", {
        **build.LAYERS, "pws_service_areas": tmp_path / "missing.geojson"})
    monkeypatch.setattr(build, "OUT", tmp_path / "processed")
    with pytest.raises(FileNotFoundError, match="fetch_water_service_areas"):
        build.build_service_areas()


def test_regulation_facts_preserves_public_water_boundary_vintage(monkeypatch):
    pws = [{"pwsName": "Test Water System", "PWSId": "TX0123456",
            "STATUS": "Not Started", "surveyYear": 2026,
            "Source": "System"}]
    monkeypatch.setattr(water_context, "load_boundaries", lambda: {
        "pws_service_areas": pws, "water_ccn": []})
    monkeypatch.setattr(water_context.geo, "locate",
                        lambda features, lon, lat: features)

    facts = water_context.regulation_facts(30.0, -98.0)

    assert facts["systems"] == ["Test Water System"]
    assert facts["service_area_layers"] == {
        "twdb_public_water": True, "puc_water_ccn": True}
    assert facts["pws_service_areas"] == [{
        "name": "Test Water System", "id": "TX0123456",
        "status": "Not Started", "survey_year": 2026, "source": "System",
    }]
