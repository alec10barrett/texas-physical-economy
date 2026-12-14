"""Batch mode and side-by-side comparison for investors and brokers.

Upload a CSV of addresses or coordinates; every row runs the same Land
check as the main page (land_check.evaluate_site), and the results come
back as a CSV of key fields plus an optional ZIP of PDF reports. Pick 2-5
results to compare side by side.

Before the run, every row is checked (preview()): rows outside Texas or
that can't be read are listed with the reason and skipped.
"""

import hashlib
import io
import re
import zipfile

import numpy as np
import pandas as pd
import streamlit as st
from matplotlib.path import Path as MplPath

from matching.parcel_index import (available_counties, find_parcel,
                                   normalize_id)

import feasibility_page as fzp
import asking_price
import features
import groundwater_page as gw
import land_check
import pdf_report
import usage

MAX_ROWS = 25
TEMPLATE = ("label,address,lat,lon,parcel_id,county,acres,asking_price\n"
            "Tract A,\"1200 County Road 140, Burnet, TX\",,,,,,450000\n"
            "Tract B,,30.6624,-97.7604,,,,\n"
            "Tract C,,,,849736.000,Anderson,,\n")

# Row checks shown before a run.
READY, OUTSIDE, UNREADABLE = "Ready", "Outside Texas", "Can't read"

# A simplified Texas border (lon, lat), clockwise from the northwest corner
# of the Panhandle. Accurate to a few miles; the Gulf side is pushed
# offshore. Every Texas Water Development Board well record falls inside
# it once the margin below is allowed (checked in tests/test_batch_page.py).
TEXAS_OUTLINE = [
    # Panhandle, then the Red River
    (-103.045, 36.50), (-100.00, 36.50), (-100.00, 34.58), (-99.85, 34.58),
    (-99.60, 34.40), (-99.40, 34.45), (-99.20, 34.36), (-99.00, 34.22),
    (-98.80, 34.17), (-98.10, 34.15), (-97.95, 33.95), (-97.70, 34.00),
    (-97.45, 33.90), (-97.20, 33.92), (-96.95, 33.95), (-96.60, 33.91),
    (-96.00, 33.88), (-95.55, 33.95), (-95.15, 33.97), (-94.43, 33.66),
    # Arkansas and Louisiana line, then the Sabine River
    (-94.04, 33.55), (-94.04, 32.00), (-93.95, 31.95), (-93.80, 31.72),
    (-93.73, 31.52), (-93.60, 31.25), (-93.52, 31.18), (-93.53, 31.00),
    (-93.56, 30.50), (-93.72, 30.06), (-93.84, 29.69),
    # Gulf coast, offshore
    (-93.80, 29.20), (-94.60, 28.80), (-96.00, 27.90), (-96.80, 27.00),
    (-96.90, 25.95),
    # Rio Grande
    (-97.15, 25.95), (-97.50, 25.86), (-97.95, 26.02), (-98.20, 26.03),
    (-98.60, 26.18), (-98.80, 26.28), (-99.00, 26.33), (-99.12, 26.42),
    (-99.20, 26.60), (-99.30, 26.80), (-99.45, 27.00), (-99.50, 27.30),
    (-99.55, 27.55), (-99.85, 27.75), (-100.10, 28.12), (-100.35, 28.38),
    (-100.55, 28.72), (-100.80, 29.10), (-100.95, 29.28), (-101.10, 29.42),
    (-101.30, 29.50), (-101.40, 29.62), (-101.60, 29.74), (-101.80, 29.74),
    (-102.10, 29.76), (-102.40, 29.74), (-102.95, 29.18), (-103.30, 28.98),
    (-103.78, 29.22), (-104.00, 29.30), (-104.20, 29.36), (-104.40, 29.50),
    (-104.55, 29.65), (-104.72, 29.90), (-104.82, 30.15), (-104.98, 30.63),
    (-105.40, 30.85), (-105.80, 31.15), (-106.20, 31.45), (-106.53, 31.76),
    (-106.62, 31.82), (-106.68, 31.90), (-106.64, 32.00),
    # New Mexico line
    (-103.065, 32.00),
]
_OUTLINE = MplPath(np.array(TEXAS_OUTLINE))
# Points this close to the simplified border (in degrees, ~3-4 miles) count
# as Texas, so tracts right on the Red River or Rio Grande aren't turned
# away; the full check works out the details.
MARGIN_DEG = 0.05

