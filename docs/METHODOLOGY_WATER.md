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
