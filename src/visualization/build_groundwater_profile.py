"""Build subsurface / groundwater datasets for the Land check page.

Joins the TWDB Submitted Driller Report (SDR) detail tables that the rest of
the pipeline does not use -- water levels, well tests, borehole depths,
lithology, and injurious-water flags -- onto the map-eligible report links.

Outputs (data/processed/groundwater/):
  well_subsurface.csv       one row per report: depth, water level, yield, flags
  lithology_grid.csv        feet of each lithology class per grid cell and depth band
  county_water_levels.csv   county x year median reported static water level
  groundwater_summary.json  row counts, exclusions, and thresholds used

Privacy: owner names/addresses are never read. Coordinates are rounded to
three decimals (~100 m) in the per-report output.

Run:
  python src/visualization/build_groundwater_profile.py
"""

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
SDR = ROOT / "SDRDownload/SDRDownload"
LINKS = ROOT / "data/processed/map/business/report_business_links.csv"
OUT = ROOT / "data/processed/groundwater"

# Plausibility limits. Values outside are treated as missing, not clipped.
MAX_DEPTH_FT = 8000
MAX_LEVEL_FT = 3000
MAX_YIELD_GPM = 10000

# Uses where a static water level reflects a water-supply aquifer.
WATER_SUPPLY_USES = [
    "Domestic",
    "Irrigation",
    "Stock",
    "Public Supply",
    "Industrial",
]

DEPTH_BANDS = [
    (0, 25, "0–25 ft"),
    (25, 50, "25–50 ft"),
    (50, 100, "50–100 ft"),
    (100, 200, "100–200 ft"),
    (200, 400, "200–400 ft"),
    (400, 800, "400–800 ft"),
    (800, MAX_DEPTH_FT, "800+ ft"),
]

READ_KW = dict(
    sep="|",
    dtype=str,
    quoting=3,  # csv.QUOTE_NONE: source text contains stray quotes
    on_bad_lines="skip",
    encoding="latin-1",
)

stats = {}


def read_sdr(name, usecols):
    path = SDR / f"{name}.txt"
    print("Reading:", path)
    data = pd.read_csv(path, usecols=usecols, **READ_KW)
    stats[f"{name}_rows"] = len(data)
    data = data.rename(columns={"WellReportTrackingNumber": "report_id"})
    data["report_id"] = data["report_id"].str.strip()
    return data


def numeric(series):
    return pd.to_numeric(series, errors="coerce")


# ---------------------------------------------------------
# LITHOLOGY CLASSIFICATION
# ---------------------------------------------------------

# Modifier words are removed so "sandy clay" classifies as clay.
MODIFIERS = re.compile(
    r"\b(sandy|clayey|clayy|silty|limey|limy|shaly|shaley|gravelly|"
    r"gravely|rocky|calichy|calichey|chalky)\b"
)

# Ordered (class, pattern). The earliest match position in the cleaned
# description wins; ties go to list order.
LITHOLOGY_CLASSES = [
    ("Sand & gravel", r"sand\s*(and|&|/|,)?\s*gravel"),
    ("Topsoil / fill", r"top\s*soil|\bsoil\b|\bfill\b|concrete|asphalt|"
                       r"pavement|base\b|\bdirt\b|\bloam\b|overburden|"
                       r"^\s*(surface|top)\s*$"),
    ("Caliche", r"calich"),
    ("Red beds", r"red\s*beds?"),
    ("Sandstone", r"sand\s*stone|sandrock|\bss\b"),
    ("Limestone / dolomite", r"lime\s*stone|\blime\b|dolomite|chalk|"
                             r"marl|\bls\b"),
    ("Lignite / coal", r"lignite|\bcoal\b"),
    ("Gypsum / anhydrite", r"gyp|anhydrite|salt\b"),
    ("Granite / hard rock", r"granite|igneous|basalt|schist|gneiss|"
                            r"quartzite|volcanic"),
    ("Shale", r"shale"),
    ("Clay", r"clay|gumbo"),
    ("Gravel", r"gravel|conglomerate"),
    ("Sand", r"sand|\bsnd\b"),
    ("Silt", r"silt"),
    ("Rock (unspecified)", r"rock"),
]
COMPILED_CLASSES = [(name, re.compile(p)) for name, p in LITHOLOGY_CLASSES]


# Older migrated records carry the interval inside the description, e.g.
# "15-30 Clay", "0/16-SANDY CLAY", "(0) to (7) Fill", "8 10 Clay".
EMBEDDED_RANGE = re.compile(
    r"^\s*\(?(?P<top>\d+(?:\.\d+)?)\)?\s*(?:-|–|/|to|\s)\s*"
    r"\(?(?P<bottom>\d+(?:\.\d+)?)\)?\s*(?:ft\.?|')?\s*[:\-,.]?\s*"
    r"(?P<rest>.*)$",
    re.IGNORECASE,
)