_STATES = {
    "AL": "alabama", "AK": "alaska", "AZ": "arizona", "AR": "arkansas",
    "CA": "california", "CO": "colorado", "CT": "connecticut",
    "DE": "delaware", "FL": "florida", "GA": "georgia", "HI": "hawaii",
    "ID": "idaho", "IL": "illinois", "IN": "indiana", "IA": "iowa",
    "KS": "kansas", "KY": "kentucky", "LA": "louisiana", "ME": "maine",
    "MD": "maryland", "MA": "massachusetts", "MI": "michigan",
    "MN": "minnesota", "MS": "mississippi", "MO": "missouri",
    "MT": "montana", "NE": "nebraska", "NV": "nevada",
    "NH": "new hampshire", "NJ": "new jersey", "NM": "new mexico",
    "NY": "new york", "NC": "north carolina", "ND": "north dakota",
    "OH": "ohio", "OK": "oklahoma", "OR": "oregon", "PA": "pennsylvania",
    "RI": "rhode island", "SC": "south carolina", "SD": "south dakota",
    "TN": "tennessee", "UT": "utah", "VT": "vermont", "VA": "virginia",
    "WA": "washington", "WV": "west virginia", "WI": "wisconsin",
    "WY": "wyoming", "DC": "district of columbia",
}
# ", OK", ", Oklahoma 74103", ", NM 88220, USA" at the end of an address.
_OTHER_STATE = re.compile(
    r",\s*(" + "|".join(list(_STATES) + list(_STATES.values()))
    + r")\.?(\s+\d{5}(-\d{4})?)?(\s*,\s*(usa?|united states))?\s*$",
    re.IGNORECASE)
_ZIP = re.compile(r"\b(\d{5})(-\d{4})?(\s*,\s*(usa?|united states))?\s*$",
                  re.IGNORECASE)


def in_texas(lat, lon):
    """True if the point is inside (or within a few miles of) Texas."""
    if not (np.isfinite(lat) and np.isfinite(lon)):
        return False
    if not gw._in_texas(lat, lon):
        return False
    return any(_OUTLINE.contains_point((lon + dx, lat + dy))
               for dx in (0, -MARGIN_DEG, MARGIN_DEG)
               for dy in (0, -MARGIN_DEG, MARGIN_DEG))


def _texas_zip(zip_code):
    """Texas ZIP codes are 75001-79999 and 885xx (El Paso)."""
    return "75001" <= zip_code <= "79999" or zip_code.startswith("885")


def address_problem(address):
    """(status, reason) if the address text itself says it isn't in Texas,
    else None. No network."""
    other = _OTHER_STATE.search(address)
    if other:
        name = other.group(1)
        state = (_STATES.get(name.upper()) or name).title()
        return OUTSIDE, f"The address is in {state}."
    zip_match = _ZIP.search(address)
    if zip_match and not _texas_zip(zip_match.group(1)):
        return OUTSIDE, (f"ZIP code {zip_match.group(1)} isn't a Texas "
                         "ZIP code.")
    return None


def _blank(value):
    if value is None:
        return True
    text = str(value).strip()
    return text == "" or text.lower() == "nan"


def _number(value):
    try:
        number = float(str(value).strip().replace("−", "-"))
    except ValueError:
        return None
    return number if np.isfinite(number) else None


def _columns(df):
    cols = {c.lower().strip(): c for c in df.columns}
    pick = (lambda *names: next((cols[n] for n in names if n in cols), None))
    return {"label": pick("label", "name", "id"),
            "address": pick("address", "site address", "street"),
            "lat": pick("lat", "latitude"),
            "lon": pick("lon", "lng", "long", "longitude"),
            "acres": pick("acres", "acreage"),
            "parcel_id": pick("parcel_id", "parcel", "prop_id", "apn",
                              "parcel id"),
            "county": pick("county"),
            "price": pick("asking_price", "asking price", "price",
                          "list_price", "list price", "asking")}


def _get(row, cols, name):
    return row.get(cols[name]) if cols.get(name) else None


