# Data pipeline

The core water data refreshes itself. One command checks every source, and a
nightly schedule runs it. Nothing is downloaded by hand.

```
python src/pipeline/cli.py status      # what's built, how old, any error
python src/pipeline/cli.py check       # ask each upstream what changed
python src/pipeline/cli.py run         # rebuild whatever is due
python src/pipeline/cli.py run twdb_gwdb --force
python src/pipeline/cli.py rollback water_context   # undo the last build
python src/pipeline/cli.py history
python src/pipeline/cli.py health      # are the live services OK?
```

`run` exits non-zero when a build failed, so a scheduler can alert on it.

## What it keeps fresh

| Source | Upstream | Checked by | Max age |
|---|---|---|---|
| `twdb_reports` | TWDB driller reports map layer (ArcGIS) | report count and highest id | 7 d |
| `twdb_sdr` | TWDB SDR bulk tables (`SDRDownload.zip`) | ETag / Last-Modified | 7 d |
| `twdb_gwdb` | TWDB Groundwater Database (`GWDBDownload.zip`) | ETag / Last-Modified | 7 d |
| `boundaries` | GCD, aquifer and utility-area layers | feature counts | 45 d |
| `well_links` | built from `twdb_reports` + `twdb_sdr` | its inputs | 14 d |
| `groundwater_profile` | built from `well_links` + `twdb_sdr` | its inputs | 14 d |
| `water_context` | built from `groundwater_profile`, `twdb_gwdb`, `boundaries` (+ Edwards zones and public water systems, fetched in the build) | its inputs | 14 d |

A source rebuilds when its upstream changed, when any input it is built from
was rebuilt, or when its last good build is older than its maximum age. The
maximum age also catches edits to existing records, which a count can't see.
A source's definition lives in `src/pipeline/sources.py`.

## Why a bad download can't reach the app

- **Downloads** (`src/ingestion/fetch_twdb_bulk.py`, `fetch_boundary_layers.py`,
  `ingest_twdb_wells.py`) write to a temporary file, check the size and the zip,
  check that the key tables are large enough, and only then swap the new copy
  in with a rename.
- **Builds** run in a staging copy of the repo layout (`data/pipeline/stage/`;
  the data folder is cloned copy-on-write, so it costs no time). The output is
  checked there: files exist, columns are present, row counts haven't dropped
  more than 20%. Only then does each output replace the live one, by rename.
  If a check fails, nothing is published, the live data is untouched, and the
  failure is recorded.
- **The replaced copy is kept** (`data/pipeline/backup/<source>/`, one
  generation); `rollback` puts it back.
- A **run lock** stops two runs from overlapping, and a running app clears its
  caches when new data is published (`src/data_version.py`).

## Scheduling (macOS)

```
scripts/launchd/install.sh              # every night at 03:30
scripts/launchd/install.sh --uninstall
```

The nightly start is cheap: each source is checked first and skipped if
nothing changed. A full rebuild takes about 20–30 minutes (the driller-report
pull is about 5 of those). The Mac must be awake; launchd runs a missed job
when it wakes.

## Health checks

`health` calls each live service the Land check uses on every request
(TxDOT roads and cities, PUC electric, TxGIO parcels, FEMA flood, RRC wells,
USDA soils, USGS elevation, the Census geocoder, the TWDB layer) against a
known tract and checks the answer, not just that the service is up. TxDOT's
road layer once served half its roads while it reloaded, which read as
"possibly landlocked"; the canary reports that as a failure.

## Not automated (by nature)

- Groundwater-district rules, county septic orders and state rules are read
  from PDFs and the law, and every quote is checked by hand. The pipeline
  doesn't touch them.
- The company-resolution and market-intelligence tables
  (`company_entity_resolution`, TDLR, Comptroller), the drought and FracFocus
  demand layers, the parcel sample and the Census files still use their own
  scripts (see the README). They can join the same registry one at a time.
- The FCC broadband import needs an FCC account and token (see
  `src/ingestion/fetch_fcc_broadband.py`).
