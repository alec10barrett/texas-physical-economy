# Texas Physical Economy Observatory

Experimental data infrastructure connecting Texas public records about organizations, infrastructure, and places.

## First vertical: water infrastructure

Initial sources:
- TDLR All Licenses (`7358-krk7`)
- TWDB Submitted Driller Well Reports
- Comptroller Active Franchise Taxpayers
- TxDOT Project Information

## Quick start

Requires Python 3.11+.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
cp .env.example .env
```

Download a TDLR sample and inspect its live schema:

```bash
python -m src.cli profile-tdlr --limit 5000
```

Download a bounded sample of TWDB well reports:

```bash
python -m src.cli fetch-twdb-wells --max-records 5000
```

Download additional TDLR pages:

```bash
python -m src.cli fetch-tdlr --limit 50000 --offset 0
python -m src.cli fetch-tdlr --limit 50000 --offset 50000
```

Build the Census county land-area and building-permit comparison data used by
the visualization app:

```bash
python src/visualization/build_census_comparison_data.py
```

**The core water data refreshes itself.** The driller reports, the TWDB
bulk databases (SDR and GWDB), the boundary layers and everything built from
them are kept current by one command, `python src/pipeline/cli.py run`, which
checks each source and rebuilds only what changed (and can run nightly). See
[docs/PIPELINE.md](docs/PIPELINE.md). The manual steps below are what that
command runs for you; you only need them for the sources it doesn't cover.

Build the groundwater datasets (water levels, yields, depths, lithology)
behind the **Land check** page. This reads the TWDB SDR bulk
download in `SDRDownload/SDRDownload/` plus the report links built by
`build_spatial_business_links.py`:

```bash
python src/visualization/build_groundwater_profile.py
```

Collect water-connection fee candidates from explicitly curated public
tariff sources:

```bash
python -m src.ingestion.scrape_water_tariffs
```

The source registry is `config/water_tariff_sources.json`. The collector
keeps source documents and a retrieval manifest under `data/raw/`, and writes
candidate fee mentions to `data/processed/water_tariffs/candidates.csv`.
Candidates are unverified, require manual review, and do not change the live
cost assumptions. Add a utility's public tariff URL to the registry before
including it; see `docs/METHODOLOGY_COSTS.md`.

Download the external context data (TWDB districts, aquifers, Groundwater
Database; PUC water service areas) into `data/raw/external/`. Each folder's
`manifest.json` records the exact source URL and retrieval time. Then attach
it to the wells (takes about 2–3 minutes):

```bash
python src/visualization/build_water_context.py
```

Add the remaining context layers (each writes a `manifest.json` with its
source and retrieval time):

```bash
python src/ingestion/fetch_comptroller_taxpayers.py   # ~8 min, 3.5M rows
python src/profiling/build_company_entities.py        # company entities
python src/ingestion/fetch_water_service_areas.py     # TWDB public water systems
python src/visualization/build_water_context.py       # rerun after the above
python src/ingestion/fetch_well_parcel_sample.py      # parcel sample, ~5 min
python src/ingestion/fetch_drought_monitor.py
python src/visualization/build_drought_comparison.py
python src/ingestion/fetch_fracfocus.py
python src/profiling/build_gcd_rules.py               # verify district rules
```

Run the app:

```bash
streamlit run src/visualization/app.py
```

Each page's view (page, county, company, or site and radius) is saved in the
URL, so a copied link opens the same view. The Land check's address search
sends the text you type to the US Census Bureau geocoder. County names,
"lat, lon", and map picks stay local.

Raw snapshots are saved under `data/raw/` and excluded from Git.

## Land check (the product)

The app opens on **Land check** (`src/visualization/land_check.py`), built
for a rural buyer asking whether one tract is worth pursuing for one home.
Search an address or coordinates for a tract-specific screen. The result
leads with known risks, checks with missing data, a rough cost range and
specific people to contact before spending money. It is not a feasibility
approval. Its due-diligence checklist tracks completion separately for each
tract and can be downloaded to save or share. County-wide views provide
context only, not a property-specific answer.

An optional **asking price** (typed in, or an `asking_price` column in Batch
& compare) adds price per acre, price per buildable acre and the effective
cost per homesite (`src/asking_price.py`).

The one-home screen covers water, legal access, septic, flood/slopes and
pipelines, Edwards Aquifer, water quality, water levels, city/ETJ and taxes,
power, wildfire and habitat, and minerals. **Batch & compare** remains an
advanced workflow: it runs up to 25 tracts from a CSV, supports planned uses
including subdivision and investment, and compares 2-5 side by side.

- **New data:**
  - TCEQ Edwards Aquifer zones: `python src/ingestion/fetch_edwards_zones.py`.
    Rule quotes live in `data/curated/edwards_rules.json` and are checked
    with `python src/profiling/check_edwards_rules.py`.
  - Public water service areas are system-reported by TWDB. Refresh the
    boundary data without rebuilding the groundwater database:
    `python src/ingestion/fetch_water_service_areas.py`, then
    `python src/visualization/build_water_context.py --service-areas-only`.
    A mapped service area does not confirm a line, connection or fee quote.
  - Live lookups in `src/matching/land_context.py`: TxDOT roads and city
    limits, PUC electric service areas (HIFLD territories as a fallback),
    USFWS critical habitat, and USFS wildfire hazard.
  - Broadband isn't loaded until you run the FCC import (see
    `src/ingestion/fetch_fcc_broadband.py`; download the Texas files from
    broadbandmap.fcc.gov/data-download; the page may ask for a free FCC
    account). After import, the Land check shows mapped provider names and
    advertised speeds by census block, with a tract fallback; verify the
    exact address with the provider.
- **Feature flags and plans** live in `src/visualization/features.py`. They
  are set with env vars `TPEO_<FLAG>` or a `[features]` table in
  `.streamlit/secrets.toml`. `PAYWALL` is off by default, so everything is
  open. With it on, the free tier is the summary cards and checklist; PDF,
  details, batch and compare are paid.
- **Usage log:** `data/usage/usage.sqlite`. It holds events, county and
  failed lookups, but never search text or addresses. Emails entered before
  a PDF download go in a separate `emails` table. Keep this file out of
  version control and backups you share.
- **Public build:** `.streamlit/config.toml` hides the Deploy button and dev
  menu. Also set `STREAMLIT_CLIENT_SHOW_ERROR_DETAILS=none` on the server.
- **Terms:** `docs/TERMS_OF_SERVICE.md` is a **draft awaiting attorney
  review**. The app shows the short `docs/DISCLAIMER.md` instead, unless
  `TPEO_SHOW_DRAFT_TERMS=1`.
- **Tests:**
  - `pytest` runs the offline unit tests.
  - `TPEO_LIVE_TESTS=1 pytest -m live` compares 11 fixed sites
    (`tests/regression_sites.py`) against `tests/snapshots/land_check.json`.
    These sites cover in-city, rural, floodplain, Edwards recharge,
    no-parcel, no-GCD, Permian and Gulf Coast cases.
  - After a deliberate change, run
    `python tests/regression_sites.py --update`.

## Current milestone: reconnaissance

1. Profile the live TDLR schema and identify water-related license categories.
2. Inspect the TWDB feature-service fields.
3. Determine which driller identifiers/names are present in well reports.
4. Measure candidate match rates between TDLR and TWDB.
5. Decide whether the join is strong enough to justify a statewide historical pipeline.

## Design rules

- Preserve raw source records unchanged.
- Record retrieval timestamps and source metadata.
- Never silently merge organizations based on fuzzy name similarity.
- Separate individual license holders from business entities.
- Treat license counts as registrations, not workforce availability.
- Publish findings with methodology, uncertainty, and source lineage.
- Avoid republishing personal contact details or home addresses.

See `docs/DATA_SOURCES.md` for the source register and caveats.