def check_row(row, cols):
    """(status, reason) for one input row, before anything is run.

    Coordinates and parcel IDs are checked fully here without any network
    call. Addresses are only checked for an obvious other state or a
    non-Texas ZIP code; the address lookup itself happens during the run.
    """
    lat, lon = _get(row, cols, "lat"), _get(row, cols, "lon")
    if not _blank(lat) or not _blank(lon):
        if _blank(lat) or _blank(lon):
            return UNREADABLE, ("Has a latitude but no longitude."
                                if _blank(lon) else
                                "Has a longitude but no latitude.")
        lat_n, lon_n = _number(lat), _number(lon)
        if lat_n is None or lon_n is None:
            bad = lat if lat_n is None else lon
            which = "latitude" if lat_n is None else "longitude"
            return UNREADABLE, (f"The {which} \"{str(bad).strip()[:30]}\" "
                                "isn't a number.")
        if in_texas(lat_n, lon_n):
            return READY, ""
        if in_texas(lon_n, lat_n):
            return UNREADABLE, ("Latitude and longitude look swapped. In "
                                "Texas, latitude is about 26 to 36 and "
                                "longitude about -94 to -107.")
        if in_texas(lat_n, -lon_n):
            return UNREADABLE, ("The longitude needs a minus sign (Texas "
                                "longitudes are about -94 to -107).")
        return OUTSIDE, f"{lat_n:.4f}, {lon_n:.4f} is not in Texas."
    parcel_id = _get(row, cols, "parcel_id")
    if not _blank(parcel_id):
        county = _get(row, cols, "county")
        if _blank(county):
            return UNREADABLE, "Has a parcel ID but no county."
        name = str(county).strip().title()
        try:
            found = find_parcel(str(county), str(parcel_id))
        except LookupError:
            return UNREADABLE, (f"We can't look up parcel IDs in {name} "
                                "County yet. Use the address or "
                                "coordinates.")
        if not found:
            return UNREADABLE, (f"Parcel {normalize_id(parcel_id)} wasn't "
                                f"found in {name} County.")
        return READY, ""
    address = _get(row, cols, "address")
    if _blank(address):
        return UNREADABLE, "No address, coordinates or parcel ID."
    problem = address_problem(str(address))
    if problem:
        return problem
    return READY, "The address is looked up when the check runs."


def _label(row, cols, i):
    value = _get(row, cols, "label")
    return f"Row {i + 1}" if _blank(value) else str(value).strip()


def _given(row, cols):
    lat, lon = _get(row, cols, "lat"), _get(row, cols, "lon")
    if not _blank(lat) or not _blank(lon):
        return ", ".join("" if _blank(v) else str(v).strip()
                         for v in (lat, lon))
    parcel_id = _get(row, cols, "parcel_id")
    if not _blank(parcel_id):
        county = _get(row, cols, "county")
        return f"Parcel {str(parcel_id).strip()}" + (
            "" if _blank(county) else f", {str(county).strip()} County")
    address = _get(row, cols, "address")
    return "" if _blank(address) else str(address).strip()


def preview(df):
    """One row per input row (up to MAX_ROWS): what was given and whether
    it will be checked."""
    cols = _columns(df)
    rows = []
    for i, (_, row) in enumerate(df.head(MAX_ROWS).iterrows()):
        status, reason = check_row(row, cols)
        rows.append({"row": i + 1, "label": _label(row, cols, i),
                     "location given": _given(row, cols), "status": status,
                     "note": reason})
    return pd.DataFrame(rows)


def _matched_state(match):
    """'TX' from a Census match like '1200 CR 140, BURNET, TX, 78611'."""
    found = re.search(r",\s*([A-Z]{2}),\s*\d{5}", match or "")
    return found.group(1) if found else None


