"""Attach regulatory, utility, and monitored-water context to wells.

Inputs (downloaded to data/raw/external/, see each manifest.json):
  twdb_gcd/                 Groundwater Conservation District boundaries
  twdb_major_aquifers/      TWDB major aquifers
  twdb_minor_aquifers/      TWDB minor aquifers
  puc_water_ccn/            PUC water utility service areas (CCNs)
  twdb_gwdb/                TWDB Groundwater Database bulk download

Outputs (data/processed/water_context/):
  well_context.csv          per SDR report: district, aquifers, inside a water CCN
  gcd_directory.csv         district names and public contact details
  boundaries/*.geojson      boundaries rounded to ~100 m, for runtime lookup
  gwdb_wells.csv            GWDB wells: aquifer, depth, use (no owner/driller)
  gwdb_quality.csv          latest TDS / nitrate / arsenic / fluoride per GWDB well
  gwdb_levels.csv           monitored depth-to-water measurements since 1980
  gwdb_level_change.csv     per monitored well: 2001–2010 vs 2017–2026 mean depth
  domestic_growth_grid.csv  new domestic wells by cell/county/year, in or out of a CCN
  water_context_summary.json

Privacy: GWDB owner and driller names are never read.

Run:
  python src/visualization/build_water_context.py
  python src/visualization/build_water_context.py --growth-only   # fast rerun
  python src/visualization/build_water_context.py --wells-only    # GWDB well list
  python src/visualization/build_water_context.py --service-areas-only
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import geo  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EXT = ROOT / "data/raw/external"
GWDB = EXT / "twdb_gwdb/extracted/GWDBDownload"
WELLS = ROOT / "data/processed/groundwater/well_subsurface.csv"
OUT = ROOT / "data/processed/water_context"

LAYERS = {
    "gcd": EXT / "twdb_gcd/twdb_gcd_boundaries.geojson",
    "major_aquifers": EXT / "twdb_major_aquifers/twdb_major_aquifers.geojson",
    "minor_aquifers": EXT / "twdb_minor_aquifers/twdb_minor_aquifers.geojson",
    "water_ccn": EXT / "puc_water_ccn/puc_water_ccn_service_areas.geojson",
    "pws_service_areas": (EXT / "twdb_pws_service_areas/"
                          "twdb_pws_service_areas.geojson"),
}
KEEP_FIELDS = {
    "gcd": ["DistrictName", "OfficialName", "DistrictId"],
    "major_aquifers": ["AquiferName"],
    "minor_aquifers": ["AquiferName"],
    "water_ccn": ["CCN_NO", "UTILITY", "STATUS"],
    "pws_service_areas": ["pwsName", "PWSId", "STATUS", "surveyYear",
                          "Source"],
}

# Constituents: parameter codes -> (name, unit, multiplier to that unit).
# Nitrate is standardized to mg/L as N (EPA's limit is 10 mg/L as N);
# nitrate as NO3 converts with 14.007 / 62.004.
PARAMETERS = {
    "70301": ("TDS", "mg/L", 1.0),
    "71851": ("Nitrate (as N)", "mg/L", 14.007 / 62.004),
    "00618": ("Nitrate (as N)", "mg/L", 1.0),
    "00631": ("Nitrate (as N)", "mg/L", 1.0),
    "01000": ("Arsenic", "µg/L", 1.0),
    "01002": ("Arsenic", "µg/L", 1.0),
    "00950": ("Fluoride", "mg/L", 1.0),
    "00951": ("Fluoride", "mg/L", 1.0),
}
LEVELS_SINCE = 1980
EARLY_PERIOD = (2001, 2010)
RECENT_PERIOD = (2017, 2026)

READ_KW = dict(sep="|", dtype=str, quoting=3, encoding="latin-1",
               on_bad_lines="skip")
stats = {}


def simplify_geojson(path, out_path, keep_fields, decimals=3):
    """Round coordinates (~100 m), drop repeated vertices and properties we
    don't use. Small enough to load in the app."""
    data = json.loads(Path(path).read_text())

    def ring(coords):
        rounded = [[round(x, decimals), round(y, decimals)]
                   for x, y, *_ in coords]
        cleaned = [rounded[0]]
        for point in rounded[1:]:
            if point != cleaned[-1]:
                cleaned.append(point)
        return cleaned if len(cleaned) >= 4 else None

    features = []
    for feature in data["features"]:
        geometry = feature.get("geometry") or {}
        polygons = geo._polygons_of(geometry)
        new_polygons = []
        for polygon in polygons:
            rings = [r for r in (ring(c) for c in polygon) if r]
            if rings:
                new_polygons.append(rings)
        if not new_polygons:
            continue
        features.append({
            "type": "Feature",
            "properties": {k: (feature["properties"] or {}).get(k)
                           for k in keep_fields},
            "geometry": {"type": "MultiPolygon",
                         "coordinates": new_polygons},
        })
    Path(out_path).write_text(json.dumps(
        {"type": "FeatureCollection", "features": features},
        separators=(",", ":"),
    ))
    return len(features), len(data.get("features", []))


