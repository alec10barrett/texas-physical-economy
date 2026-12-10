# Product facts for counsel

DRAFT. Not legal advice. Built from the code on branch `review-fixes`
(December 2026), not from marketing. File and line references are to that
code and will drift. Where I could not confirm something, it says so.

## 1. What it is

"Texas Land Check" (internal name still "Texas Physical Economy
Observatory"; the old name appears in the HTML report footer,
`src/visualization/land_check.py:2839`, and the draft Terms) is a Streamlit
web app. A user picks a place in Texas and gets a screening report built
from public records. Nobody reviews a report before the user sees it; every
output is automated.

The paid-plan model is not live. `PAYWALL` defaults to off
(`src/visualization/features.py`), so every visitor currently gets every
feature, with no account and no payment. No payment processing exists in
the code.

## 2. Inputs

- **Place**, one of: street address; "lat, lon"; a city or town name; a
  county name (area summary only, no tract answers); "parcel <id> <county>"
  (looked up in a local index); a map click (`groundwater_page.py:~360-460`).
- **Optional tract inputs:** acreage (if no parcel is found), target lot
  size, floodplain/slope exclusions, easement width, homes per well, search
  radius, and an **asking price** (free text such as "450k" or "$1.25M",
  `src/asking_price.py`).
- **Plan:** "Build a home" (default), "Split into lots", "Hold or invest"
  (`src/plan.py`). A plan changes ordering and which four numbers lead; it
  does not change facts or the overall verdict.
- **PDF extras:** "Prepared by" free text, a logo image (PNG/JPG), and an
  email address (section 6).
- **Batch & compare:** a CSV of up to 25 tracts (`batch_page.py:33`) with
  columns label, address, lat, lon, parcel_id, county, acres, asking_price.
  Uploads are capped at 10 MB (`.streamlit/config.toml`).

## 3. Outputs