def locate(row, cols):
    """(lat, lon, label) for one input row, or raises ValueError."""
    status, reason = check_row(row, cols)
    if status != READY:
        raise ValueError(reason)
    lat, lon = _get(row, cols, "lat"), _get(row, cols, "lon")
    if not _blank(lat) and not _blank(lon):
        lat, lon = _number(lat), _number(lon)
        return lat, lon, f"{lat:.4f}, {lon:.4f}"
    parcel_id = _get(row, cols, "parcel_id")
    if not _blank(parcel_id):
        county = _get(row, cols, "county")
        found = find_parcel(str(county), str(parcel_id))
        return found[0], found[1], (f"Parcel {normalize_id(parcel_id)}, "
                                    f"{str(county).strip().title()} County")
    address = str(_get(row, cols, "address")).strip()
    query = address if re.search(r"\b(tx|texas)\b", address, re.I) \
        else address + ", TX"
    result = gw.geocode_address(query)
    if result is None:
        raise ValueError("The address wasn't found. Check the spelling, or "
                         "use coordinates.")
    state = _matched_state(result[2])
    if (state and state != "TX") or not in_texas(result[0], result[1]):
        raise ValueError("The address matched a place outside Texas.")
    lat, lon = result[0], result[1]
    inside = gw.parcel_for_address(lat, lon, result[2], timeout=15)
    if inside:
        lat, lon = inside
    return lat, lon, result[2].title().replace(", Tx,", ", TX")


def results_frame():
    """The saved results so far, in the order of the uploaded file."""
    saved = st.session_state.get("bc_rows") or {}
    if not saved:
        return None
    frame = pd.DataFrame([saved[n] for n in sorted(saved)])
    if "error" not in frame:
        frame["error"] = None
    return frame


def _remaining():
    """Row numbers queued in the last run that never finished."""
    saved = st.session_state.get("bc_rows") or {}
    return [n for n in st.session_state.get("bc_planned") or []
            if n not in saved]


def run_batch(df, make_pdfs, progress, checks, only=None, on_row=None,
              radius=None, plan=None):
    """Run the Land check on the rows marked Ready in `checks` (the
    preview() table), or just the row numbers in `only`.

    Each row is saved to st.session_state["bc_rows"] (its PDF to
    "bc_pdf_files") as soon as it finishes, so if the run is stopped part
    way (the visitor clicks something, the connection drops, a later row
    crashes) the finished rows are kept. Skipped rows are saved with the
    reason they were skipped in the error column. radius: well search
    radius in miles, the same for every row (default: the Land check
    default)."""
    radius = radius or gw.DEFAULT_RADIUS_MI
    plan = plan or land_check.plans.DEFAULT_PLAN
    saved = st.session_state.setdefault("bc_rows", {})
    pdfs = st.session_state.setdefault("bc_pdf_files", {})
    cols = _columns(df)
    todo = [i + 1 for i in range(len(checks))
            if checks.iloc[i]["status"] == READY
            and (only is None or i + 1 in only)]
    wells = gw.load_wells() if todo else None
    done = 0
    for i, (_, row) in enumerate(df.head(MAX_ROWS).iterrows()):
        check = checks.iloc[i]
        label = check["label"]
        out = {"label": label}
        if check["status"] != READY:
            out["error"] = f"Skipped ({check['status']}): {check['note']}"
            saved[i + 1] = out
            continue
        if i + 1 not in todo:
            continue
        progress.progress((done + 0.5) / len(todo),
                          text=f"Checking {label} ({done + 1} of "
                               f"{len(todo)})…")
        try:
            lat, lon, where = locate(row, cols)
            lat, lon = round(lat, 4), round(lon, 4)
            acres = _number(_get(row, cols, "acres"))
            if acres:
                st.session_state[fzp.acres_key(lat, lon)] = acres
            facts, R, N, answers, items = land_check.evaluate_site(
                wells, lat, lon, radius, plan=plan)
            out.update({"location": where, "lat": lat, "lon": lon,
                        "radius_mi": radius,
                        **land_check.key_fields(
                            facts, R, answers, plan,
                            asking_price.parse_price(
                                _get(row, cols, "price"))),
                        "error": None})
            if make_pdfs:
                payload = land_check.report_payload(
                    facts, R, answers, items, where, plan=plan,
                    asking_price_usd=asking_price.parse_price(
                        _get(row, cols, "price")))
                name = re.sub(r"[^A-Za-z0-9]+", "_", label)[:40] or "tract"
                pdfs[f"{i + 1:02d}_{name}.pdf"] = pdf_report.build_pdf(
                    payload)
        except Exception as exc:
            out["error"] = str(exc)[:200]
            usage.log("batch_row_error", kind=type(exc).__name__)
        saved[i + 1] = out
        done += 1
        if on_row:
            on_row()
    progress.progress(1.0, text="Done")


