# Architecture: Texas Land Check

A map of the repository as of 2026-12-01, written before the review-driven
build plan (Phases 1-5). Paths are relative to the repo root.

## Run it

```bash
/opt/anaconda3/bin/python3 -m streamlit run src/visualization/app.py   # app on :8501
/opt/anaconda3/bin/python3 -m pytest                                    # offline tests
TPEO_LIVE_TESTS=1 /opt/anaconda3/bin/python3 -m pytest -m live          # live-service snapshots
```

The project `.venv` is quarantined by macOS, so use Anaconda's Python.
Streamlit hot-reloads only files in `src/visualization/`; restart the server
after editing `src/costs/` or `src/matching/`.

## Layers

```
src/visualization/   Streamlit pages + glue (display; some logic still lives here)
src/costs/           pure Python: buildable-cost estimate (no Streamlit)
src/matching/        pure Python: live lookups to public services (parcels, FEMA, soils, ...)
src/ingestion/       one-off downloaders -> data/raw/
src/profiling/       builders/verifiers -> data/processed/ and data/curated/ checks
config/costs.yaml    every cost default, each with a source URL
data/curated/        hand-checked rule parameters (GCD, septic, Edwards)
data/processed/      built datasets the app reads (gitignored)
data/usage/          usage.sqlite (usage log + opt-in emails)
tests/               pytest: unit tests + live snapshot suite
```

## Entry point and navigation: `src/visualization/app.py` (2,306 lines)

- `st.set_page_config` sets the page up; then the data note, navigation and
  page routing (`if page == ...`).
- **Navigation:**
  - The "Buyer tools" radio holds Land check, Batch & compare, Water-level
    trends, and Terms & sources.
  - A collapsed "Market data (drillers & suppliers)" expander holds What's
    New, Statewide Activity, Company Explorer and County Intelligence.
  - Page state is `st.session_state["nav_page"]`, mirrored into the URL
    (`?page=`).
- **Inline pages:** the market-data pages (Statewide, Company, County) are
  still inline in `app.py`, the bulk of its length.
- **Sidebar:** the global "Exclude location-flagged reports" checkbox is at
  `app.py:513`.
- **Terms & sources page:** shows `docs/DISCLAIMER.md` (the draft
  `docs/TERMS_OF_SERVICE.md` appears only with `TPEO_SHOW_DRAFT_TERMS=1`),
  `docs/DATA_SOURCES.md`, and a Methodology tab.

## Land check: the product

`src/visualization/land_check.py` (1,348 lines). The flow of one request:

```
render()
  render_hero() -> groundwater_page.render_search_box()      address/county/coords search
  groundwater_page.site_settings()                            sidebar: coords, radius, years
  evaluate_site(wells, lat, lon, ...)                         NO rendering; reused by batch + tests
    groundwater_page.nearby()          nearby driller reports, dry-hole rate
    feasibility_page.compute()         tract: parcel, flood, pipelines, soils, slopes (parallel),
                                       acreage, septic rules, Edwards zones, lot yield, water options
    site_report.collect()              water facts: depth/level/yield quantiles, quality,
                                       monitored-level trend, district rules, oil & gas
    buyer_checks.run_all()             road, city/ETJ, electric, habitat, wildfire (parallel)
    all_answers()                      12 question cards (status, headline, details, sources)
    checklist()                        "Before you buy" items with contacts
  render_overview()                    title, tract summary, map + verdict card, cards, checklist
    verdict() -> homesite_costs()      verdict, top risks, itemized cost (src/costs)
  render_report_download()             PDF: branding, email field, build_pdf
  render_details()                     radio: Water | Septic & soils | Flood, slopes & pipelines |
                                       Lots & water systems | Rules & contacts | Drillers & data
  sync_url(permalink_params())         shareable link (lat/lon, inputs, parcel id, data date)
```

### Where the logic lives