def recover_embedded_ranges(lith):
    """Fill missing Top/Bottom depths from ranges written in the text."""
    missing = lith["top"].isna() & lith["bottom"].isna()
    parsed = lith.loc[missing, "LithologyDescription"].str.extract(
        EMBEDDED_RANGE
    )
    ok = parsed["top"].notna()
    idx = parsed.index[ok]
    lith.loc[idx, "top"] = pd.to_numeric(parsed.loc[ok, "top"])
    lith.loc[idx, "bottom"] = pd.to_numeric(parsed.loc[ok, "bottom"])
    lith.loc[idx, "LithologyDescription"] = parsed.loc[ok, "rest"]
    stats["lithology_rows_missing_depths"] = int(missing.sum())
    stats["lithology_rows_depths_recovered_from_text"] = int(ok.sum())
    return lith


def classify_lithology(description):
    if not isinstance(description, str):
        return "Not described"
    text = MODIFIERS.sub(" ", description.lower())
    best = None
    for order, (name, pattern) in enumerate(COMPILED_CLASSES):
        match = pattern.search(text)
        if match and (best is None or (match.start(), order) < best[:2]):
            best = (match.start(), order, name)
    return best[2] if best else "Other / not classified"


def main():
    OUT.mkdir(parents=True, exist_ok=True)

    # -----------------------------------------------------
    # BASE: map-eligible reports with location and company
    # -----------------------------------------------------
    print("Reading:", LINKS)
    base = pd.read_csv(
        LINKS,
        usecols=[
            "report_id", "latitude", "longitude", "grid_latitude",
            "grid_longitude", "county", "year", "proposed_use",
            "well_type", "location_error", "map_eligible", "company_name",
            "drilling_end_date",
        ],
        dtype={"report_id": str},
    )
    stats["link_rows"] = len(base)
    base = base[base["map_eligible"].astype(str) == "True"].drop(
        columns="map_eligible"
    )
    base["report_id"] = base["report_id"].str.strip()
    stats["map_eligible_reports"] = len(base)

    # -----------------------------------------------------
    # BOREHOLE: total depth = deepest reported borehole bottom
    # -----------------------------------------------------
    bore = read_sdr("WellBoreHole", ["WellReportTrackingNumber", "BottomDepth"])
    bore["depth"] = numeric(bore["BottomDepth"])
    bore = bore[(bore["depth"] > 0) & (bore["depth"] <= MAX_DEPTH_FT)]
    depth = bore.groupby("report_id")["depth"].max().rename("total_depth_ft")

    # -----------------------------------------------------
    # WATER LEVELS: first plausible measurement per report
    # -----------------------------------------------------
    levels = read_sdr(
        "WellLevels",
        ["WellReportTrackingNumber", "Measurement", "MeasurementDate",
         "ArtesianFlow", "MeasurementMethod"],
    )
    levels["artesian"] = levels["ArtesianFlow"].notna()
    levels["level"] = numeric(levels["Measurement"])
    stats["level_rows_implausible"] = int(
        (levels["level"].notna()
         & ((levels["level"] < 0) | (levels["level"] > MAX_LEVEL_FT))).sum()
    )
    levels.loc[
        (levels["level"] < 0) | (levels["level"] > MAX_LEVEL_FT), "level"
    ] = np.nan
    levels = levels.sort_values(["report_id", "MeasurementDate"])
    artesian = levels.groupby("report_id")["artesian"].any()
    level_rows = levels.dropna(subset=["level"]).drop_duplicates("report_id")
    level = level_rows.set_index("report_id")[
        ["level", "MeasurementDate", "MeasurementMethod"]
    ].rename(columns={
        "level": "static_level_ft",
        "MeasurementDate": "level_date",
        "MeasurementMethod": "level_method",
    })

    # -----------------------------------------------------
    # WELL TESTS: highest plausible yield per report
    # -----------------------------------------------------
    tests = read_sdr(
        "WellTest",
        ["WellReportTrackingNumber", "TestType", "Yield", "Drawdown"],
    )
    tests["yield"] = numeric(tests["Yield"])
    tests["drawdown"] = numeric(tests["Drawdown"])
    tests = tests[(tests["yield"] > 0) & (tests["yield"] <= MAX_YIELD_GPM)]
    tests.loc[
        (tests["drawdown"] < 0) | (tests["drawdown"] > MAX_DEPTH_FT),
        "drawdown",
    ] = np.nan
    tests = tests.sort_values(["report_id", "yield"], ascending=[True, False])
    test = tests.drop_duplicates("report_id").set_index("report_id")[
        ["yield", "drawdown", "TestType"]
    ].rename(columns={
        "yield": "yield_gpm",
        "drawdown": "drawdown_ft",
        "TestType": "test_type",
    })

    # -----------------------------------------------------
    # INJURIOUS CONSTITUENTS
    # -----------------------------------------------------
    inj = read_sdr(
        "WellInjuriousConstituent",
        ["WellReportTrackingNumber", "NaturalInjuriousConstituent",
         "UnNaturalInjuriousConstituent"],
    )
    inj_long = pd.concat([
        inj[["report_id", "NaturalInjuriousConstituent"]].rename(
            columns={"NaturalInjuriousConstituent": "constituent"}
        ),
        inj[["report_id", "UnNaturalInjuriousConstituent"]].rename(
            columns={"UnNaturalInjuriousConstituent": "constituent"}
        ),
    ]).dropna()
    inj_long["constituent"] = inj_long["constituent"].str.replace(
        r"\s*\(.*\)", "", regex=True
    ).str.strip()
    injurious = (
        inj_long.drop_duplicates()
        .groupby("report_id")["constituent"]
        .agg(lambda v: "; ".join(sorted(v)))
        .rename("injurious_constituents")
    )

    # -----------------------------------------------------
    # DRY-HOLE PROXY: well plugged within 48 hours of drilling
    # -----------------------------------------------------
    well_data = read_sdr(
        "WellData", ["WellReportTrackingNumber", "PluggedWithin48Hrs"]
    )
    plugged_48h = (
        well_data.drop_duplicates("report_id")
        .set_index("report_id")["PluggedWithin48Hrs"]
        .str.strip().eq("Yes")
        .rename("plugged_within_48h")
    )

    # -----------------------------------------------------
    # PER-REPORT TABLE
    # -----------------------------------------------------
    wells = (
        base.set_index("report_id")
        .join(depth)
        .join(level)
        .join(artesian.rename("artesian"))
        .join(test)
        .join(injurious)
        .join(plugged_48h)
        .reset_index()
    )
    wells["plugged_within_48h"] = (
        wells["plugged_within_48h"].astype("boolean").fillna(False)
    )
    wells["artesian"] = wells["artesian"].astype("boolean").fillna(False)
    wells["latitude"] = wells["latitude"].round(3)
    wells["longitude"] = wells["longitude"].round(3)
    wells["water_supply_use"] = wells["proposed_use"].isin(WATER_SUPPLY_USES)

    # A static level deeper than the hole is not interpretable.
    deeper = (
        wells["static_level_ft"].notna()
        & wells["total_depth_ft"].notna()
        & (wells["static_level_ft"] > wells["total_depth_ft"])
    )
    stats["levels_deeper_than_hole_dropped"] = int(deeper.sum())
    wells.loc[deeper, ["static_level_ft", "level_date", "level_method"]] = (
        np.nan
    )

    wells.to_csv(OUT / "well_subsurface.csv", index=False)
    stats["well_subsurface_rows"] = len(wells)
    for col in ["total_depth_ft", "static_level_ft", "yield_gpm",
                "injurious_constituents"]:
        stats[f"reports_with_{col}"] = int(wells[col].notna().sum())

    stats["water_supply_plugged_within_48h"] = int(
        (wells["water_supply_use"] & wells["plugged_within_48h"]).sum()
    )

    # -----------------------------------------------------
    # PLUGGING REPORTS: water-supply wells taken out of service
    # -----------------------------------------------------
    plugs = read_sdr(
        "PlugData",
        ["PluggingReportTrackingNumber", "County", "CoordDDLat",
         "CoordDDLong", "OriginalWellUse", "OriginalDrillDate",
         "PluggingDate", "WellReportTrackingNumber"],
    )
    plugs = plugs.rename(columns={"report_id": "well_report_id"})
    plugs["latitude"] = numeric(plugs["CoordDDLat"]).round(3)
    plugs["longitude"] = numeric(plugs["CoordDDLong"]).round(3)
    plugs = plugs[
        plugs["latitude"].between(25, 37)
        & plugs["longitude"].between(-107, -93)
    ]
    plugs["original_use"] = plugs["OriginalWellUse"].replace(
        {"Withdrawal of Water": "Water supply (unspecified)"}
    )
    plugs["water_supply_use"] = plugs["OriginalWellUse"].isin(
        WATER_SUPPLY_USES + ["Withdrawal of Water"]
    )
    drilled = pd.to_datetime(plugs["OriginalDrillDate"], errors="coerce")
    plugged = pd.to_datetime(plugs["PluggingDate"], errors="coerce")
    age = (plugged - drilled).dt.days / 365.25
    # Negative or implausible ages are recording errors, not well ages.
    plugs["age_at_plugging_years"] = age.where(age.between(0, 150)).round(1)
    plugs["plugging_year"] = plugged.dt.year
    plugs = plugs.rename(columns={
        "PluggingReportTrackingNumber": "plugging_report_id",
        "County": "county",
    })
    plug_out = plugs[[
        "plugging_report_id", "well_report_id", "latitude", "longitude",
        "county", "original_use", "water_supply_use", "plugging_year",
        "age_at_plugging_years",
    ]]
    plug_out.to_csv(OUT / "plugged_wells.csv", index=False)
    stats["plugging_reports_mapped"] = len(plug_out)
    stats["plugging_reports_water_supply"] = int(
        plug_out["water_supply_use"].sum()
    )

    # -----------------------------------------------------
    # COUNTY x YEAR STATIC WATER LEVELS (water-supply wells)
    # -----------------------------------------------------
    trend_src = wells[
        wells["water_supply_use"]
        & ~wells["artesian"]
        & wells["static_level_ft"].notna()
        & (wells["location_error"] == 0)
    ]
    county_levels = (
        trend_src.groupby(["county", "year"])
        .agg(
            reports=("static_level_ft", "size"),
            median_static_level_ft=("static_level_ft", "median"),
            p25_static_level_ft=("static_level_ft", lambda s: s.quantile(.25)),
            p75_static_level_ft=("static_level_ft", lambda s: s.quantile(.75)),
            median_total_depth_ft=("total_depth_ft", "median"),
        )
        .reset_index()
    )
    county_levels.to_csv(OUT / "county_water_levels.csv", index=False)
    stats["county_level_rows"] = len(county_levels)

    # -----------------------------------------------------
    # LITHOLOGY GRID
    # -----------------------------------------------------
    lith = read_sdr(
        "WellLithology",
        ["WellReportTrackingNumber", "TopDepth", "BottomDepth",
         "LithologyDescription"],
    )
    lith["top"] = numeric(lith["TopDepth"])
    lith["bottom"] = numeric(lith["BottomDepth"])
    lith = recover_embedded_ranges(lith)
    valid = (
        (lith["top"] >= 0)
        & (lith["bottom"] > lith["top"])
        & (lith["bottom"] <= MAX_DEPTH_FT)
    )
    stats["lithology_rows_invalid_depths"] = int((~valid).sum())
    lith = lith[valid]

    descriptions = lith["LithologyDescription"].dropna().unique()
    print(f"Classifying {len(descriptions):,} distinct lithology descriptions")
    class_map = {d: classify_lithology(d) for d in descriptions}
    lith["lithology_class"] = (
        lith["LithologyDescription"].map(class_map).fillna("Not described")
    )
    stats["lithology_class_feet"] = {
        k: round(float(v))
        for k, v in (lith["bottom"] - lith["top"])
        .groupby(lith["lithology_class"]).sum()
        .sort_values(ascending=False).items()
    }

    grid = base.set_index("report_id")[["grid_latitude", "grid_longitude"]]
    lith = lith.join(grid, on="report_id", how="inner")

    parts = []
    for order, (lo, hi, label) in enumerate(DEPTH_BANDS):
        overlap = (
            np.minimum(lith["bottom"], hi) - np.maximum(lith["top"], lo)
        ).clip(lower=0)
        mask = overlap > 0
        part = lith.loc[mask, [
            "report_id", "grid_latitude", "grid_longitude", "lithology_class"
        ]].copy()
        part["feet"] = overlap[mask]
        part["depth_band"] = label
        part["band_order"] = order
        parts.append(part)
    banded = pd.concat(parts, ignore_index=True)

    lith_grid = (
        banded.groupby(
            ["grid_latitude", "grid_longitude", "band_order", "depth_band",
             "lithology_class"],
            as_index=False,
        )
        .agg(feet=("feet", "sum"), reports=("report_id", "nunique"))
    )
    lith_grid["feet"] = lith_grid["feet"].round(1)
    lith_grid.to_csv(OUT / "lithology_grid.csv", index=False)
    stats["lithology_grid_rows"] = len(lith_grid)

    summary = {
        "built_at": datetime.now(timezone.utc).isoformat(),
        "sources": {
            "report_links": str(LINKS.relative_to(ROOT)),
            "sdr_directory": str(SDR.relative_to(ROOT)),
        },
        "thresholds": {
            "max_depth_ft": MAX_DEPTH_FT,
            "max_static_level_ft": MAX_LEVEL_FT,
            "max_yield_gpm": MAX_YIELD_GPM,
            "water_supply_uses": WATER_SUPPLY_USES,
            "coordinate_rounding_decimals": 3,
        },
        "stats": stats,
    }
    (OUT / "groundwater_summary.json").write_text(
        json.dumps(summary, indent=2)
    )
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