def render_compare(results):
    st.markdown("#### Compare tracts side by side")
    if not features.allowed("compare"):
        st.info("Side-by-side comparison is part of the paid plan.")
        return
    ok = results[results["error"].isna()] if "error" in results else results
    if len(ok) < 2:
        st.caption("Run at least two tracts to compare them.")
        return
    picks = st.multiselect("Tracts (2–5)", ok["label"].tolist(),
                           default=ok["label"].tolist()[:min(3, len(ok))],
                           max_selections=5, key="bc_compare")
    if len(picks) < 2:
        return
    icon = {k: v[0] for k, v in land_check.STATUS.items()}
    show = ok.set_index("label").loc[picks]
    status_cols = [c for c in show.columns if c.startswith("status_")]
    price_cols = [c for c in ("asking_price", "price_per_acre",
                              "price_per_buildable_acre",
                              "effective_cost_per_homesite_low",
                              "effective_cost_per_homesite_high",
                              "all_in_one_home")
                  if c in show.columns and show[c].notna().any()]
    table = show[["overall", "county", "acres"] + price_cols
                 + ["water_source",
                  "depth_to_water_ft", "well_cost_low", "well_cost_high",
                  "floodplain_share", "road_access", "homesites_wells_low",
                  "homesites_wells", "homesites_public_water", "edwards_zone",
                  "buildable_cost_typical", "buildable_cost_p10",
                  "buildable_cost_p90",
                  "buildable_cost_confidence", "annual_cost_low",
                  "annual_cost_high", "top_risks"]
                 + status_cols].copy()
    for c in status_cols:
        table[c] = table[c].map(lambda s: f"{icon.get(s, '')} {s or '—'}")
    table.columns = [c.replace("status_", "").replace("_", " ").capitalize()
                     for c in table.columns]
    st.dataframe(table.T.astype(str), width="stretch")
    usage.log_once(f"compare_{'|'.join(picks)}", "compare", n=len(picks))


def render_preview(checks):
    """The row-by-row check shown after upload. Returns how many rows are
    ready to run."""
    counts = checks["status"].value_counts()
    ready = int(counts.get(READY, 0))
    outside = int(counts.get(OUTSIDE, 0))
    unreadable = int(counts.get(UNREADABLE, 0))
    parts = [f"{ready} ready to check"]
    if outside:
        parts.append(f"{outside} outside Texas")
    if unreadable:
        parts.append(f"{unreadable} we can't read")
    st.markdown("#### Your tracts")
    st.write(", ".join(parts) + "."
             + (" Only the ready rows will be checked; fix the others in "
                "your file and upload it again to include them."
                if ready < len(checks) else ""))
    mark = {READY: "✅ Ready", OUTSIDE: "⛔ Outside Texas",
            UNREADABLE: "⚠️ Can't read"}
    table = checks.assign(status=checks["status"].map(mark))
    table.columns = [c.capitalize() for c in table.columns]
    st.dataframe(table, hide_index=True, width="stretch")
    return ready


