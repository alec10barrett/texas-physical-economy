# How we judge water on a tract

These are the rules behind the water cards ("Can I get water?", "Is the
water safe to drink?", "Will the water last?"). Every number below lives in
`config/water.yaml` with its source, or is marked as our own judgment.

## Well yield {#yield}

A home needs roughly 5–10 gallons a minute. New York's health department
recommends at least 5 for a private well, and University of Nebraska
extension cites about 10 for peak use in a two-bath home. Texas sets no
household minimum.

If the typical (median) yield drillers reported nearby is under 5, the card
turns yellow and says so. A low-yield well can still work with a storage
tank that fills between uses, but get a yield test before closing.

Comparisons with the rest of Texas read in the direction that matters. For
example, "lower yield than 97% of Texas water-supply wells", not "higher
than 3%".

## Small samples {#small-samples}

Below 20 nearby driller reports, a couple of unusual wells can move the
typical depth, yield and dry-hole rate a lot. Below that count:

- We say "limited data" and suggest asking a local driller.
- A private-well answer can't be green on these numbers alone.
- The dry-hole rate is shown as a count with a 90% range (Wilson
  interval), e.g. "0 of 12 (0%; likely 0–18%)", not compared with the
  statewide rate.

20 is our judgment, not a published standard.

## Which aquifer {#which-aquifer}

Driller reports don't record which aquifer a well draws from. The Texas
Water Development Board's Groundwater Database (GWDB) does, for the wells
it tracks. So we estimate it:

1. Take the depths of nearby driller-reported wells. The depth window runs
   from half the 25th percentile to 1.5 times the 75th percentile.
2. Find GWDB wells within 10 mi drilled to depths in that window.
3. Any aquifer that at least 1 in 4 of those wells taps counts, if there
   are at least 2 such wells. "Other" and "Unassigned" don't count.

Lab samples and monitored water levels then come from that aquifer only.
Samples from other aquifers are shown as context, because a shallow well
doesn't draw from a deep aquifer below it.

If we can't tell the aquifer, we use all nearby samples and say so.

## Water quality {#water-quality}

We use the latest lab result per GWDB well within 10 mi, since 1990. Every
result shows how many wells were sampled, the sample years and the
aquifer.

- **Fewer than 5 sampled wells:** "limited data — test the water".
- **At least 1 in 5 over a limit:** "test for it", with the count, e.g.
  "2 of 8 sampled wells".
- **Half or more over a limit, with at least 10 wells sampled:** "plan on
  treatment". Only then do we say nearby wells "often" exceed.

## Monitored wells {#monitored-wells}

One rule drives both the card and the chart:

- TWDB-monitored wells within 10 mi, in the matched aquifer.
- **Trend:** needs at least 3 wells measured in both 2001–2010 and
  2017–2026.
- **Chart:** shows wells with at least 8 readings since 2000.

Wells in other aquifers are counted and named, but not used.

The trend call: falling = typical change at least 5 ft deeper and at least
65% of wells declined; rising = the reverse; steady = typical change under
5 ft and under 65% declined. Anything else is mixed.

## New-well reports {#new-well-reports}

Driller reports record one water level per well, taken when the well was
finished. Each year's reports are different wells, so their median moves
when drilling goes deeper, shallower or to other spots, even if the water
table hasn't moved. They are not a monitoring record. Monitored wells (the
same wells measured again and again) stay the basis for "Will the water
last?".

Three numbers can appear, and they measure different things:

- **Typical depth to water** (e.g. "about 53 ft"): the median water level
  in all nearby driller reports for the selected years (default 2001 to the
  latest year), at the time each well was finished. Not a current reading.
- **New-well change** (e.g. "42 → 74 ft"): the median in the first 5
  report years vs the last 5 (2001–2005 vs 2022–2026 by default). The
  selected years must span at least 10 (last minus first), and each window
  needs at least 10 reports with a water level.
- **Monitored change** (e.g. "about 2 ft deeper"): see Monitored wells.

When the new-well median moved at least **15 ft** and differs from the
monitored change by at least 15 ft, the "Will the water last?" card says so
in the same place as the monitored trend. It says the gap doesn't mean the
water table moved that much, explains that the new-well figure tracks where
and how deep people drill, and notes when newer wells were also drilled
deeper (or shallower). With no monitored trend, it says the change could
mean falling (or rising) levels or a shift in where people drill, and that
we can't tell which. The card's status is not changed by new-well reports.

15 ft is our judgment, not a published standard: monitored wells count
5 ft as a real move, and new-well medians mix different wells, depths and
spots, so we want three times that before saying they tell a different
story. Values live in `config/water.yaml` under `new_wells`.
