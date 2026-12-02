"""Batch mode and side-by-side comparison for investors and brokers.

Upload a CSV of addresses or coordinates; every row runs the same Land
check as the main page (land_check.evaluate_site), and the results come
back as a CSV of key fields plus an optional ZIP of PDF reports. Pick 2-5
results to compare side by side.
"""

import io
import re
import zipfile

import pandas as pd
import streamlit as st

from matching.parcel_index import (available_counties, find_parcel,
                                   normalize_id)

import feasibility_page as fzp
import features
import groundwater_page as gw
import land_check
import pdf_report
import usage

MAX_ROWS = 25
TEMPLATE = ("label,address,lat,lon,parcel_id,county,acres\n"
            "Tract A,\"1200 County Road 140, Burnet, TX\",,,,,\n"
            "Tract B,,30.6624,-97.7604,,,\n"
            "Tract C,,,,849736.000,Anderson,\n")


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
            "county": pick("county")}


def locate(row, cols):
    """(lat, lon, label) for one input row, or raises ValueError."""
    lat = row.get(cols["lat"]) if cols["lat"] else None
    lon = row.get(cols["lon"]) if cols["lon"] else None
    if pd.notna(lat) and pd.notna(lon) and str(lat).strip():
        lat, lon = float(lat), float(lon)
        if not gw._in_texas(lat, lon):
            raise ValueError("coordinates are outside Texas")
        return lat, lon, f"{lat:.4f}, {lon:.4f}"
    parcel_id = row.get(cols.get("parcel_id")) if cols.get("parcel_id") \
        else None
    county = row.get(cols.get("county")) if cols.get("county") else None
    if pd.notna(parcel_id) and str(parcel_id).strip() and pd.notna(county):
        try:
            found = find_parcel(str(county), str(parcel_id))
        except LookupError as exc:
            raise ValueError(str(exc)) from None
        if not found:
            raise ValueError(f"parcel {parcel_id} not found in {county} "
                             "County")
        return found[0], found[1], (f"Parcel {normalize_id(parcel_id)}, "
                                    f"{str(county).title()} County")
    address = str(row.get(cols["address"]) or "").strip() \
        if cols["address"] else ""
    if not address or address.lower() == "nan":
        raise ValueError("no address or coordinates")
    query = address if re.search(r"\b(tx|texas)\b", address, re.I) \
        else address + ", TX"
    result = gw.geocode_address(query)
    if result is None or not gw._in_texas(result[0], result[1]):
        raise ValueError("address not found in Texas")
    lat, lon = result[0], result[1]
    inside = gw.parcel_for_address(lat, lon, result[2], timeout=15)
    if inside:
        lat, lon = inside
    return lat, lon, result[2].title().replace(", Tx,", ", TX")


def run_batch(df, make_pdfs, progress):
    wells = gw.load_wells()
    cols = _columns(df)
    rows, pdfs = [], {}
    for i, (_, row) in enumerate(df.head(MAX_ROWS).iterrows()):
        label = (str(row.get(cols["label"])) if cols["label"]
                 and pd.notna(row.get(cols["label"])) else f"Row {i + 1}")
        progress.progress((i + 0.5) / min(len(df), MAX_ROWS),
                          text=f"Checking {label}…")
        out = {"label": label}
        try:
            lat, lon, where = locate(row, cols)
            lat, lon = round(lat, 4), round(lon, 4)
            if cols["acres"] and pd.notna(row.get(cols["acres"])):
                st.session_state[fzp.acres_key(lat, lon)] = float(
                    row[cols["acres"]])
            facts, R, N, answers, items = land_check.evaluate_site(
                wells, lat, lon)
            out.update({"location": where, "lat": lat, "lon": lon,
                        **land_check.key_fields(facts, R, answers),
                        "error": None})
            if make_pdfs:
                payload = land_check.report_payload(
                    facts, R, answers, items, where)
                name = re.sub(r"[^A-Za-z0-9]+", "_", label)[:40] or "tract"
                pdfs[f"{i + 1:02d}_{name}.pdf"] = pdf_report.build_pdf(
                    payload)
        except Exception as exc:
            out["error"] = str(exc)[:200]
            usage.log("batch_row_error", kind=type(exc).__name__)
        rows.append(out)
    progress.progress(1.0, text="Done")
    return pd.DataFrame(rows), pdfs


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
    table = show[["overall", "county", "acres", "water_source",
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


def render():
    st.markdown("### Batch & compare")
    st.write("Check up to 25 tracts at once and compare them side by side. "
             "Upload a CSV with an **address** column, or **lat**/**lon** "
             "columns (optional: **label**, **acres**).")
    if not features.allowed("batch"):
        st.info("Batch mode is part of the paid plan.")
        return
    st.download_button("Download a CSV template", TEMPLATE.encode(),
                       "land_check_template.csv", "text/csv")
    counties = available_counties()
    st.caption(
        "Parcel IDs work with a 'county' column for counties in our parcel "
        "index"
        + (f" ({', '.join(c.title() for c in counties)})." if counties else
           " (none loaded yet).")
        + " Elsewhere, use the site address or coordinates.")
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
        if len(df) > MAX_ROWS:
            st.warning(f"Only the first {MAX_ROWS} rows will be checked.")
        if st.button(f"Check {min(len(df), MAX_ROWS)} tract(s)",
                     type="primary"):
            usage.log("batch_started", n=min(len(df), MAX_ROWS),
                      pdfs=make_pdfs)
            progress = st.progress(0.0)
            results, pdfs = run_batch(df, make_pdfs, progress)
            st.session_state["bc_results"] = results
            st.session_state["bc_pdf_files"] = pdfs
    results = st.session_state.get("bc_results")
    if results is None:
        return
    errors = results["error"].notna().sum() if "error" in results else 0
    st.success(f"Checked {len(results) - errors} of {len(results)} tracts."
               + (f" {errors} couldn't be checked (see the error column)."
                  if errors else ""))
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
