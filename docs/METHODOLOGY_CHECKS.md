# How the Land check decides what to flag

These are the rules behind the colored statuses and the one-line verdict.
None of them is a published legal standard. Each is our own assumption,
chosen to flag real concerns without crying wolf, and each is listed with
its value in the table on this page. Where the evidence is thin, we say
"check" or "not enough data" instead of "problem".

## When a parcel record can't be trusted {#parcel-record}

We count homesites from the tract's size. If the size itself looks wrong,
we say so and wait for you to enter the acreage rather than count from it.
We treat a parcel record as wrong when:

- The acreage on the appraisal record and the area of its mapped outline
  differ by more than three times. One of them is wrong, or the outline
  covers only part of the record.
- The record claims 1,000 acres or more but the appraised land value is
  under five dollars an acre.
- The mapped outline is bigger than any real Texas tract.

A point that isn't inside any parcel (open water, a road or right-of-way,
or land the parcel map doesn't cover) is not a tract check. We say so, hide
the cost estimate, and don't judge road frontage from a bare point.

## Flood and the building site {#flood-verdict}

Floodplain share alone doesn't tell you whether you can build. We look for
the best building area on the tract: ground under 15% slope, outside the
100-year floodplain, large enough for a house, a well and a septic system
(at least one acre, or half of a very small tract).

- Floodplain is a possible deal-killer only when at least half the tract is
  in it and no such building area exists.
- Any other amount of floodplain is "check", and the card says how big the
  flood-free building area is.
- A share under half a percent is shown as "less than 1%", never "0%".

## Septic soils {#septic-soils}

The soil survey rates each soil for a conventional drain field, and some
areas have no rating at all.

- If the survey rated less than half the tract, we don't judge the septic
  outlook from it. We say how much is unrated and point you to the county's
  authorized agent for septic.
- We call soils "workable" only when at least half the tract is rated fair
  or good.
- Inside city limits we don't assume septic: the city may have sewer, so
  the card says to ask.

## Near a county line {#county-line}

A tract near a county line may continue into the next county. Each county
has its own appraisal district, rules and septic authority. We check the
county at points about 300 meters (a quarter mile) north, south, east and
west of the point, using the Census Bureau's geocoder, and say so when a
neighboring county is that close. This looks at the point, not the whole
outline of a large tract.

## Dry holes in small samples {#dry-holes}

The share of nearby wells that came up dry is a rate from a sample, and a
small sample can swing it. We flag dry holes as "more common than usual"
only when two things hold: the local rate is at least one and a half times
the statewide rate, and the range the sample supports (a 90% confidence
interval) lies wholly above the statewide rate. Otherwise we show the rate
with its range and say it isn't clearly different from the state, so two
places with nearly the same wells don't get different colors because one
sample landed at 3% and the other at 2%.
