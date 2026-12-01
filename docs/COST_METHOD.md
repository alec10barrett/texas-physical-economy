# How "Cost to make it buildable" is estimated

One homesite: a house site with water, septic, power, a driveway, any flood
or slope work, a boundary survey and a contingency. Every number comes from
`config/costs.yaml`, which records a source URL for each price. The code is
in `src/costs/` and has no Streamlit dependency.

Rules:
- Every item is a range with a High, Medium or Low confidence and a
  "based on" note.
- Missing data widens the range and lowers confidence. It never becomes
  $0, and acreage is never invented.
- The total's confidence is the lowest of its items' confidences.

## Confidence
- **High:** the item is driven by site-specific data with a large sample
  (for wells, at least `well_reports_high` nearby driller reports).
- **Medium:** site-specific data with a thinner sample, or a published price
  applied to a site fact we know (for example, soils rated for septic).
- **Low:** we fall back to generic ranges because the site fact is unknown,
  or the price depends on something public data can't see (distance to a
  power line).

## Water (well)
Depth range = local 25th to 75th percentile of driller-reported well depths.

The low end is floored at the local median depth to water plus the local
25th-percentile water column (well depth minus water level). A well
shallower than that would likely be dry or thin at this site. Before this
fix, valleys with shallow alluvial wells (Real County) priced 69-ft wells
where water typically sits at ~260 ft.

The high end is never below that floor.

With too few local reports, the statewide quartiles are used and
confidence is Low.

Cost = depth × (drilling + casing per ft) + pump, tank and electrical + line
to the house.

## Water (utility)
Inside a public water system's service area we price a connection instead of
a well. Fees are set in each utility's tariff, so this is always Low
confidence.

## Septic
- Conventional when less than `very_limited_share` of the tract is rated very
  limited for drain fields.
- Engineered when at or above that share, or when the tract is on the Edwards
  recharge zone (30 TAC 285.40 requires engineered planning materials).
- When soils weren't checked, the range spans conventional-low to
  engineered-high, at Low confidence.
- Inside city limits, city sewer may be required instead; the septic range
  stays, at Low confidence.

## Electric
Line length isn't public, so we use the driveway-length range: service
usually follows the drive from the road. That length is multiplied by a
per-foot range, plus co-op new-service fees. Always Low confidence.

## Driveway
- **The tract fronts a road:** the length runs from `min_length_ft` to the
  side of a square of the tract's area (house at the far side).
- **No frontage:** the nearest-road distance is added to both ends.
- **Acreage unknown:** `unknown_length_ft` is used, at Low confidence.

## Flood
- Any 100-year floodplain on the tract: an elevation certificate.
- At or above `mostly_floodplain_share`: fill or a raised foundation too,
  plus flood insurance in the annual costs.
- Unmapped tracts get the certificate range at Low confidence.

## Slopes
The slope analysis (USGS 3DEP elevation) runs automatically with every
tract check.
- **Slope data available:** basic grading, or steep-site work when at least
  `steep_share` of the tract is over 15%.
- **Unavailable** (no tract outline, or the USGS service didn't respond): the
  range spans basic grading to steep-site work, at Low confidence.

## Survey
Priced by tract size band. With acreage unknown, the range spans the city
lot low to the rural high, at Low confidence.

## Contingency
A share of the one-time subtotal (low share × low subtotal, high share ×
high subtotal). Its confidence is the lowest of the items it covers.

## Annual
- **Engineered septic:** a maintenance contract.
- **Conventional septic:** pumping cost divided by the pumping interval.
- **Septic type unknown:** both, at Low confidence.
- **Mostly-floodplain tracts:** flood insurance.
