# Rule and threshold changes: 2026-12-01 data-quality review

These are the changes from the review of the Falls County test tract (lat
31.3410, lon -96.7900, parcel 50699). Each row says whether a value is
**cited** (from a source) or an **assumption** (our judgment).

Values are in `config/water.yaml` and `config/lots.yaml`, with method notes
in `docs/METHODOLOGY_WATER.md` and `docs/METHODOLOGY_COSTS.md#lots`.

## Water supply (#1, #6)

| Rule | Before | After | Basis |
|---|---|---|---|
| Household need | Text only ("a home needs roughly 5–10 gpm"), never checked | 5–10 gpm (`yield.household_need_gpm`) | Cited: NY DOH fact sheet #2 (≥5 gpm); UNL extension G2149 (~10 gpm peak) |
| Low-yield rule | None | Median nearby yield < 5 gpm → water card 🟡, with a storage tank / deeper well / yield test warning, and listed as a risk | Uses the above |
| Percentile wording | "Yield: higher than 3% of Texas wells" | Below 50% reads as low: "lower than 97%"; "shallower than" for depth | Wording only |
| Small-sample threshold | None (estimates shown from 10 reports) | < 20 reports → "limited data" note; a private-well card can't be 🟢 on its own (`samples.min_reports`) | Assumption |
| Dry-hole uncertainty | "+X pts vs Texas" at any n | Under 20 wells: "k of n (likely lo–hi%)", no comparison with Texas; ≥ 20 wells: unchanged | Cited method: 90% Wilson score interval (`samples.interval_z` = 1.645) |
| High dry-hole flag | Ratio ≥ 1.5× Texas → 🟡 | Unchanged, plus "small sample, could be chance" under 20 wells | Unchanged |

## Water quality (#2)

| Rule | Before | After | Basis |
|---|---|---|---|
| Wording | "Plan on treatment" when ≥ 20% exceeded, at any n | Scales with sample size; see the three rows below | Assumption |
| Minimum sample | None | < 5 sampled wells → "limited data — test the water" (🟡 if any exceeded, ⚪ if none) (`quality.min_wells`) | Assumption |
| "Test for it" | — | ≥ 20% over a limit (`quality.flag_share`, unchanged value) → 🟡, with the count shown, e.g. "2 of 8 sampled wells" | Assumption (value unchanged) |
| "Often" / "plan on treatment" | Checklist always said "often exceed" | Only when ≥ 50% exceeded and ≥ 10 wells were sampled (`quality.often_share`, `quality.often_min_wells`) | Assumption |
| Shown with every result | Count and share only | Count, sample years and aquifer(s) | — |
| Which samples | Every GWDB well within 10 mi | Only the matched aquifer; other aquifers appear as one context line | See #3 |
| Sample window | Since 1990 | Unchanged; the years are now shown | Unchanged |

## Aquifer matching and monitored wells (#3)

**Finding corrected:** TWDB driller reports have no aquifer field. Only
0.6% (4,490 of 716k) link to a GWDB well record, so we estimate the
aquifer from well depths.

| Rule | Before | After | Basis |
|---|---|---|---|
| Depth window | None | 0.5 × P25 to 1.5 × P75 of local driller-reported depths (`aquifer_match.depth_window`) | Assumption |
| Aquifer counts if | — | ≥ 25% of the GWDB wells within 10 mi in that window tap it, with ≥ 2 such wells and ≥ 5 local driller depths. "Other" and "Unassigned" never count | Assumption |
| Monitoring rule (card) | ≥ 3 wells measured in both periods, within 10 mi, any aquifer | Same numbers, matched aquifer only | Values unchanged |
| Monitoring rule (chart) | ≥ 8 readings since 2000, any aquifer | Same, matched aquifer only. The card and chart now call one function, the rule text is on both, and other-aquifer wells are counted and named | Values unchanged |
| No match | — | All samples and levels are used, with "we couldn't tell which aquifer" shown | — |

New data file: `data/processed/water_context/gwdb_wells.csv` (aquifer,
depth and use per GWDB well, with no owner or driller fields). Build it with
`build_water_context.py --wells-only`.

## Electric (#4)

**Finding confirmed:** Entergy Texas is in MISO and serves about 27 Southeast
Texas counties, not Falls.

| Rule | Before | After | Basis |
|---|---|---|---|
| Source | HIFLD territories (whole-county shapes) | PUC of Texas certified service-area layers (co-op, investor-owned, municipal). HIFLD is used only when PUC returns nothing, and is labelled | Cited: PUC GIS (labelled "unofficial" by PUC) |
| ERCOT retail-choice note | Any investor-owned utility | Only an investor-owned utility whose PUC grid field includes ERCOT | Cited: PUC grid field |
| Caveat | "Whole-county shapes" | "PUC calls these maps unofficial"; overlapping areas → "ask each provider" | — |
| "Inc.." | Bug | Fixed | — |

## Source dates (#5)

**Finding partly corrected:** the datasets are current (newest driller
report 2026-11-25; TWDB updates nightly). Each source now shows both dates:
"newest report 2026-11-25; fetched 2026-11-29", "TWDB published 2026-11-27;
fetched 2026-11-30", or "checked live" for live services.

The water card says when the nearby reports were filed (e.g. "filed
2020–2025"). The PDF's "data as of" uses the newest report.

## Homesites (#7)

| Rule | Before | After | Basis |
|---|---|---|---|
| Output | "Up to N" | A range, "about L–N", with the assumptions listed. N is unchanged | — |
| Roads/ROW (high end) | 15% | 15% (now stated on the card) | Assumption (existing default) |
| Roads/ROW (low end) | — | 25% (`roads.share_of_land.high`) | Assumption |
| Engineered-septic lot (low end, when soils ≥ 50% very limited, Edwards recharge, or soils unknown) | Not modeled | A square lot fitting a spray area of 300 gpd ÷ 0.035 gal/sq ft/day = 8,571 sq ft. The spray area is ≥ 100 ft from the well and ≥ 20 ft from lot lines; the well is ≥ 50 ft from lot lines. Result: 1.25 acres. It applies only when larger than the rule-minimum lot | Cited: 30 TAC §285.91(3) Table III (240–300 gpd, 3 BR); §285.90(1) via AgriLife L-5303 Fig. 2 (0.035–0.115); §285.33(d)(2)(E) (area = Q/rate); §285.91(10) Table X (100 ft, 20 ft); 16 TAC §76.100 (50 ft) |
| Well-to-drainfield | 100 ft (Table X) | Unchanged | Cited |

The low end is cautious on purpose. It uses the lowest spray rate in
Texas, and drip or low-pressure systems need less room.

## Effect on the 12 regression sites

- **Galveston:** arsenic goes from "plan on treatment" (🔴) to "limited
  data" (🟡), and its deal-killer count drops from 2 to 1.
- **Georgetown:** water quality goes from 🟢 to 🟡 (dissolved solids in the
  matched Trinity samples).
- **Seguin:** water quality goes to ⚪ (no samples from the matched
  Carrizo-Wilcox).
- **Lake Buchanan:** the trend goes from 🟡 to ⚪ (too few monitored wells in
  the matched aquifers).
- **Austin:** the trend goes from "slipping" to "falling".
- **Electric:** names change at 11 of 12 sites.
- **Homesites:** ranges at 4 sites.
