"""County ("area") mode: county-wide figures only, no parcel data."""

import pandas as pd

import area_summary


def wells_table():
    rows = []
    for i in range(40):
        rows.append({"county": "Burnet", "water_supply_use": True,
                     "location_error": 0, "artesian": False,
                     "static_level_ft": 50.0 + i, "total_depth_ft": 150.0 + i,
                     "yield_gpm": 10.0, "plugged_within_48h": i < 2,
                     "latitude": 30.8 + i / 1000, "longitude": -98.3,
                     "year": 2005 + i % 20})
    rows.append({**rows[0], "county": "Llano"})
    rows.append({**rows[0], "location_error": 1})       # excluded
    rows.append({**rows[0], "water_supply_use": False})  # excluded
    return pd.DataFrame(rows)


def test_county_summary_uses_only_county_supply_wells():
    s = area_summary.county_summary(wells_table(), "Burnet", (100.0, 400.0))
    assert s["reports"] == 40
    assert s["dry_rate"] == 0.05
    assert s["level_ft"] == 69.5
    low, high = s["well_cost"]
    assert 0 < low < high
    # nothing parcel-specific
    assert not {"parcel", "parcel_id", "owner_type", "acres"} & set(s)


def test_thin_county_has_no_typical_values():
    s = area_summary.county_summary(wells_table(), "Llano", (100.0, 400.0))
    assert s["reports"] == 1
    assert s["depth_ft"] is None and s["well_cost"] is None


def test_unknown_county():
    assert area_summary.county_summary(wells_table(), "Loving") is None


def test_county_level_change():
    change = pd.DataFrame({"county": ["Burnet"] * 4 + ["Llano"],
                           "change_ft": [2.0, 3.0, -1.0, 4.0, 9.0]})
    c = area_summary.county_level_change(change, "Burnet", 16)
    assert c["wells"] == 4 and c["declined_share"] == 0.75
    assert area_summary.county_level_change(change, "Llano", 16) is None
