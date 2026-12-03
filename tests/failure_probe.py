"""Fault-injection probe shared by the live sweep (test_failure_visibility)
and the results-table script.

`probe(wells, faults)` evaluates the Burnet raw-land test tract with ONE live
service misbehaving and returns everything a buyer can see. `violations()`
says which surface (card, tile, cost line, ...) showed a reassuring or
unlabeled result. Violations start with "R:" (reassuring: a buyer could read
it as fine) or "W:" (not reassuring, but not the required plain wording).

Run `python tests/failure_probe.py` to print the host x mode table.
"""

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT / "src", ROOT / "src/visualization", ROOT / "tests"):
    sys.path.insert(0, str(p))

import faults  # noqa: E402

LAT, LON = 30.76, -98.27  # raw-land parcel near Burnet (53 acres)

Q_LAND = "Flood, slopes, pipelines?"
Q_SEPTIC = "Will it take a septic system?"
Q_MINERALS = "Oil, gas and mineral rights?"
Q_ROAD = "Is there road access?"
Q_CITY = "City rules and property taxes?"
Q_NATURE = "Wildfire and protected species?"
Q_POWER = "Power and internet?"
Q_LOTS = "How many homesites could it hold?"

ARC = "services.arcgis.com"
# Each service: the faults that cut it off, and what must visibly depend on
# it. cards: questions whose card must read "Couldn't check"; tiles: labels
# that must read "Not checked"; failed: names failed_lookups must list;
# cost: cost line keys that must be Low confidence; fields: key_fields
# columns that must say "not checked"; todo: a word a checklist item must
# keep (so the buyer is still told to check it).
SERVICES = {
    "fema": dict(land=True, cut=[("hazards.fema.gov", None)], cards=[Q_LAND],
                 tiles=["Flood"], failed=["flood"], cost=["flood"],
                 fields=["floodplain_share"], todo="floodplain"),
    "nrcs": dict(cut=[("sdmdataaccess.sc.egov.usda.gov", None)],
                 cards=[Q_SEPTIC], tiles=["Septic"], failed=["soils"],
                 cost=["septic"], fields=["septic_soils_very_limited"],
                 todo="septic"),
    "rrc": dict(land=True, cut=[("gis.rrc.texas.gov", None)],
                cards=[Q_LAND, Q_MINERALS], tiles=["Oil & gas"],
                failed=["pipelines", "oil_gas"], cost=[],
                fields=[], todo="title search"),
    "3dep": dict(land=True, cut=[("elevation.nationalmap.gov", None)], cards=[Q_LAND],
                 tiles=[], failed=["slopes"], cost=["slopes"], fields=[],
                 todo=None),
    "txdot_roads": dict(cut=[(ARC, "/KTcxiTD9dsQw4r7Z/arcgis/rest/services/"
                                   "TxDOT_Roadways")],
                        cards=[Q_ROAD], tiles=["Road access",
                                               "Lots on the road"],
                        failed=["road"], cost=["driveway"],
                        fields=["road_access"], todo="legal access"),
    "txdot_cities": dict(cut=[(ARC, "/KTcxiTD9dsQw4r7Z/arcgis/rest/services/"
                                    "TxDOT_City_Boundaries")],
                         cards=[Q_CITY], tiles=[], failed=["city"], cost=[],
                         fields=[], todo=None),
    "habitat": dict(cut=[(ARC, "/QVENGdaPbd4LUkLV/")], cards=[Q_NATURE],
                    tiles=[], failed=["habitat"], cost=[], fields=[],
                    todo=None),
    "wildfire": dict(cut=[("imagery.geoplatform.gov", None)],
                     cards=[Q_NATURE], tiles=[], failed=["wildfire"],
                     cost=[], fields=[], todo=None),
    "puc": dict(cut=[("services6.arcgis.com", None)], cards=[Q_POWER],
                tiles=[], failed=["electric"], cost=[], fields=[],
                todo=None),
    "parcel": dict(land=True, cut=[("feature.geographic.texas.gov", None)],
                   cards=[Q_LAND, Q_SEPTIC, Q_LOTS],
                   tiles=["Flood", "Septic", "Appraisal district value",
                          "Homesites", "Lots on the road"],
                   failed=["parcel"], cost=["flood", "septic", "slopes"],
                   fields=["floodplain_share",
                           "septic_soils_very_limited"], todo=None),
}