def render():
    st.markdown("### Batch & compare")
    st.write("Check up to 25 tracts at once and compare them side by side. "
             "Upload a CSV with an **address** column, or **lat**/**lon** "
             "columns (optional: **label**, **acres**).")
    if not features.allowed("batch"):
        st.info("Batch mode is part of the paid plan.")
        return
    radius = gw.radius_setting()
    plan = land_check.plan_control()
    st.download_button("Download a CSV template", TEMPLATE.encode(),
                       "land_check_template.csv", "text/csv")
    counties = available_counties()
    if counties:
        st.caption(
            "Parcel IDs work with a 'county' column for these counties: "
            f"{', '.join(c.title() for c in counties)}. Elsewhere, use the "
            "site address or coordinates.")
    else:
        st.caption("Use each tract's site address or coordinates.")
    upload = st.file_uploader("CSV of tracts", type=["csv"], key="bc_file")
    make_pdfs = st.checkbox("Also make a PDF report for each tract "
                            "(slower)", key="bc_pdfs")
    if upload is not None:
        try:
            df = pd.read_csv(upload, dtype=str)
        except Exception:
            st.error("Couldn't read that CSV.")
            return
        cols = _columns(df)
        if not (cols["address"] or (cols["lat"] and cols["lon"])
                or (cols["parcel_id"] and cols["county"])):
            st.error("The CSV needs an 'address' column, 'lat' and 'lon' "
                     "columns, or 'parcel_id' and 'county' columns.")
            return
        if df.empty:
            st.error("That CSV has no rows.")
            return
        if len(df) > MAX_ROWS:
            st.warning(f"Only the first {MAX_ROWS} rows will be checked.")
        # A different file starts fresh; the same file keeps its results.
        source = hashlib.sha1(upload.getvalue()).hexdigest()
        if st.session_state.get("bc_source") != source:
            for key in ("bc_rows", "bc_pdf_files", "bc_planned", "bc_radius",
                        "bc_plan"):
                st.session_state.pop(key, None)
            st.session_state["bc_source"] = source
        checks = preview(df)
        ready = render_preview(checks)
        remaining = _remaining()
        start = ready and st.button(
            f"Check {ready} tract{'s' * (ready != 1)}", type="primary",
            help="Takes about 5 to 10 seconds a tract.")
        resume = remaining and not start and st.button(
            f"Finish the remaining {len(remaining)} "
            f"tract{'s' * (len(remaining) != 1)}")
        if start or resume:
            if start:
                st.session_state["bc_rows"] = {}
                st.session_state["bc_pdf_files"] = {}
                # One radius for the whole run; finishing it reuses it.
                st.session_state["bc_radius"] = radius
                st.session_state["bc_plan"] = plan
                st.session_state["bc_planned"] = [
                    i + 1 for i in range(len(checks))
                    if checks.iloc[i]["status"] == READY]
            usage.log("batch_started", n=len(remaining) if resume else ready,
                      pdfs=make_pdfs, skipped=len(checks) - ready,
                      resumed=bool(resume))
            progress = st.progress(0.0)
            live = st.empty()
            run_batch(df, make_pdfs, progress, checks,
                      only=set(remaining) if resume else None,
                      radius=st.session_state.get("bc_radius", radius),
                      plan=st.session_state.get("bc_plan", plan),
                      on_row=lambda: live.dataframe(
                          results_frame(), hide_index=True, width="stretch"))
            progress.empty()
            live.empty()
    results = results_frame()
    if results is None:
        return
    remaining = _remaining()
    errors = results["error"].fillna("")
    skipped = int(errors.str.startswith("Skipped").sum())
    failed = int((errors != "").sum()) - skipped
    checked = len(results) - skipped - failed
    if remaining:
        planned = len(st.session_state.get("bc_planned") or [])
        st.warning(f"The check stopped after {planned - len(remaining)} of "
                   f"{planned} tracts. The finished ones are below. "
                   + ("Use the **Finish the remaining** button above to "
                      "check the rest." if upload is not None else
                      "Upload the same file again to check the rest."))
    else:
        st.success(f"Checked {checked} of {checked + failed} tracts."
                   + (f" {failed} couldn't be checked (see the error "
                      "column)." if failed else "")
                   + (f" {skipped} row{'s were' if skipped != 1 else ' was'}"
                      " skipped before the run (outside Texas or "
                      "unreadable)." if skipped else ""))
    used = st.session_state.get("bc_radius")
    if used:
        st.caption(f"Water figures for every tract use driller reports "
                   f"within {used} mi (the sidebar radius when this run "
                   "started).")
        if used != radius:
            st.info(f"The sidebar radius is now {radius} mi, but these "
                    f"results use {used} mi. Run the check again to use "
                    f"{radius} mi for every tract.")
    st.dataframe(results, hide_index=True, width="stretch")
    left, right = st.columns(2)
    left.download_button("Download results (CSV)",
                         results.to_csv(index=False).encode(),
                         "land_check_batch.csv", "text/csv",
                         width="stretch")
    pdfs = st.session_state.get("bc_pdf_files") or {}
    if pdfs:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, data in pdfs.items():
                zf.writestr(name, data)
        right.download_button("Download PDF reports (ZIP)",
                              buffer.getvalue(), "land_check_reports.zip",
                              "application/zip", width="stretch")
    st.divider()
    render_compare(results)