def read_gwdb(prefix, usecols):
    frames = []
    for part in ["Major", "Minor", "Combination", "OtherUnassigned"]:
        path = GWDB / f"{prefix}{part}.txt"
        print("Reading:", path)
        frames.append(pd.read_csv(path, usecols=usecols, **READ_KW))
    data = pd.concat(frames, ignore_index=True)
    stats[f"{prefix}_rows"] = len(data)
    return data


def build_domestic_growth():
    """New domestic wells by grid cell, county, year, and whether the point
    is inside a water utility service area (CCN). Domestic wells are
    self-supplied homes, so clusters outside CCNs mark growth beyond
    utility service."""
    context = pd.read_csv(OUT / "well_context.csv",
                          dtype={"report_id": str})
    wells = pd.read_csv(
        WELLS,
        usecols=["report_id", "grid_latitude", "grid_longitude", "county",
                 "year", "proposed_use", "location_error"],
        dtype={"report_id": str},
    )
    domestic = wells[(wells["proposed_use"] == "Domestic")
                     & (wells["location_error"] == 0)].merge(
        context[["report_id", "in_water_ccn", "in_public_water_system",
                 "gcd"]], on="report_id", how="inner",
    )
    growth = (
        domestic.groupby(["grid_latitude", "grid_longitude", "county",
                          "year", "in_water_ccn", "in_public_water_system"],
                         dropna=False)
        .size().rename("domestic_wells").reset_index()
    )
    growth.to_csv(OUT / "domestic_growth_grid.csv", index=False)
    stats["domestic_growth_rows"] = len(growth)
    stats["domestic_wells_outside_ccn_share"] = round(
        float((~domestic["in_water_ccn"].astype(bool)).mean()), 3
    )
    stats["domestic_wells_outside_any_pws_share"] = round(
        float((~domestic["in_public_water_system"].astype(bool)).mean()), 3
    )


def build_gwdb_wells():
    """GWDB well list: location, the aquifer TWDB assigned, depth and use.
    Written to gwdb_wells.csv so the app can tell which aquifer local
    driller wells tap (driller reports don't record it). No owner or driller
    fields."""
    main_wells = pd.read_csv(
        GWDB / "WellMain.txt",
        usecols=["StateWellNumber", "LatitudeDD", "LongitudeDD", "Aquifer",
                 "WellDepth", "WellUse", "County"],
        **READ_KW,
    ).drop_duplicates("StateWellNumber")
    main_wells["latitude"] = pd.to_numeric(main_wells["LatitudeDD"],
                                           errors="coerce").round(3)
    main_wells["longitude"] = pd.to_numeric(main_wells["LongitudeDD"],
                                            errors="coerce").round(3)
    main_wells["well_depth_ft"] = pd.to_numeric(main_wells["WellDepth"],
                                                errors="coerce")
    main_wells = main_wells.rename(columns={
        "StateWellNumber": "state_well_number", "Aquifer": "aquifer",
        "WellUse": "well_use", "County": "county",
    })[["state_well_number", "latitude", "longitude", "aquifer",
        "well_depth_ft", "well_use", "county"]]
    stats["gwdb_wells"] = len(main_wells)
    main_wells.to_csv(OUT / "gwdb_wells.csv", index=False)
    return main_wells