def _quiet_road_state():
    """Keep the road-layer completeness state out of the real data folder
    (an injected empty count must not poison it)."""
    from matching import land_context as lc
    real = Path(lc.ROAD_LAYER_STATE)
    tmp = Path(tempfile.mkdtemp()) / "road_layer.json"
    if real.exists():
        tmp.write_text(real.read_text())
    original = lc.road_layer_ok
    lc.road_layer_ok = lambda count, state_path=tmp: original(count,
                                                               state_path)
    lc._road_layer.update(checked=0.0, count=None, ok=True)
    from matching import service_guard
    service_guard._layer_ok.clear()
    return lc, original


def probe(wells, fault_list=(), lat=LAT, lon=LON):
    import pdf_report
    import land_check as lcheck
    import plan as plans
    import streamlit as st

    st.cache_data.clear()
    lc, original = _quiet_road_state()
    out = {"error": None}
    try:
        with faults.inject(*fault_list) as active:
            facts, R, N, answers, items = lcheck.evaluate_site(
                wells, lat, lon)
            out["hits"] = [f.hits for f in active]
    except Exception as exc:  # the sweep reports it as a violation
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
    finally:
        lc.road_layer_ok = original
        lc._road_layer.update(checked=0.0, count=None, ok=True)
    out["by_q"] = {a["question"]: a for a in answers}
    out["items"] = items
    out["failed"] = lcheck.failed_lookups(R, facts)
    out["R"], out["facts"], out["answers"] = R, facts, answers
    out["tiles"], out["verdicts"], out["fields"] = {}, {}, {}
    out["payload"], out["pdf_text"] = {}, []
    for plan in plans.PLANS:
        v = lcheck.verdict(answers, facts, R, R.get("checks") or {}, plan)
        out["verdicts"][plan] = v
        out["tiles"][plan] = lcheck.key_stats(facts, R, v)
        out["fields"][plan] = lcheck.key_fields(facts, R, answers, plan)
        out["payload"][plan] = lcheck.report_payload(
            facts, R, answers, items, "test", plan=plan)
        fig = lcheck.price_figures(R, v, 450_000)
        out.setdefault("price_tiles", {})[plan] = (
            lcheck.price_tiles(fig, R, plan) if fig else [])
    # PDF: the words it prints come from these paragraphs.
    texts, real_p = [], pdf_report._p
    pdf_report._p = lambda text, style: (texts.append(text),
                                         real_p(text, style))[1]
    try:
        out["pdf_bytes"] = len(pdf_report.build_pdf(
            out["payload"][plans.DEFAULT_PLAN]))
    except Exception as exc:
        out["pdf_error"] = f"{type(exc).__name__}: {exc}"
    finally:
        pdf_report._p = real_p
    out["pdf_text"] = texts
    import html as htmllib
    out["html"] = htmllib.unescape(lcheck.buyer_report_html(
        facts, R, answers, items, "test"))
    return out


def _status_word(a):
    import land_check as lcheck
    fn = getattr(lcheck, "display_status", None)
    return fn(a) if fn else a["status"]


