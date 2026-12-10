# Initial source register

| Source | Access method | Initial role | Important caveat |
|---|---|---|---|
| TDLR All Licenses (`7358-krk7`) | Socrata JSON API | License holders and license categories | Profile the live schema; distinguish individuals from businesses |
| TWDB Submitted Driller Well Reports | ArcGIS FeatureServer | Reported well locations, well attributes, driller details where supplied | Locations are not verified and may be inaccurate |
| Comptroller Active Franchise Taxpayers | Public dataset download/API | Candidate business identity crosswalk | Taxpayer registration is not proof of an operating business |
| TxDOT Project Information | Public dataset/API | Planned transportation projects | Planned work is not awarded or completed work |
| Census County Gazetteer (2020) | Official national ZIP file | Texas county land area for reports-per-square-mile comparisons | Geography vintage is 2020; area is not a population or demand denominator |
| Census Place Gazetteer (2025) | Official national ZIP file, built by `build_places.py` into `data/processed/places/tx_places.csv` | Town and community names for site search: 1,863 Texas cities, towns, villages and census-designated places (unincorporated communities), each with its internal point | Communities the Census doesn't define as places (e.g. Spicewood, Concan) aren't included; a town search goes to the place's internal point, not a specific tract |
| Census Building Permits Survey (BPS) county files | Annual county text files (`coYYYYa.txt`) | County housing units authorized, used as an exploratory comparison series | County coverage varies by year; absent county-years are unavailable, not zero. The comparison is not causal or predictive. |
| TWDB Groundwater Conservation Districts | ArcGIS REST (BaseLayerQueryService/MapServer/5), GeoJSON | District for each site, with public contact details | Districts write their own rules; the app links to them and does not summarize them |
| TWDB major and minor aquifers | ArcGIS REST (BaseLayerQueryService/MapServer/1, /2) | Aquifers mapped beneath a site | Aquifers stack; the one a well taps depends on its depth. Major layer updated 2006, minor 2017 |
| PUC water CCN service areas | ArcGIS REST (Water_CCN_Service_Areas/FeatureServer/210) | Whether a point is in a certificated water utility service area | City-owned utilities need no CCN inside city limits, so "outside a CCN" is not "unserved" |
| Texas Comptroller Active Franchise Taxpayers (`9cir-efmm`) | Socrata API, full download | Legal-entity evidence for company resolution (taxpayer and Secretary of State numbers) | Active taxpayers only; sole proprietors and inactive businesses are absent |
| TxGIO StratMap Land Parcels (most recent) | ArcGIS MapServer `identify`, one point per request | Tract size, owner *type*, value at a site; random sample of 3,000 recent domestic wells | Owner names and addresses are reduced to a type and never stored; land use is blank for many counties; some rolls record area in square feet (sanity-checked) |
| TWDB Water Service Boundary Viewer (public water system service areas) | ArcGIS REST (PWS/Public_Water_Service_Areas_Grid/FeatureServer/0) | Whether a point is inside any public water system, city utilities included | Boundaries as reported by the systems; can lag new development; records without usable polygons are omitted |
| FCC National Broadband Map, Broadband Data Collection (fixed availability) | Texas technology ZIP files or FCC API download; summarized by 2020 census block and tract | Advertised wired/fixed-wireless providers and speeds near a tract | Location-level coordinates are not public; availability is aggregated and advertised, not a guarantee of service at an exact address |
| U.S. Drought Monitor county statistics | USDM Data Services API | Annual drought index (DSCI) per county | Weekly categorical maps; annual mean is a summary |
| FracFocus Chemical Disclosure Registry | Bulk ZIP, job-level files via HTTP range reads | Frac water volume per job; water sources (from 2024, when reporting became common) | Self-reported by operators |
| Groundwater district rules (12 largest by domestic-well activity) | District rule PDFs | Registration, exemptions, spacing, fees for a new home well, each with a verbatim quote | Paraphrased; every quote re-verified against the PDF; rules change |
| Railroad Commission of Texas well locations | RRC Public GIS Viewer map service (`RRC_Public_Viewer_Srvs/MapServer/1`), live per site | Oil, gas, plugged and injection/disposal wells within 3 miles of a site | Well types decoded from SYMNUM per Appendix A of the RRC Digital Map Information User Guide (saved in `data/raw/external/rrc/`) |
| Consumer cost guides (drilling, casing, pump) | Manual reference | Editable default rates for the Land check well-cost range | Not an official source; guides disagree. Shown as a rough range, never as a quote |
| Texas state water rules (TCEQ 30 TAC 290 & 230, TDLR 16 TAC 76, PUC 16 TAC 24, Water Code Ch. 13, Local Government Code §232.0032) | Cornell LII copies of the TAC; statutes from tcss.legis.texas.gov | Public water system threshold, community-system capacity per connection, private-well setbacks, platting certification, CCN rules for the feasibility tab | LII is a secondary copy, updated quarterly; every quote re-verified against the saved page |
| Texas septic (OSSF) rules, 30 TAC Ch. 285 | Cornell LII copies; TCEQ 2023 adoption PDF for Table X | Minimum lot sizes with septic (1 acre on a private well, 1/2 acre on public water), well and drain-field separation, planning materials, site evaluation | Table X rows are verified against a fresh table extraction of TCEQ's PDF; local authorized agents can be stricter |
| County septic orders (authorized agents) | County OSSF orders, subdivision rules and permit sheets (PDF, OCR for scans) | Local minimum lot sizes, density caps and system requirements for 26 fast-growing counties | Verified quotes (193 of 195); several copies are Wayback captures; counties outside the set show "check with the county" |
| USDA NRCS soil survey (SSURGO) via Soil Data Access | Live SQL query per tract | Share of a tract rated Not / Somewhat / Very limited for septic drain fields, and why | Map units are generalized; Texas requires an on-site soil evaluation per lot |
| FEMA National Flood Hazard Layer (NFHL) | ArcGIS REST, layer 28 "Flood Hazard Zones", live per tract | Share of a tract in the 1% floodplain (SFHA) and floodway; floodplain removed from buildable land by default | Shares estimated by point sampling; Zone A has no base flood elevation; no NFHL means unmapped, not risk-free; map revisions (LOMRs/LOMAs) can change zones |
| USGS 3D Elevation Program (3DEP) | ImageServer exportImage (32-bit elevation grid per tract), on request | Relief and share of land over 10/15/30% slope; steep land optionally removed from buildable land | ~4 m cells resampled from the best available 3DEP data (1 m lidar where it exists); the service is often slow, so it runs on request; ditches and berms can read as steep |
| Railroad Commission pipelines and horizontal well paths | RRC Public GIS Viewer map service, layers 13 (Pipelines) and 10 (Horizontal/Directional Lines), live per tract | Pipelines crossing or within 500 ft of a tract (operator, commodity, diameter, feet inside); horizontal wells under or within 1 mile | Easement widths aren't in the data, so an editable width (default 50 ft) is set aside; mineral ownership isn't in any free statewide dataset and needs a title search |
| TWDB Groundwater Database (GWDB) | Nightly bulk download (GWDBDownload.zip) | Lab water quality; monitored water levels in the same wells over time | Sampled and monitored wells are sparse and may tap a different aquifer or depth than a new well |

