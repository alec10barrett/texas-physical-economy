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

Build the groundwater datasets (water levels, yields, depths, lithology)
behind the **Groundwater Site Check** page. This reads the TWDB SDR bulk
download in `SDRDownload/SDRDownload/` plus the report links built by
`build_spatial_business_links.py`:

```bash
python src/visualization/build_groundwater_profile.py
```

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
python src/profiling/build_state_rules.py             # verify state rules
python src/profiling/build_ossf_rules.py              # verify septic rules
```

Run the app:

```bash
streamlit run src/visualization/app.py
```

Pages: **Groundwater Site Check** (a verdict, district rules, water quality,
parcel, nearby oil and gas, cost range, and a downloadable report, plus a
**Development feasibility** tab: lot yield and individual-well, shared-well,
community-system and utility options for a tract, with a developer report),
**What's New** (lag-fair changes over the last 90 days), **Statewide
Activity**, **Company Explorer** and **County Intelligence**. The Site Check
looks up parcels (TxGIO) and oil and gas wells (Railroad Commission) live,
one request per site, cached for a day.

Each page's view (page, county, company, or site and radius) is saved in the
URL, so a copied link opens the same view. The Site Check's address search
sends the text you type to the US Census Bureau geocoder. County names,
"lat, lon", and map picks stay local.

Raw snapshots are saved under `data/raw/` and excluded from Git.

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
