"""The registry: every source the pipeline keeps fresh, in one place.

Tier 1 = the core water data the Land check is built on. Each entry lists
how to tell the upstream changed (probe), the scripts to run, what to check
afterwards, which published files a build replaces (protect), and which
sources must be built first (needs).

Paths are relative to the repo root. "stage" steps are builds: they run in
a staging copy and are published only if the checks pass.
"""

from pathlib import Path

from . import probes
from .checks import (county_site_check, csv_check, file_check,
                     json_check)
from .core import Source, Step

WELLS_LAYER = ("https://services2.twdb.texas.gov/server/rest/services/"
               "Public/WellReports/FeatureServer/0")
BULK = "https://www.twdb.texas.gov/groundwater/data"
ING, VIZ = "src/ingestion", "src/visualization"
SITE = "src/site"


def wells_pull_check(root, prev):
    """The newest raw pull is complete and not smaller than the last one."""
    import sys
    sys.path.insert(0, str(Path(root) / "src"))
    from twdb_raw import latest_complete_wells_jsonl
    try:
        path = latest_complete_wells_jsonl(Path(root) / "data/raw")
    except FileNotFoundError as exc:
        return [str(exc)], {}
    import json
    manifest = json.loads(path.with_suffix(".manifest.json").read_text())
    n = manifest["downloaded_records"]
    errors = []
    if n < 600_000:
        errors.append(f"only {n:,} driller reports")
    before = prev.get("driller_reports")
    if before and n < before * 0.98:
        errors.append(f"driller reports fell from {before:,} to {n:,}")
    return errors, {"driller_reports": n}


SOURCES = [
    Source(
        id="twdb_reports", name="TWDB driller reports (map layer)", tier=1,
        max_age_days=7, probe=lambda: probes.arcgis_layer(
            WELLS_LAYER, id_field="ObjectId"),
        steps=[Step([f"{ING}/ingest_twdb_wells.py", "--limit", "0"],
                    timeout_s=2 * 3600, label="download driller reports"),
               Step([f"{ING}/prune_raw_wells.py", "--keep", "2"], retries=0,
                    label="prune old pulls")],
        checks=[wells_pull_check],
        note="Full re-pull (about 5 min). Edits to existing reports are "
             "caught by the weekly maximum age."),
    Source(
        id="twdb_sdr", name="TWDB driller report tables (bulk)", tier=1,
        max_age_days=7, probe=lambda: probes.http_head(
            f"{BULK}/SDRDownload.zip"),
        steps=[Step([f"{ING}/fetch_twdb_bulk.py", "sdr"],
                    label="download SDR tables")],
        checks=[file_check("SDRDownload/SDRDownload/WellData.txt",
                           150_000_000)]),
    Source(
        id="twdb_gwdb", name="TWDB Groundwater Database (bulk)", tier=1,
        max_age_days=7, probe=lambda: probes.http_head(
            f"{BULK}/GWDBDownload.zip"),
        steps=[Step([f"{ING}/fetch_twdb_bulk.py", "gwdb"],
                    label="download GWDB")],
        checks=[file_check(
            "data/raw/external/twdb_gwdb/extracted/GWDBDownload/WellMain.txt",
            30_000_000)]),
    Source(
        id="boundaries", name="District, aquifer and utility boundaries",
        tier=1, max_age_days=45,
        probe=lambda: {
            "gcd": probes.arcgis_layer(
                "https://services.twdb.texas.gov/arcgis/rest/services/Base/"
                "BaseLayerQueryService/MapServer/5"),
            "ccn": probes.arcgis_layer(
                "https://services6.arcgis.com/N6Lzvtb46cpxThhu/arcgis/rest/"
                "services/Water_CCN_Service_Areas/FeatureServer/210")},
        steps=[Step([f"{ING}/fetch_boundary_layers.py"], retries=1,
                    label="download boundary layers")],
        checks=[file_check("data/raw/external/twdb_gcd/"
                           "twdb_gcd_boundaries.geojson", 1_000_000),
                file_check("data/raw/external/puc_water_ccn/"
                           "puc_water_ccn_service_areas.geojson",
                           10_000_000)]),
    Source(
        id="well_links", name="Report-to-business links and activity grid",
        tier=1, max_age_days=14, needs=["twdb_reports", "twdb_sdr"],
        steps=[Step([f"{VIZ}/build_spatial_business_links.py"],
                    where="stage", retries=0, label="link reports"),
               Step([f"{VIZ}/build_spatial_activity.py"], where="stage",
                    retries=0, label="activity grid")],
        protect=["data/processed/map/business",
                 "data/processed/map/spatial_activity_grid.csv",
                 "data/processed/map/spatial_activity_summary.json"],
        checks=[csv_check("data/processed/map/business/"
                          "report_business_links.csv", 600_000),
                csv_check("data/processed/map/spatial_activity_grid.csv",
                          500)]),
    Source(
        id="groundwater_profile",
        name="Well depth, yield and lithology by report", tier=1,
        max_age_days=14, needs=["well_links", "twdb_sdr"],
        steps=[Step([f"{VIZ}/build_groundwater_profile.py"], where="stage",
                    retries=0, label="build groundwater profile")],
        protect=["data/processed/groundwater"],
        checks=[csv_check("data/processed/groundwater/well_subsurface.csv",
                          500_000),
                csv_check("data/processed/groundwater/plugged_wells.csv",
                          10_000),
                csv_check("data/processed/groundwater/lithology_grid.csv",
                          1_000),
                csv_check("data/processed/groundwater/"
                          "county_water_levels.csv", 500),
                json_check("data/processed/groundwater/"
                           "groundwater_summary.json")]),
    Source(
        id="water_context",
        name="Water quality, levels, wells and boundaries", tier=1,
        max_age_days=14,
        needs=["groundwater_profile", "twdb_gwdb", "boundaries"],
        steps=[Step([f"{ING}/fetch_edwards_zones.py"], where="stage",
                    label="Edwards zones"),
               Step([f"{ING}/fetch_water_service_areas.py"], where="stage",
                    label="public water systems"),
               Step([f"{VIZ}/build_water_context.py"], where="stage",
                    retries=0, label="build water context")],
        protect=["data/processed/water_context"],
        checks=[csv_check("data/processed/water_context/gwdb_wells.csv",
                          100_000),
                csv_check("data/processed/water_context/gwdb_quality.csv",
                          50_000),
                csv_check("data/processed/water_context/gwdb_levels.csv",
                          50_000),
                csv_check("data/processed/water_context/"
                          "gwdb_level_change.csv", 500),
                csv_check("data/processed/water_context/"
                          "domestic_growth_grid.csv", 100),
                csv_check("data/processed/water_context/gcd_directory.csv",
                          50),
                json_check("data/processed/water_context/"
                           "water_context_summary.json")]),
    Source(
        id="county_site",
        name="County guide pages (facts and static HTML)", tier=1,
        max_age_days=14,
        needs=["groundwater_profile", "water_context"],
        steps=[Step([f"{SITE}/build_county_facts.py"], where="stage",
                    retries=0, label="build county facts"),
               Step([f"{SITE}/build_site.py"], where="stage", retries=0,
                    label="render county pages")],
        protect=["data/processed/site"],
        checks=[county_site_check()],
        note="Deploying the HTML is separate: publish "
             "data/processed/site/public. Rules data (gcd_rules, ossf) is "
             "curated by hand, so a change there needs --force."),
]

BY_ID = {s.id: s for s in SOURCES}