## Verified service references

- TDLR dataset: https://data.texas.gov/dataset/TDLR-All-Licenses/7358-krk7
- TDLR Socrata API: https://data.texas.gov/resource/7358-krk7.json
- TWDB well reports service: https://services.twdb.texas.gov/arcgis/rest/services/Public/WellReports/FeatureServer
- TWDB groundwater data documentation: https://www.twdb.texas.gov/groundwater/data/data-well-reports.asp
- Census 2020 county Gazetteer: https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2020_Gazetteer/2020_Gaz_counties_national.zip
- Census 2025 place Gazetteer: https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2025_Gazetteer/2025_Gaz_place_national.zip
- Census BPS county files: https://www2.census.gov/econ/bps/County/
- Census Building Permits Survey: https://www.census.gov/construction/bps/
- PUC of Texas electric service areas (live lookup; the PUC labels these
  GIS layers "unofficial", and the official certified maps are county mylars
  on file at the PUC):
  co-ops https://services6.arcgis.com/N6Lzvtb46cpxThhu/arcgis/rest/services/COOP_DIST/FeatureServer/310,
  investor-owned https://services6.arcgis.com/N6Lzvtb46cpxThhu/arcgis/rest/services/IOU/FeatureServer/300,
  municipal https://services6.arcgis.com/N6Lzvtb46cpxThhu/arcgis/rest/services/MUNI/FeatureServer/320.
  Each record names the grid (ERCOT, SPP, MISO, WECC), which decides
  whether ERCOT retail choice applies. HIFLD Electric Retail Service
  Territories are used only where the PUC layers have nothing; their shapes
  are often whole counties.

TWDB describes the Submitted Drillers Report database as reports submitted from February 2001 onward. Its well locations are not verified by state staff and may be inaccurate. It is not a complete inventory of all wells in Texas.

The visualization data builder writes county land area and annual county
housing units authorized to `data/processed/map/`. The BPS comparison uses
the annual county files for 2000–2025, which cover about 220 Texas counties
each year. It doesn't use the December year-to-date files, which cover only
about 58 sampled Texas counties before 2022. Missing county-years are not
filled with zero. `LocationError=1` is preserved as a TWDB source
flag and is not independently interpreted as a coordinate error.

