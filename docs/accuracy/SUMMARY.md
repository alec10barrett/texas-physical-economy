# Accuracy audit: first run (2026-12-03)

50 tracts across Texas were run through the Land check and every card was
compared with independent sources and with what is known about the place.
Raw results: `results.csv` (one row per tract and card), `results.json`
(full outputs; no owner names or addresses). Tract set and the expectations
used: `tests/accuracy/tracts.yaml`. Hand-written grades with reasons:
`tests/accuracy/grades.csv`. Re-run: `tests/accuracy/run_audit.py` (about
30–35 minutes; see "How to re-run").

This page is the audit's own account of what it found. Findings marked
**(verified)** were re-checked against the code by the person fixing them;
the rest are the auditor's reading and were confirmed or corrected during
the fix pass. **See `FIXES.md` for what changed and the second run's results;
this page describes the first run only.**

## Headline

- **No false all-clear was found.** No tract got "No red flags found". Of the
  50, 29 were rated "possible deal-killer" and 21 "some items to check".
- **But the verdict barely discriminates.** Most tracts, from a Hill Country
  ranch to a prison tract in a floodplain, land in the same two buckets, and
  several "deal-killers" come from missing map data rather than from the land.
- Grades across 704 tract-card rows: 94 correct, 515 plausible but
  unverified, 36 overconfident, 52 misleading, 7 wrong. Only 74 rows were
  graded by hand; the rest use the rules in `tests/accuracy/grading.py`, and
  the default rule never grades a card "correct" just for looking sensible.
- The sample is 50 stress-weighted tracts (roughly one per county), so counts
  like "12 of 50" are not Texas-wide rates.

## What agreed with independent sources

- County: 38 of 50 matched the Census county cleanly (the rest are the cases
  under "County and parcel identity" below).
- City limits: 49 of 50 matched Census incorporated places. The miss was
  Galveston (see below).
- Electric provider and grid: all 11 expectations matched.
- Groundwater district names: 16 of 17 matched. The 17th was an error in the
  audit's own expectation (Andrews County is not in Permian Basin UWCD); it
  was removed and noted in `tracts.yaml`.
- No NaN, negative, over-100% or reversed-range values. Soil shares sum to 1.
  Lot counts never exceed buildable acres. Tiles agree with their cards.

## Systematic problems, ranked by risk to a buyer

1. **A road missing from the TxDOT map becomes a red "problem", a red verdict
   and a large cost** (12 of 50 tracts). Private, ranch and subdivision roads
   and easements aren't in that map. The cost box then prices the driveway
   and electric line from the straight-line gap to the nearest mapped road
   (one 80-acre tract: typical $259k). Fix: call it "check", say "no mapped
   road", and don't price from an unverified gap.
2. **"Too small for a homesite with its own well and septic" is wrong or
   misleading on 8 tracts.** It fires at the 1-acre default even with public
   water or an existing lot, and on large tracts whose real problem is that
   floodplain or pipelines leave no buildable acres. Fix: separate "no
   buildable ground" from "single existing lot, only matters if you divide
   it", and never use "problem" when public water or a lot of record exists.
3. **The verdict ignores "not enough data" cards.** A 7,777-acre tract with 3
   of 11 cards unknown (including water) reads "No deal-killers found". The
   reverse also happens: a tract is a "deal-killer" on 14% floodplain while
   264 acres are buildable and a flood-free site exists. Fix: mention unknowns
   in the verdict; make "problem" require hard evidence; judge floodplain by
   whether the building site is affected.
4. **Public water and urban handling (13 tracts).** "Probably, X serves this
   area" comes from large service shapes. Tracts with no road frontage show
   only a tap fee, with no line extension. One "public water system" is a
   prison's own system. Private-well lab results show as "problem" on city
   water. Six in-city lots get "engineered septic likely" and a $10–20k septic
   line.