| Concern | Module and function |
|---|---|
| Site search, county start, map clicks | `groundwater_page.py`: `_on_search`, `_on_county_jump` (sets a site at the "center of reported wells", line 358), `_on_map_select`, `render_search_box`, `site_settings` (sidebar "Exact coordinates" and "Nearby-well search settings" expanders, lines 475-510) |
| Address → parcel | `matching/parcels.py`: `parcel_for_address` (situs match within 250 m), `identify_parcel` (contains, or nearest within 30 m) |
| Nearby wells and water facts | `groundwater_page.nearby`; `site_report.collect` (quantiles, well-cost inputs, trend via `water_context.water_level_trend`) |
| Water details panel | `groundwater_page.render_water_details`, `render_risk_and_cost` ("…were plugged within their first year", line 804); `site_report.render_cost` ("Not included: …", line 363); local level trend note (line 953) |
| Tract checks | `feasibility_page.compute` (calls `matching/floodplain.py`, `oilgas.py`, `soils.py` and `topography.py` in threads via `common.run_in_threads`) |
| Lot yield, water-supply options | `feasibility.py`: `lot_yield`, `explain_binding`, `evaluate`, strategies |
| District, septic and Edwards rules | `water_context.py` (GCD directory and rules), `feasibility.septic_rules_for`, `edwards.py` (zones + `assess`) |
| Buyer checks | `matching/land_context.py` (live services) → `buyer_checks.py` (cards) |
| Cards, verdict, risks | `land_check.py`: `*_answer` functions, `top_risks` (line 726), `verdict`, `render_verdict` (line 846), `card_html`, `CARD_CSS` |
| Buildable cost | `src/costs/`: `inputs_from_results` → `estimate_homesite_costs` → `CostItem`s; `slope_class`, `well_depth_range`, `format_money`; defaults in `config/costs.yaml`; method in `docs/METHODOLOGY_COSTS.md` |
| PDF | `land_check.report_payload` → `pdf_report.build_pdf` (ReportLab, DejaVu fonts, USGS imagery map) |
| Batch & compare | `batch_page.py`: `locate` (address/coords → point), `run_batch` (calls `evaluate_site`), `render_compare`; uses `land_check.key_fields` |
| Feature flags, plans | `features.py`: `flag()` (env `TPEO_<NAME>` or secrets), `TIERS`, `allowed()`; `PAYWALL` is off by default |
| Usage log | `usage.py`: `log`, `log_once`, `save_email` → `data/usage/usage.sqlite` (tables `events`, `emails`); search text and addresses are never logged |
| Shared helpers | `common.py`: chart config, URL state (`URL_STATE`, `seed_state_from_url`, `sync_url`), `keep_widget_state`, `run_in_threads` |

### User-facing text that names internal files
- `land_check.py:826` (`COST_NOTE`) and `site_report.py:31` (`COST_SOURCE`)
  both mention `config/costs.yaml`.

## Other pages
- **Water-level trends:** `groundwater_page.render_trends_page` and
  `render_statewide_trends` (county comparison map).
- **Market-data pages:**
  - What's New: `whats_new.py`.
  - Statewide, Company and County: inline in `app.py`, plus
    `water_context.py` growth, drought and frac sections.

## Data

| Dataset | Built by | Read by |
|---|---|---|
| TWDB driller reports → `data/processed/groundwater/` | `src/ingestion/ingest_twdb_wells.py`, `src/visualization/build_groundwater_profile.py` | `groundwater_page.load_wells/load_lithology` |
| GWDB quality and levels, district/aquifer/service-area boundaries → `data/processed/water_context/` | `build_water_context.py`, `fetch_water_service_areas.py` | `water_context.py` |
| Edwards zones → `data/processed/water_context/boundaries/edwards_zones.geojson` | `src/ingestion/fetch_edwards_zones.py` | `edwards.py` |
| GCD rules (12 districts, verified quotes) | `src/profiling/build_gcd_rules.py`; parameters in `data/curated/gcd_feasibility_params.json` | `water_context.load_gcd_rules`, `feasibility.load_district_params` |
| State rules, septic (OSSF) rules (26 counties) | `build_state_rules.py`, `build_ossf_rules.py`; `data/curated/ossf_local_params.json` | `feasibility.py` |
| Edwards rule quotes | `data/curated/edwards_rules.json`, checked by `src/profiling/check_edwards_rules.py` | `edwards.py` |
| Company entities, TDLR, drought, frac | `src/profiling/*`, `src/ingestion/*` | market-data pages |