The groundwater builder (`src/visualization/build_groundwater_profile.py`)
writes `data/processed/groundwater/`. It keeps one static water level per
report (the earliest plausible one), the highest plausible yield, and the
deepest borehole bottom. Values outside 0–3,000 ft (level), 0–10,000 gpm
(yield), or 0–8,000 ft (depth) count as missing, not clipped. Levels deeper
than the reported hole are dropped. For about 532k older lithology rows the
depth range sits inside the description text ("15-30 Clay"); the builder
recovers it from there. Lithology classes come from keyword rules, and about
4% of logged footage stays unclassified. Owner fields are never read, and
coordinates are rounded to three decimals. The county water-level comparison
uses different new wells in each period. It is not a monitoring series.

Review dataset terms, privacy restrictions, and agency disclaimers before redistribution or commercial use.

The water-context builder (`src/visualization/build_water_context.py`) does
point-in-polygon lookups with matplotlib paths, so geopandas is not needed.
Boundaries are rounded to about 100 m for display and lookup. Water quality
keeps the latest result per well for arsenic, nitrate (converted to mg/L as
N), fluoride, and dissolved solids (TDS), compared against EPA limits and the
Texas secondary standard for TDS. Monitored water levels use only
"Publishable" measurements. GWDB owner and driller names are never read.
`gwdb_wells.csv` lists every GWDB well's aquifer and depth; the app uses it
to estimate which aquifer local driller wells tap (driller reports don't
record it). See docs/METHODOLOGY_WATER.md.

The dry-hole rate uses the driller's "plugged within 48 hours" flag on each
well report. Plugging reports (`PlugData.txt`) are counted as well retirements;
they do not record why a well was plugged.

**Company entity resolution** (`src/profiling/build_company_entities.py`)
merges reported company names only on evidence: the reviewed display names,
identical names apart from case, punctuation or a legal suffix, the same
Comptroller taxpayer number, or a near-identical spelling (similarity 0.85+)
filed by the same licensed driller in overlapping years. Two names that each
match a different taxpayer and have 10+ reports are never merged. Similar
spelling alone never merges anything. Uncertain pairs go to
`data/processed/company_entity_resolution/entity_review_queue.csv`.

**District rules** (`src/profiling/build_gcd_rules.py`) are extracted from
each district's adopted rules PDF. Every published field carries the rule
section and a verbatim quote, and the build re-extracts the PDF text and
drops any field whose quote it cannot find. A missing field means "not
established from the rules", never "no rule".

**Location-error flag.** One sidebar setting, on by default, excludes
reports TWDB marks with `LocationError=1` (about 0.3%) on every page, so the
same question gives the same answer everywhere.

**Lag-fair comparisons.** Year-to-date figures, company momentum and the
What's New page compare a recent window with the same window a year earlier,
counting only reports already filed by then.

**Dry-hole caveat.** The dry-hole rate uses the driller's "plugged within 48
hours" flag. When one company accounts for 70% or more of an area's dry
holes, the app says so, because one driller's practice (such as plugging
irrigation test holes) can drive the rate.

**Development feasibility** (`src/visualization/feasibility.py`) turns the
verified rules into lot-yield and water-supply estimates. District numbers
come from `data/curated/gcd_feasibility_params.json`, which is hand-derived
from the verified district rule fields and checked against them on every
rules build. State numbers come from
`data/processed/state_rules/state_rules_normalized.json`
(`src/profiling/build_state_rules.py`, which stops if any quote fails).
Usable share of land, people per home and water use per person are labeled,
editable assumptions, not rules. The estimate ignores road layout,
floodplain, septic approval and county rules beyond those cited.

**Septic lot sizes.** State minimums (30 TAC §285.4) are raised by county
parameters in `data/curated/ossf_local_params.json`, hand-derived from the
verified county fields and checked against them on every
`build_ossf_rules.py` run. Some counties also cap gross density (Gillespie,
Kendall, Blanco, Bastrop). Hays varies by Edwards Aquifer zone and treatment type; the app
shows the smallest case with a caution. Comal's figures come from a 2016
archived order and may have been superseded. County orders apply outside
city limits only.

Covered counties (26): Bandera, Bastrop, Blanco, Brazoria, Burnet, Caldwell,
Comal, Ellis, Erath, Gaines, Gillespie, Guadalupe, Hays, Hood, Jack,
Johnson, Kendall, Kerr, Lubbock, Montague, Montgomery, Parker, Randall,
Waller, Williamson, Wise. Kerr's 10-acre private-well figure is Headwaters
GCD Rule 5 as cited in the county's order. Scanned orders were re-checked
with a page-image OCR pass; no lot-size rule was missed by the original OCR.