def violations(obs, spec):
    """What a buyer could misread, as "R: ..." / "W: ..." strings."""
    bad = []
    if obs["error"]:
        return [f"R: exception {obs['error']}"]
    by_q = obs["by_q"]
    for q in spec["cards"]:
        a = by_q.get(q)
        if a is None:
            bad.append(f"R: card missing: {q}")
            continue
        if a["status"] in ("good", "info"):
            bad.append(f"R: card '{q}' reads {a['status']}: "
                       f"{a['headline']}")
        elif a["status"] == "unknown" or a.get("failed"):
            if not a.get("failed"):
                bad.append(f"W: card '{q}' is 'Not enough data' (no failed "
                           "flag)")
            elif not a["headline"].startswith("Couldn't"):
                bad.append(f"W: card '{q}' headline: {a['headline']}")
        elif not a.get("failed"):
            bad.append(f"W: card '{q}' ({a['status']}) not flagged failed")
    for plan, v in obs["verdicts"].items():
        rating, text = v["rating"]
        if rating == "good":
            bad.append(f"R: verdict ({plan}) reads good")
        if "couldn't run" not in text:
            bad.append(f"W: verdict ({plan}) doesn't say checks couldn't "
                       f"run: {text}")
    missing = [n for n in spec["failed"] if n not in obs["failed"]]
    if missing:
        bad.append(f"R: failed_lookups missing {missing}")
    for plan, tiles in obs["tiles"].items():
        for label, value, note in tiles:
            if label in spec["tiles"] and value != "Not checked":
                bad.append(f"R: tile '{label}' ({plan}) = {value!r} "
                           f"({note})")
    cost = obs["verdicts"]["build"]["cost"]
    for item in cost["items"] + cost["annual"]:
        if item.high <= 0:
            bad.append(f"R: cost line {item.key} is $0")
    keyed = {i.key: i for i in cost["items"]}
    for key in spec["cost"]:
        i = keyed.get(key)
        if i is None:
            bad.append(f"R: cost line '{key}' missing (not priced, no "
                       "note)")
        elif i.confidence != "Low":
            bad.append(f"R: cost line '{key}' confidence {i.confidence}")
    if cost["confidence"] != "Low" and spec["cost"]:
        bad.append(f"R: cost confidence {cost['confidence']}")
    if spec["todo"] and not any(spec["todo"] in t.lower()
                                for t, _, _ in obs["items"]):
        bad.append(f"R: checklist lost '{spec['todo']}' item")
    row = obs["fields"]["build"]
    for col in spec["fields"]:
        if str(row.get(col)).lower() != "not checked":
            bad.append(f"R: key_fields {col} = {row.get(col)!r}")
    for q in spec["cards"]:
        a = by_q.get(q)
        if a and a["status"] == "unknown":
            label = [k for k, t in __import__("verdict").TOPIC.items()
                     if k == q]
            col = "status_" + __import__("verdict").TOPIC[label[0]].lower(
                ).replace(" & ", "_").replace(" ", "_")
            if row.get(col) in ("good", "info"):
                bad.append(f"R: key_fields {col} = {row.get(col)}")
    pay = obs["payload"]["build"]
    if "couldn't run" not in pay["verdict"]["rating"][1]:
        bad.append("W: report payload verdict lacks the warning")
    for q in spec["cards"]:
        a = by_q.get(q)
        if a and a["status"] == "unknown" and "Couldn't" not in (
                obs["html"]):
            bad.append("W: HTML report lacks 'Couldn't check'")
            break
    if spec.get("land"):
        for plan, tiles in obs["price_tiles"].items():
            for label, value, note in tiles:
                if label == "Price per buildable acre" and \
                        "couldn't be checked" not in note:
                    bad.append(f"R: price tile '{label}' ({plan}) says the "
                               f"tract is buildable: {note}")
    if obs.get("pdf_error"):
        bad.append(f"R: PDF failed: {obs['pdf_error']}")
    elif spec["cards"] and not any("COULDN'T CHECK" in t
                                   for t in obs["pdf_text"]):
        bad.append("W: PDF text lacks COULDN'T CHECK")
    if obs["html"].count("🟢") and any(
            by_q[q]["status"] == "good" for q in spec["cards"]
            if q in by_q):
        bad.append("R: HTML report shows a green card for a failed lookup")
    return bad


def run_case(wells, name, mode):
    spec = SERVICES[name]
    host_faults = [faults.Fault(h, mode, p) for h, p in spec["cut"]]
    host_faults += [faults.Fault(h, m, None) for h, m in spec.get("also", [])]
    obs = probe(wells, host_faults)
    bad = violations(obs, spec)
    if not obs["error"] and not any(obs.get("hits", [])[:len(spec["cut"])]):
        bad.append("W: fault never reached (host not queried)")
    return bad


if __name__ == "__main__":
    import groundwater_page as gw
    wells = gw.load_wells()
    only = sys.argv[1:] or list(SERVICES)
    modes = ["timeout", "refused", "http500", "arcgis_error",
             "maintenance", "garbage", "empty"]
    table = {}
    for name in only:
        for mode in modes:
            try:
                table[f"{name}|{mode}"] = run_case(wells, name, mode)
            except Exception as exc:
                table[f"{name}|{mode}"] = [f"R: harness crash {exc!r}"]
            print(name, mode, table[f"{name}|{mode}"] or "ok", flush=True)
    Path(ROOT / "tests/.fault_table.json").write_text(
        json.dumps(table, indent=1))