5. **County and parcel identity.** With no parcel, the county comes from
   nearby wells (a Coryell point reported Bell). Five tracts sit 150–300 m
   from a county line and never say the land may continue next door. A
   nearest-parcel snap (3–18 m) is never disclosed. Open water (Lake
   Livingston) is priced as land. A 31,139-acre polygon with a $23k land
   value yields 18,700–26,500 homesites.
6. **City limits and ETJ.** Galveston: the app says "Probably in Galveston's
   ETJ", but Census and the City of Galveston's own GIS both say inside the
   city (TxDOT's polygons lag). ETJ is a distance guess that ignores
   overlapping ETJs and the 2023 release law; it could be checked
   independently only for Houston and Galveston. Houston: the card says "Set
   by Houston's zoning", but Houston has no zoning.
7. **Septic shown as "workable" when the soils are unrated** (Galveston: 0% of
   the soil rated fair or good, 46% very limited, 54% not rated).
8. **Cost box blow-ups and a false source claim.** With no building spot, the
   driveway is priced to the far side of the tract (one tract: up to $353k,
   p90 $880k). "Acres from the appraisal roll" is shown on 7 tracts where the
   acreage is really the mapped outline.
9. **Homesite counts lead with no water or district limit**, for example 4,118
   to 5,831 homesites with water unknown.
10. **Smaller items.** "0% in the 100-year floodplain" printed for 0.17%; a
    floodway sliver on a 0.34-acre lot called a "problem"; road names like
    "27", "150", "Unknown", "Se 1000"; Gillespie "check" vs Kerr "good" for the
    same well situation, flipped by 3% vs 2% dry holes.

## The five worst individual findings

1. **A point in a lake** (`edge_lake_livingston`): the report says "private
   well", power good, "water tests normal" and "~$69k to make buildable".
   With no parcel it should say the point isn't inside a parcel (may be water
   or a road) and hide the cost box.
2. **Septic "workable" while the card's own text says 0% rated fair or good**
   (`gulf_galveston_west`), and "ETJ" when the point is inside city limits.
3. **"Set by Houston's zoning"** (`urban_houston_heights`): Houston has no
   zoning.
4. **A state prison tract** (`gulf_brazoria_2213`): 100% floodplain, 15
   pipelines, yet "public water... may not need a well", "Too small for a
   homesite", and a cost range of $56k–$880k.
5. **County line** (`central_coryell_gcd_out`): the point is in Coryell County
   and the report says Bell, plus four other tracts that never mention the
   county line.

## What could not be checked

- Flood, soils, pipelines, wildfire, habitat, minerals, wells and water
  quality have no second source here, so those cards stay "plausible,
  unverified".
- Groundwater district and aquifer expectations come from general knowledge:
  agreement shows consistency with what is known, not independent proof.
- The USGS elevation check is weak, because the app's terrain also comes
  from USGS 3DEP. It only catches placement errors.
- Cost ranges: only internal consistency was checked.
- ETJ was verified for Houston and Galveston only.
- "Looks good while a lookup failed" could not be tested live in this run.
  Five tracts failed a lookup on the first attempt and passed on the automatic
  re-run; the first-attempt verdict wasn't saved. (The fault-injection tests
  in `docs/FAILURE_VISIBILITY.md` cover this directly.)
- Every bullet was read by hand for only four tracts (Driftwood, Wimberley,
  Blanco, Austin); the rest were read at headline, tile, verdict and cost
  level and machine-checked.

## How to re-run

```
export PYTHONPATH=src:src/visualization
python tests/accuracy/run_audit.py --shard 1/3 &   # also 2/3 and 3/3; wait
python tests/accuracy/run_audit.py --extras        # county-line probe, serial
python tests/accuracy/run_audit.py --build         # rebuild results.csv/json
python tests/accuracy/show.py <tract_id> --checks
```

To change a grade, edit `tests/accuracy/grades.csv` and run `--build`.
