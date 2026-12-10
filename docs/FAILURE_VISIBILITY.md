# Failure visibility: a failed lookup must never read as "Nothing flagged"

Rule: if FEMA, NRCS, the Railroad Commission (or any other live service)
times out, errors or sends garbage, every place a buyer sees a result says
"Couldn't check", never "Nothing flagged".

## How it is tested

- `tests/faults.py` patches `requests.adapters.HTTPAdapter.send` so one host
  (and optional path prefix) misbehaves: `timeout`, `refused`, `http500`,
  `arcgis_error` (HTTP 200 with an error body), `maintenance` (HTTP 200 HTML),
  `garbage` (HTTP 200 valid JSON, wrong shape), and `empty` (HTTP 200,
  valid-looking empty result). Everything else reaches the real network.
- `tests/test_failure_visibility.py`: fast offline tests (every lookup raises
  instead of returning "nothing"; every card, tile, verdict, checklist item
  says "Couldn't check"; failures are not cached) plus a live sweep
  (`TPEO_LIVE_TESTS=1 pytest -m live`) that cuts off one service at a time on
  the Burnet raw-land tract and checks: no exception, the dependent cards,
  verdict ("N checks couldn't run"), key tiles ("Not checked"), cost lines
  (Low confidence, no $0), checklist, batch `key_fields` ("not checked"),
  asking-price tiles, HTML report and PDF text.
- `python tests/failure_probe.py [service ...]` prints the host x mode table.

## Results

R = a buyer could read it as fine. W = not reassuring but not the required
wording. "Before" is the code at the start of this work.

| Service (host) | Before (every mode unless noted) | After |
|---|---|---|
| FEMA (hazards.fema.gov) | Card read "Not enough data" (no failed state); floodplain item silently dropped from checklist; batch `floodplain_share` blank; `{}` reply read as "unmapped" and wasn't in failed_lookups | all 7 modes pass |
| NRCS (SDMDataAccess) | "Not enough data"; batch `septic_soils_very_limited` blank; an ArcGIS error body read as "no ratings" and wasn't in failed_lookups | all 7 pass |
| RRC (gis.rrc.texas.gov) | Oil/gas failure missing from failed_lookups (verdict didn't count it); `{}`/empty replies made BOTH the land card ("Nothing major found") and minerals card ("Little or no oil and gas activity nearby") read **good**, tile read "Quiet" | all 7 pass (empty is caught by the whole-layer check) |
| USGS 3DEP | "Not enough data", not flagged | all 7 pass |
| TxDOT roads | "Lots on the road" tile read "—"; checklist lost "confirm legal access" | all 7 pass |
| TxDOT cities | `{}`/empty replies read "Outside city limits" (green), not in failed_lookups | all 7 pass |
| USFWS habitat | `{}`/empty read "No designated critical habitat" (green) | all 7 pass |
| Wildfire (geoplatform) | an HTTP 200 error body read as "no hazard" (green) | all 7 pass |
| PUC electric (services6) | `{}`/empty read as nothing mapped / green | all 7 pass |
| HIFLD (eedgis.pnnl.gov) | `{}` reply read as no provider | tested offline only (see limits) |
| TxGIO parcel | land, septic, lots cards "Not enough data"; tiles "?"/"—"/"no appraisal record"; batch fields blank; `{}`/error body read as "no parcel" | all 7 pass |
| Census block / geocoder | block failure made Power card say internet "didn't respond" but stay **good**; geocoder maintenance page crashed the search and `{}` read "No Texas match" | fixed; offline tests |
| Census county / city cross-check (geocoding.geo.census.gov, added after the accuracy audit) | new lookup `geo`: the county, incorporated place and the county at four points 300 m away | all 7 modes raise (offline test `census_geo`); a failure is "Couldn't check the county and city cross-check" on the City card (never "same county" or "no city"), counted in the verdict, listed in the checklist; the county then falls back to nearby wells and is flagged as unconfirmed |

## What changed for the buyer

- Pill: **Couldn't check** (orange) for a failed lookup; **Not enough data**
  stays for data that is genuinely absent (no monitored wells, no parcel).
- Headline: "Couldn't check flood zones: FEMA's flood map didn't respond. Try
  again in a minute." Same pattern for soils, pipelines, slopes, oil and gas
  wells, road access, city limits, the electric provider, protected habitat,
  wildfire hazard, property taxes (parcel), homesites (parcel).
- A card that found something but couldn't finish keeps its finding and puts
  "Couldn't check ..." first.
- Verdict: never "Nothing flagged"; says "N checks couldn't run - reload to
  retry"; its pill reads Couldn't check when nothing else was found. Failed
  cards rank in "Look into first" after likely problems.
- Tiles: "Not checked" with the reason. Asking-price tiles no longer say the
  tract is buildable when flood, pipelines or slopes weren't checked.
- Checklist: a first "Re-run the checks that couldn't run" item plus an
  ask-the-agency item per failed lookup.
- Cost box: lines for failed flood/soils/slopes/road stay Low confidence;
  failed pipelines, oil/gas, habitat, wildfire, city and parcel lookups are
  listed under "Not priced". No $0 line.
- Batch CSV: `status_*` columns read `failed`; affected value columns read
  "not checked"; new `lookups_not_checked` column.
- PDF and HTML report: COULDN'T CHECK label, same verdict warning.
- Retries: failures raise and `st.cache_data` never caches a raise, so a
  reload re-queries (tested).

## Completeness checks added (the "valid empty answer" problem)

A reply is now accepted only if it is JSON, has no ArcGIS error body, and has
the expected field (`features`, `count`, `results`, `value`, `result`).
An empty answer is believed only if the whole layer holds records (one cached
count, asked only when a query came back empty): TxDOT cities, USFWS
habitat, RRC wells and pipelines, PUC and HIFLD electric. TxDOT roads already
had `road_layer_trusted`. FEMA: the availability layer (an empty flood answer
reads "unmapped", never "no flood risk"). NRCS: a known-row query before
saying "no soil map". TxGIO parcel: only the reply shape is checked.

## Limits that remain (not solved)

- A service that answers a real query with a valid-looking empty result
  while the rest of its layer is intact can't be told from "nothing here".
  The whole-layer checks catch a wholly empty or reloading layer, not a
  partial one. This applies to every layer above, and to the TxGIO parcel
  service (no cheap known-point canary; a false "no parcel" shows as "No
  parcel record at this point" and an acreage prompt, not an all-clear).
- HIFLD is only asked when PUC has nothing at the point, so the live tract
  never reaches it; it is covered by an offline test.
- The Census block (internet) lookup runs only when the FCC broadband tables
  are built (not in this checkout); covered by offline tests.
- If the address-to-parcel step (`parcel_for_address`) fails, the search keeps
  the geocoder's road point. The tract then shows the existing "nearest
  parcel" / "no parcel record" notice rather than a failure banner.
- The PDF test checks the paragraphs the PDF is built from, not rendered
  glyphs.
