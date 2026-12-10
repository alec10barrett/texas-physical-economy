# Accuracy audit: what was fixed (2026-12-10)

The first 50-tract audit (`SUMMARY.md`) found misleading and wrong results.
This page records what changed, what the second run showed, and, just as
important, what it does not prove. Raw results: `results_after_fixes.csv`
and `.json` (the first run is kept in `results.csv` and `before/`).

## Result

| | First run | After fixes |
|---|---|---|
| Overall verdict "possible deal-killer" | 29 | 7 |
| Overall verdict "some items to check" | 21 | 39 |
| Overall verdict "couldn't check / unknown" | 0 | 4 |
| Cards graded wrong | 7 | 0 |
| Cards graded misleading | 52 | 1 |
| Cards graded overconfident | 36 | 0 |
| Cards graded correct | 94 | 110 |
| Cards graded plausible but unverified | 515 | 593 |

**Read this carefully.**
- The verdicts spread out. All 50 were "possible deal-killer" or "check"
  before; the 7 remaining deal-killers are 100% floodplain with no building
  site, no buildable ground after floodplain and pipelines, or protected
  habitat (see "Judgment calls").
- The cleaner grade counts are mostly the result of the specific problems
  being fixed, **but** they also depend on my own grading. About 600 of the
  704 rows are "plausible, unverified", which means no independent source
  contradicts them, not that they are right. Flood, soils, pipelines,
  wildfire, habitat, minerals, wells and water quality still have no second
  source here. Do not read "0 wrong" as "no errors".
- I also changed the audit's own automated checks so they accept the new,
  correct wording ("Ask the city", "sources disagree", "that's a ceiling",
  "parcel record looks wrong", "couldn't check"). Without that they graded
  good fixes as failures. The change is in `tests/accuracy/checks.py` and
  can be reviewed there.
- 77 hand grades were re-written against the new wording. Each records the
  headline it was written for, so a later wording change marks it stale
  instead of silently reusing it.

## The ten findings

| # | Finding | Result | Commit |
|---|---|---|---|
| 1 | A point with no parcel, or a contradictory record, shown as a buildable tract | Fixed: verdict says it isn't a tract check, cost box hidden, absurd parcels (a 31,139-acre polygon at $23k) refused | ad920de |
| 2 | A road missing from TxDOT's map became a red "problem" and a large cost | Fixed: "check", "confirm legal access", driveway and power priced from a bounded typical length at Low confidence | 6613c17 |
| 3 | Verdict ignored "no data"; floodplain share called a deal-killer | Fixed: counts checks with no data; floodplain is a deal-killer only with no flood-free building site | 284db31 |
| 4 | "Too small for a homesite" misfired | Fixed: split into no buildable ground, a single lot, right at the minimum | d01c2b9 |
| 5 | Septic "workable" on unrated soils; "engineered septic" for in-city lots | Fixed: unrated soil reads "no septic rating"; in-city lots ask about sewer | 92ca451 |
| 6 | County and parcel identity | Mostly fixed: Census county cross-check, county-line warning, parcel snap disclosed, acreage source stated. Parker/Wise still disagree (disclosed, not resolved) | 3864909, 946dcb5 |
| 7 | Public water claims from big service-area shapes | Fixed: "service area covers this point; ask whether a line reaches the tract"; institutional systems excluded | f796194 |
| 8 | "Set by Houston's zoning" (Houston has none) and the Galveston ETJ error | Fixed: neutral land-use wording; city limits cross-checked against Census; sources that disagree say so | 2c8d801 |
| 9 | Homesite counts led with no caveat | Fixed: "that's a ceiling: ..." in the headline | 8092832 |
| 10 | Smaller items (road names, 3% vs 2% dry-hole flip) | Fixed | 7f1f40e |

## Problems the re-run found

These came from the second audit run, not the first.

- **The parcel service returned empty answers about half the time.** On
  2026-12-10 the TxGIO parcel service answered 19 of 28 identical queries
  with an empty list (valid JSON, no error), so ordinary tracts read "not
  inside a parcel". The app now re-asks, then requires a known-parcel check
  point to answer every time; otherwise it says it couldn't check
  (35aac14). A failed parcel lookup now also hides the cost box (d4d8f0b).
- **One slow, irrelevant lookup broke half the reports.** The new USGS
  open-water check ran on every report (10-25 s, sometimes a 502), and its
  failure showed as "1 check couldn't run" in 22 of 50. It now runs only
  for a point with no tract outline (be953a3).
- **"Plan on treatment" was a "possible deal-killer".** Its own text says
  treatment costs a few thousand dollars. It is now a "check" (4a76ef8).
- **Stale grades.** Hand grades were keyed by tract and card, so old grades
  stuck to new wording and the "wrong" count rose from 7 to 11 on text that
  no longer existed. Fixed in the audit tooling (55b900b).

## Judgment calls for the owner

- **Protected habitat** still shows as a "possible deal-killer" on two
  Bastrop tracts. Critical-habitat designation does not by itself bar
  building on private land, but listed species (such as the Houston toad)
  carry take restrictions that can need permits. I left it as is rather
  than guess; a biologist or USFWS should say.
- **Seven remaining deal-killers** are justified by the evidence the app
  has: 100% floodplain with no building site (Galveston West, Brazoria,
  Bolivar Peninsula), no buildable ground after floodplain and pipelines
  (Cherokee/Anderson), 74% floodplain at Highland Haven, and the two
  habitat tracts.

## Not fixed, and why

- **Galveston West city limits.** The app now says the sources disagree and
  to ask the city. Census and the City of Galveston's own GIS both say
  inside the city; the app does not pick a side.
- **Parker/Wise county.** The parcel says Parker, Census says Wise. The
  report says so twice. Which is right is not established.
- **A point in a lake.** The verdict and cost box say it is not a tract
  check, but point-based cards (power, road) still show. This run was
  recorded during the parcel outage, so the healthy open-water path has not
  been re-checked.
- **OpenStreetMap road fallback.** Its Overpass service returned 502 for
  some tracts, so "no public road mapped" can mean the fallback was
  unavailable, not that no road exists.
- **Cost ranges** were checked only for internal consistency.
- **ETJ** was verified for Houston and Galveston only.
- **Two tracts' final results** (lake, Coryell) are affected by the parcel
  outage and should be re-run when TxGIO is reliable.
- **TxDOT's roads layer says it may not be used commercially.** This is a
  licensing question, not an accuracy one, and is in `docs/legal/`.

## Re-running

```
export PYTHONPATH=src:src/visualization TPEO_PARCEL_EMPTY_RETRIES=8
python tests/accuracy/run_audit.py --shard 1/3 &   # also 2/3 and 3/3; wait
python tests/accuracy/run_audit.py --resume        # retries failed lookups
python tests/accuracy/run_audit.py --extras        # county-line probe
python tests/accuracy/run_audit.py --build --out-suffix _after_fixes
```

The retry setting lets the audit run while the parcel service is flaky.
Edit `tests/accuracy/grades.csv` to change a grade and run `--build` again.