- **Answer cards** (12 questions, e.g. "Can I get water?", "Is the water
  safe to drink?", "Will it take a septic system?", "Oil, gas and mineral
  rights?"; `src/plan.py:14-25`), each with a status pill: Looks good, Look
  into this, Likely problem, Not enough data, Couldn't check, Estimate
  (`land_check.py:52-66`).
- **Overall verdict** (`src/verdict.py:78-116`): "N possible deal-killers",
  "No deal-killers found, but N items to look into", "Not a clear all-clear",
  or "No red flags found in public records." It counts failed and
  no-data cards in the wording.
- **Cost box**: itemized ranges (typical, 10th-90th percentile) to make one
  homesite buildable, from published guides, tariffs and the app's own
  modeling assumptions (`src/costs`, `docs/METHODOLOGY_COSTS.md`). Hidden
  when the tract identity is too uncertain (e.g. no parcel).
- **Homesite counts** from water, septic and lot-size rules (`land_check.py:
  888-1054`).
- **Asking-price math** (`src/asking_price.py`): price per acre; price per
  "buildable" acre (after floodplain, steep slopes, pipeline easements);
  and effective cost per homesite = (asking price + cost to make buildable x
  homesites) / homesites, over the homesite range at the typical build cost;
  "one home" = asking price + typical cost. The price is whatever the user
  types; nothing is verified.
- **Due-diligence checklist** (who to call, why), downloadable as CSV
  (`land_check.py:2548`).
- **HTML report** (`land_check.py:2800-2840`) and **PDF report**
  (`pdf_report.py`): map on USGS imagery, parcel facts, verdict, risks, cost
  table, every card, checklist, sources with dates, disclaimer.
- **Batch**: results CSV (including `status_*` columns, "not checked"
  values, `lookups_not_checked`), optional ZIP of PDFs, side-by-side compare
  of 2-5 tracts.
- **Shareable link**: the URL carries the view (section 7).

## 3a. The PDF, white-label, and who is the "author"

- The PDF cover reads: "Prepared <date> **by <Prepared by text>** · Texas
  Land Check · data as of <date>" (`pdf_report.py`, `build_pdf`). The
  "Prepared by" value is free text the user types; it is not verified, not
  limited, and can be a person, a brokerage, or anything else. An uploaded
  logo goes at the top of the cover at 1.4 inch wide. We do not check that
  the user owns rights to the logo.
- "Texas Land Check" is still printed in the same "Prepared ... by ... ·
  Texas Land Check" line on the cover, and a fixed disclaimer paragraph closes the
  PDF (`pdf_report.py:53-58`). A branded report therefore names both the
  user and us, and the text does not say who is responsible for the content.
  [COUNSEL: who is the author or publisher for liability and for any
  professional-licensing purpose?]
- The disclaimer wording is fixed in code; a branding user cannot remove it
  through the UI, but they can edit or crop a PDF afterward (nothing
  prevents that).
- Branding is a "paid" feature (`features.TIERS`), currently open to all.
- Batch PDFs are **not** branded (`batch_page.py:~360` passes no
  `prepared_by`/logo).
- The HTML report has no branding option.
- Nothing in the app tells a branding user that they are responsible for how
  they present the report to clients, or that the report must not be called
  an inspection, appraisal, or survey.

## 4. What it does NOT do

- No survey, boundary determination, title or mineral-ownership search, or
  easement search. Parcel outlines are from appraisal-district data via
  TxGIO and are described by the source as not survey grade.
- No engineering, geoscience, hydrogeologic, septic site evaluation or
  flood determination. The septic card uses NRCS soil ratings; the water
  cards summarize driller reports. No test or inspection of any kind.
- No appraisal and no price opinion. The asking price is only used for
  arithmetic.
- No sealed, signed or certified output.
- No guarantee of groundwater, utility service, permits, or buildability.
- No monitoring or alerts after the report is made.
- Does not show or store owner names or mailing addresses (section 5), but
  does show the parcel's **site (property) address** only as the geocoded
  match label, and the parcel number (section 7).
- No user accounts, no login, no payment data held.

## 5. Owner names and addresses

- The TxGIO parcel service returns owner name and mailing fields in its
  reply. The code reduces the name to a type (Individual, Business or
  partnership, Trust or estate, Government, Religious, Unknown) and drops it
  (`src/matching/parcels.py:42-58, 96-131`). The raw reply is processed in
  server memory and is not written to disk or the usage database by our
  code. [COUNSEL: does transiently receiving owner names matter? Does any
  appraisal-data statute restrict how we hold or derive from it? I could not
  find a TxGIO statement on this.]
- Parcel facts shown: acreage, owner type, land-use category, market, land
  and improvement values, year built, appraisal district, county, tax year,
  parcel ID.
- Oil and gas / pipeline cards may display RRC operator (company) names.
  Market-data pages (What's New, Company Explorer, County Intelligence;
  `SHOW_MARKET_DATA` default on) show drilling-company names from TWDB
  driller reports and TDLR licenses; some may be individual licensees.
  [COUNSEL: review these pages separately; they serve drillers, not buyers.]

## 6. What is logged and stored

Database: local SQLite file `data/usage/usage.sqlite` (override
`TPEO_USAGE_DB`), written by `src/visualization/usage.py`. Hosting,
backups, access control and retention are **not defined yet**.

**`events`** (ts, session, event, county, detail JSON). `session` is a
random 12-character id kept in the browser session only. Logging can be
switched off (`USAGE_LOG`, default on). Event names and their `detail`
fields, from every `usage.log` call in the code:

| event | county | detail fields |
|---|---|---|
| `search` | sometimes | `kind` (parcel_id, coordinates, county, city, address), `ok`, `reason`, `parcel_matched_by_address` |
| `site_checked` | yes | `parcel` (contains/nearest/none/error), `failed` (list of lookup names), `statuses` (counts per status), `edwards` (bool) |
| `no_parcel` | yes | `reason` |
| `detail_view` | yes | `view` (which details tab) |
| `area_viewed` | yes | none |
| `plan_selected` | no | `plan` |
| `pdf_created` | yes | `branded` (bool) |
| `pdf_downloaded` | yes | none |
| `compare` | no | `n` |
| `batch_started` | no | `n`, `pdfs`, `skipped`, `resumed` |
| `batch_row_error` | no | `kind` (exception class) |
| `error` | no | `where`, `kind` |

Never recorded (by design, and confirmed by reading the code): search text,
addresses, coordinates, asking price, acreage, "Prepared by" text, logos,
IP address, browser details, owner names. County plus a timestamp plus a
random session id is the most specific thing in an event. [COUNSEL: is a
session id plus county and time "personal data" at our size?]

**`emails`** (ts, email, county): written when the user clicks the PDF
download with `EMAIL_CAPTURE` on (default on) and `USAGE_LOG` on
(`land_check.py:2736-2743`). The email is required to enable the download
button (format check only), stored in plain text, not linked to the session
id, not hashed, no retention rule, no unsubscribe or deletion mechanism in
code. The label says "we'll use it only to follow up about the report." No
marketing consent is collected. The short disclaimer says users can ask us
to delete it, but no contact address exists yet.

**`consents`** (ts, session, version, text): only if the optional consent
gate is turned on (`src/consent.py`, `REQUIRE_CONSENT`, default off). Stores
the exact words shown, a version id and the random session id. No email, IP,
name or coordinates.

**Elsewhere:** Streamlit caches lookups in server memory (for example the
address-to-coordinate answer is cached up to 24 hours,
`groundwater_page.py:324`); these are not persisted by our code. The
hosting platform and any proxy will see request URLs and IP addresses and
may log them; we have not chosen a host. `gatherUsageStats` is off.

## 7. Share links (what the URL contains)

`permalink_params` (`land_check.py:3170-3195`) writes these into the page
URL and the browser address bar for every tract report:

- `lat`, `lon` (4 decimal places, about 11 m) and `radius`;
- `price` (the asking price) when entered; `acres`, lot/easement settings
  when changed; `plan` when not default;
- `parcel` (the appraisal-district property ID) when a parcel was found;
- `label` (up to 90 characters): **the matched street address** when the
  user searched by address (`groundwater_page.py:456` stores the Census
  matched address as the label; `land_check.py:3191-3194` puts it in the
  URL);
- `asof` (data date).

So a copied link can contain a street address, coordinates, a parcel number
and an asking price. Anyone with the link sees the same report, and URLs end
up in browser history, referrer headers, chat apps and host logs. The
owner's standing rule is "no personal data in URLs"; whether a property
address or parcel ID is "personal data" is a question for counsel, but I
treat the address-in-URL as a rule conflict to fix (see the README in this
folder).

## 8. Live third-party calls

Every tract check calls the services below from our server (not the
user's browser) with the code paths shown. All are public, keyless
endpoints; we send a browser-like User-Agent string (`"Mozilla/5.0"`;
`land_context.py:46`, `parcels.py`, `floodplain.py:30`), not one that
identifies us. [COUNSEL: does impersonating a browser breach any service's
terms?]

| Host | Operator | What it gets from us | Code |
|---|---|---|---|
| geocoding.geo.census.gov (`onelineaddress`) | U.S. Census Bureau | **The text the user typed as an address** (", TX" appended if missing); also each address in a batch CSV | `groundwater_page.py:241, 324, 440`; `batch_page.py` locate |
| geocoding.geo.census.gov (`geographies`) | Census | Point coordinates (county, place, and four points about 300 m away) | `land_context.py:469-500` |
| feature.geographic.texas.gov (parcel identify) | TxGIO | Point coordinates and a 2 km map extent; also asked at a fixed check point to test the service | `matching/parcels.py:229` |
| hazards.fema.gov (NFHL) | FEMA | Point or sample points / tract outline coordinates | `matching/floodplain.py` |
| SDMDataAccess.sc.egov.usda.gov | USDA NRCS | The tract outline as a WKT polygon inside a SQL query | `matching/soils.py` |
| gis.rrc.texas.gov | Railroad Commission | Point / tract geometry | `matching/oilgas.py` |
| elevation.nationalmap.gov (3DEP) | USGS | Bounding box of the tract | `matching/topography.py:20` |
| basemap.nationalmap.gov (USGSImageryOnly) | USGS | Bounding box, when a PDF is built | `pdf_report.py:40, 111` |
| services.arcgis.com/KTcxiTD9dsQw4r7Z | TxDOT (ArcGIS Online) | Point/outline for roads and city limits; also a **city or town name typed by the user** (when not found in a local list) to find a city center | `land_context.py:46-49, 282`; `groundwater_page.py:345` |
| services6.arcgis.com/N6Lzvtb46cpxThhu | PUC of Texas (ArcGIS Online) | Point (electric service areas) | `land_context.py:52-56` |
| eedgis.pnnl.gov | HIFLD / PNNL | Point; only when PUC has nothing | `land_context.py:59` |
| services.arcgis.com/QVENGdaPbd4LUkLV | USFWS (ArcGIS Online; host owner not verified) | Point/outline | `land_context.py:61` |
| imagery.geoplatform.gov | USDA Forest Service | Point | `land_context.py:63, 452` |

Not called live (local copies refreshed offline by a pipeline): TWDB
groundwater and driller data, TWDB/PUC water service areas, groundwater
conservation district boundaries, TCEQ Edwards zones, Drought Monitor,
FracFocus, FCC broadband (not loaded in this checkout), Comptroller
taxpayers, TDLR licenses, Census building permits. The pipeline downloads
bulk copies and re-serves derived values, so redistribution terms matter
for these too.

Only the Census geocoder (and TxDOT for city names) receives text the user
typed; every other host receives coordinates. Coordinates identify the
tract the user is looking at, and combined with a request time could point
to a specific property.

## 9. Failure behavior

When a live lookup times out, errors, or returns a malformed reply, the card
and the verdict say "Couldn't check", never "Looks good"
(`docs/FAILURE_VISIBILITY.md`). Remaining known limit: a valid-looking
empty answer from a partly broken service cannot always be told from a true
"nothing here". The accuracy audit (`docs/accuracy/SUMMARY.md`) found that
the verdict barely discriminates between tracts and that several cards were
misleading before the fixes; fixes were merged but the audit has not been
re-run in full.