def build_service_areas():
    """Build just the public-water boundaries without the GWDB pipeline."""
    source = LAYERS["pws_service_areas"]
    if not source.exists():
        raise FileNotFoundError(
            f"Public water service areas not found: {source}. "
            "Run src/ingestion/fetch_water_service_areas.py first."
        )
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "boundaries").mkdir(exist_ok=True)
    count, source_count = simplify_geojson(
        source, OUT / "boundaries/pws_service_areas.geojson",
        KEEP_FIELDS["pws_service_areas"], decimals=4)
    omitted = source_count - count
    print(f"Built {count:,} of {source_count:,} public water service areas.")
    if omitted:
        print(f"Omitted {omitted:,} source records without a usable "
              "polygon boundary.")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if "--service-areas-only" in sys.argv:
        build_service_areas()
        return
    if "--wells-only" in sys.argv:
        build_gwdb_wells()
        print(json.dumps(stats, indent=2))
        return
    if "--growth-only" in sys.argv:
        build_domestic_growth()
        print(json.dumps(stats, indent=2))
        return
    (OUT / "boundaries").mkdir(exist_ok=True)

    # -----------------------------------------------------
    # BOUNDARIES
    # -----------------------------------------------------
    layers = {}
    for name, path in LAYERS.items():
        print("Loading:", path)
        layers[name] = geo.load_polygons(path, KEEP_FIELDS[name])
        stats[f"{name}_features"] = len(layers[name])
        out_path = OUT / "boundaries" / f"{name}.geojson"
        simplify_geojson(path, out_path, KEEP_FIELDS[name])
        stats[f"{name}_simplified_mb"] = round(
            out_path.stat().st_size / 1e6, 1
        )

    raw_gcd = json.loads(LAYERS["gcd"].read_text())
    directory = pd.DataFrame([f["properties"] for f in raw_gcd["features"]])
    directory = directory[[
        "DistrictId", "DistrictName", "OfficialName", "Phone", "Email",
        "Website", "MailAddr1", "MailAddr2", "MailCity", "MailState",
        "MailZip",
    ]].drop_duplicates("DistrictId")
    directory.to_csv(OUT / "gcd_directory.csv", index=False)

    # -----------------------------------------------------
    # SDR WELLS -> district, aquifers, utility service area
    # -----------------------------------------------------
    wells = pd.read_csv(WELLS, usecols=["report_id", "latitude",
                                        "longitude"],
                        dtype={"report_id": str})
    lons, lats = wells["longitude"].to_numpy(), wells["latitude"].to_numpy()
    print(f"Locating {len(wells):,} reports in boundaries…")
    wells["gcd"] = geo.assign(layers["gcd"], lons, lats, "DistrictName")
    wells["major_aquifer"] = geo.assign_all(layers["major_aquifers"], lons,
                                            lats, "AquiferName")
    wells["minor_aquifer"] = geo.assign_all(layers["minor_aquifers"], lons,
                                            lats, "AquiferName")
    ccn = geo.assign(layers["water_ccn"], lons, lats, "CCN_NO")
    wells["in_water_ccn"] = pd.Series(ccn).notna().to_numpy()
    pws = geo.assign(layers["pws_service_areas"], lons, lats, "PWSId")
    wells["in_public_water_system"] = pd.Series(pws).notna().to_numpy()
    wells.drop(columns=["latitude", "longitude"]).to_csv(
        OUT / "well_context.csv", index=False
    )
    stats["reports_in_gcd"] = int(wells["gcd"].notna().sum())
    stats["reports_on_major_aquifer"] = int(
        wells["major_aquifer"].notna().sum()
    )
    stats["reports_in_water_ccn"] = int(wells["in_water_ccn"].sum())
    stats["reports_in_public_water_system"] = int(
        wells["in_public_water_system"].sum()
    )

    # -----------------------------------------------------
    # GWDB WELL LOCATIONS (no owner/driller fields)
    # -----------------------------------------------------
    main_wells = build_gwdb_wells()

    # -----------------------------------------------------
    # WATER QUALITY: latest result per well and constituent
    # -----------------------------------------------------
    quality = read_gwdb(
        "WaterQuality",
        ["StateWellNumber", "SampleDate", "ParameterCode", "ParameterFlag",
         "ParameterValue", "Reliability"],
    )
    quality = quality[quality["ParameterCode"].isin(PARAMETERS)].copy()
    quality["constituent"] = quality["ParameterCode"].map(
        lambda c: PARAMETERS[c][0]
    )
    quality["unit"] = quality["ParameterCode"].map(lambda c: PARAMETERS[c][1])
    quality["value"] = (
        pd.to_numeric(quality["ParameterValue"], errors="coerce")
        * quality["ParameterCode"].map(lambda c: PARAMETERS[c][2])
    )
    quality["sample_date"] = pd.to_datetime(quality["SampleDate"],
                                            errors="coerce")
    quality = quality.dropna(subset=["value", "sample_date"])
    quality = quality[quality["value"] >= 0]
    quality["below_detection"] = quality["ParameterFlag"].fillna("").str.strip().eq("<")
    quality = (
        quality.sort_values("sample_date")
        .drop_duplicates(["StateWellNumber", "constituent"], keep="last")
        .rename(columns={"StateWellNumber": "state_well_number"})
    )
    quality["sample_year"] = quality["sample_date"].dt.year
    quality = quality.merge(main_wells, on="state_well_number", how="inner")
    quality[[
        "state_well_number", "latitude", "longitude", "aquifer",
        "well_depth_ft", "well_use", "constituent", "unit", "value",
        "below_detection", "sample_year",
    ]].round({"value": 3}).to_csv(OUT / "gwdb_quality.csv", index=False)
    stats["gwdb_quality_rows"] = len(quality)
    stats["gwdb_quality_by_constituent"] = (
        quality["constituent"].value_counts().to_dict()
    )

    # -----------------------------------------------------
    # MONITORED WATER LEVELS
    # -----------------------------------------------------
    levels = read_gwdb(
        "WaterLevels",
        ["StateWellNumber", "Status", "MeasurementDate", "DepthFromLSD"],
    )
    levels = levels[levels["Status"].str.strip() == "Publishable"].copy()
    levels["depth_ft"] = pd.to_numeric(levels["DepthFromLSD"],
                                       errors="coerce")
    levels["date"] = pd.to_datetime(levels["MeasurementDate"],
                                    errors="coerce")
    levels = levels.dropna(subset=["depth_ft", "date"])
    levels = levels[(levels["depth_ft"] >= 0) & (levels["depth_ft"] <= 3000)]
    levels = levels.rename(columns={"StateWellNumber": "state_well_number"})
    levels["year"] = levels["date"].dt.year

    recent = levels[levels["year"] >= LEVELS_SINCE]
    recent = recent.merge(
        main_wells[["state_well_number", "latitude", "longitude",
                    "aquifer"]],
        on="state_well_number", how="inner",
    )
    recent["decimal_year"] = (
        recent["year"] + (recent["date"].dt.dayofyear - 1) / 365.25
    ).round(3)
    recent[["state_well_number", "latitude", "longitude", "aquifer",
            "decimal_year", "depth_ft"]].to_csv(OUT / "gwdb_levels.csv",
                                                index=False)
    stats["gwdb_level_rows_since_1980"] = len(recent)

    def period_mean(frame, period, name):
        part = frame[frame["year"].between(*period)]
        return part.groupby("state_well_number")["depth_ft"].agg(
            **{f"{name}_mean_ft": "mean", f"{name}_n": "size"}
        )

    change = period_mean(levels, EARLY_PERIOD, "early").join(
        period_mean(levels, RECENT_PERIOD, "recent"), how="inner"
    ).reset_index()
    change["change_ft"] = change["recent_mean_ft"] - change["early_mean_ft"]
    change = change.merge(main_wells, on="state_well_number", how="inner")
    change.round(2).to_csv(OUT / "gwdb_level_change.csv", index=False)
    stats["gwdb_wells_with_period_change"] = len(change)

    build_domestic_growth()

    summary = {
        "built_at": datetime.now(timezone.utc).isoformat(),
        "inputs": {k: str(v.relative_to(ROOT)) for k, v in LAYERS.items()},
        "gwdb": str(GWDB.relative_to(ROOT)),
        "parameters": {k: v[0] for k, v in PARAMETERS.items()},
        "periods": {"early": EARLY_PERIOD, "recent": RECENT_PERIOD},
        "stats": stats,
    }
    (OUT / "water_context_summary.json").write_text(
        json.dumps(summary, indent=2, default=str)
    )
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
