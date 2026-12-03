"""SiteInputs: the facts the cost estimate needs, taken from results the
app already computed (site_report.collect, feasibility_page.compute and
buyer_checks.run_all). Nothing is recomputed or invented here: an unknown
fact stays None."""

from dataclasses import dataclass, field

from costs.config import ROOT, load_config

RECHARGE = "Edwards Aquifer Recharge Zone"


@dataclass
class SiteInputs:
    # tract
    acres: float | None = None
    acres_source: str | None = None        # "parcel" | "entered" | None
    inside_city: str | None = None
    # appraisal roll (None = not on the roll)
    improvement_value: float | None = None
    year_built: int | None = None
    # water
    water_utility: str | None = None
    well_reports: int = 0
    depth_range: tuple | None = None       # local (q25, q75) well depth
    level_ft: float | None = None          # local median depth to water
    column_q25_ft: float | None = None     # local thin-end water column
    state_depth_range: tuple | None = None
    # septic
    soils_checked: bool = False
    soils_very_limited: float | None = None
    edwards_recharge: bool = False
    # electric / access
    electric_providers: list = field(default_factory=list)
    electric_checked: bool = False
    road_checked: bool = False
    fronts_road: bool | None = None
    nearest_road_ft: float | None = None
    # flood
    flood_checked: bool = False
    flood_mapped: bool | None = None
    sfha_share: float | None = None
    # slopes
    steep_share_15: float | None = None    # None = slope data unavailable
    steep_share_30: float | None = None
    # best building spot (matching/homesite.py); None = slopes unavailable
    homesite_found: bool | None = None
    homesite_area_acres: float | None = None
    homesite_road_ft: float | None = None
    homesite_road_name: str | None = None
    flat_acres: float | None = None


def _ok(result):
    return isinstance(result, (dict, list)) and not (
        isinstance(result, dict) and result.get("error"))


def _very_limited(soils):
    """Share of the tract rated very limited, or None when the soil survey
    rated too little of the tract to tell (config/checks.yaml): then the
    septic line spans a basic to an engineered system."""
    if not soils:
        return None
    summary = soils.get("summary") or {}
    floor = load_config(ROOT / "config/checks.yaml")["septic"][
        "min_rated_share"]["value"]
    if 1 - summary.get("Not rated", 0.0) < floor:
        return None
    return summary.get("Very limited", 0.0)


def inputs_from_results(facts, R, checks=None):
    checks = checks or {}
    regulation = facts.get("regulation") or {}
    systems = (regulation.get("systems")
               or (R.get("utility") or {}).get("inside") or [])
    acres, source = None, None
    if R.get("parcel_acres"):
        record = R.get("parcel") or {}
        # "parcel": the appraisal roll's legal acreage; "map": the parcel
        # map's own area; "outline": the area of the mapped outline.
        acres, source = float(R["parcel_acres"]), (
            "outline" if not record.get("acres") else
            "parcel" if record.get("acres_source") == "legal" else "map")
    elif (R.get("inputs") or {}).get("acres"):
        acres, source = float(R["inputs"]["acres"]), "entered"
    soils = R.get("soils")
    flood = R.get("flood")
    terrain = R.get("terrain")
    road = checks.get("road")
    electric = checks.get("electric")
    city = checks.get("city")
    parcel = R.get("parcel") or {}
    return SiteInputs(
        acres=acres, acres_source=source,
        improvement_value=parcel.get("improvement_value"),
        year_built=parcel.get("year_built"),
        inside_city=(city or {}).get("inside_city") if _ok(city) else None,
        water_utility=systems[0] if systems else None,
        well_reports=int(facts.get("depth_reports") or 0),
        depth_range=facts.get("depth_range"),
        level_ft=facts.get("level_ft"),
        column_q25_ft=facts.get("column_q25_ft"),
        state_depth_range=facts.get("state_depth_range"),
        soils_checked=bool(soils),
        soils_very_limited=_very_limited(soils),
        edwards_recharge=bool((R.get("edwards_shares") or {}).get(RECHARGE)),
        electric_providers=[p.get("name") for p in electric]
        if isinstance(electric, list) else [],
        electric_checked=isinstance(electric, list),
        road_checked=_ok(road),
        fronts_road=road.get("fronts_road") if _ok(road) else None,
        nearest_road_ft=(road["nearest_m"] * 3.281
                         if _ok(road) and road.get("nearest_m") is not None
                         else None),
        flood_checked=bool(flood) and not flood.get("error"),
        flood_mapped=flood.get("mapped") if flood and not flood.get(
            "error") else None,
        sfha_share=flood.get("sfha_share") if flood and not flood.get(
            "error") else None,
        steep_share_15=((terrain or {}).get("steep_share") or {}).get(15)
        if terrain else None,
        steep_share_30=((terrain or {}).get("steep_share") or {}).get(30)
        if terrain else None,
        homesite_found=(R.get("homesite") or {}).get("found"),
        homesite_area_acres=(R.get("homesite") or {}).get("area_acres"),
        homesite_road_ft=(R.get("homesite") or {}).get("road_distance_ft"),
        homesite_road_name=(R.get("homesite") or {}).get("road_name"),
        flat_acres=(R.get("homesite") or {}).get("flat_acres"),
    )