**Live services**, called per site with short timeouts and cached:
- Census geocoder
- TxGIO StratMap parcels (identify only: no query, so no lookup by parcel ID)
- FEMA NFHL
- NRCS Soil Data Access
- USGS 3DEP elevation
- RRC wells and pipelines
- TxDOT roads and city limits
- PUC of Texas electric service areas (co-op, investor-owned, municipal;
  "unofficial" GIS), with HIFLD territories (PNNL host) as a fallback
- USFWS critical habitat
- USFS wildfire hazard
- USGS imagery (PDF map)

## Tests (`tests/`)

| File | What it covers |
|---|---|
| `test_trust_logic.py` | water trend, cited lot limits, no invented acreage, Edwards, parcel matching |
| `test_product_logic.py` | risks, buyer checks, flags, usage log, PDF build |
| `test_costs.py` | config validation, well floor, confidence, missing-data rules, slopes |
| `regression_sites.py` + `test_regression_sites.py` | 11 fixed sites snapshotted to `tests/snapshots/land_check.json` (run with `TPEO_LIVE_TESTS=1`) |

## Added in the review build (Phases 1-3)

| Concern | Module |
|---|---|
| Wording helpers (plurals, lists, period note) | `src/wording.py` |
| Verdict: rating, risks, opportunities | `src/verdict.py` |
| Data pipeline: source registry, staging and publishing, health checks | `src/pipeline/` (`sources.py`, `core.py`, `health.py`, `cli.py`); see `docs/PIPELINE.md` |
| Buyer's plan (build / split / hold): tiles, ranking, card and checklist order | `src/plan.py`; `land_check.TILES`, `plan_control` |
| County ("area") summary | `src/area_summary.py`; `land_check.render_area` |
| Best building spot | `src/matching/homesite.py` (slope grid + flood + roads) |
| Road frontage and lots without new roads | `src/matching/frontage.py`; `config/lots.yaml` |
| Cost headline (typical, P10-P90) | `src/costs/estimate.py` `headline()` |
| District rules coverage | `src/gcd_coverage.py`, `src/profiling/build_gcd_coverage.py`; shown by `methodology_page.py` |
| Add a district's rules | `src/profiling/add_gcd_rules.py` + `config/gcd_rules_template.yaml` |
| Parcel-ID index | `src/matching/parcel_index.py`, `src/ingestion/build_parcel_index.py` (needs browser-downloaded TxGIO zips) |
| Broadband | `src/broadband.py`, `src/ingestion/fetch_fcc_broadband.py` (needs FCC credentials) |
| Water rules: yield, small samples, lab wording, aquifer match | `src/water_rules.py`; `config/water.yaml`; `docs/METHODOLOGY_WATER.md` |
| Shared lab-sample finding (card, verdict, checklist, report) | `site_report.quality_finding` |
| Monitored wells (one rule for card and chart) | `water_context.monitoring` |
| Homesite range (engineered-septic lot, road share) | `src/lot_range.py`; `config/lots.yaml`; `feasibility_page.low_end_lots` |
| Rule changes log | `docs/RULE_CHANGES_2026-12-01.md` |

## Known gaps relevant to the build plan
- No accounts or payments. `features.TIERS` is scaffolding only.
- Parcel-ID lookup works only for counties whose TxGIO zips have been
  downloaded and indexed (none yet).
- Broadband shows only after the FCC import runs (needs credentials).
- Electric line distance isn't public; the cost range follows the driveway
  length.
- Market-data pages and some logic (`site_report`, `feasibility_page`) still
  mix computation and Streamlit calls. `land_check.evaluate_site` and
  `src/costs` are the clean seams.
- `data/usage/usage.sqlite` is tracked by git (it should not be: it holds
  opt-in emails).
- The earlier "feedback loop" task (report store, opt-in, 90-day email, cost
  form) was planned and approved, but not built.
