# How we estimate the cost to make a tract buildable

This is the cost of getting one homesite ready to build on: water, septic,
power, a driveway, any flood or slope work, a boundary survey, and a
cushion for surprises. It does not include the house.

These are planning estimates from public records and published price
guides, not quotes. Every price we use is listed, with its source, in the
cost assumptions table on this page.

## The headline number {#headline}

Each line below is a range: a low price and a high price for that item at
this site. We read each range as "about 1 in 10 jobs cost less than the low
end, and 1 in 10 cost more than the high end."

To get the headline, we simulate thousands of possible totals, letting each
line land anywhere in its range, and add a 10-20% contingency each time. We
then report:

- **Typical:** the middle total (half the simulated totals are lower, half
  are higher).
- **Likely range:** the 10th to 90th percentile of the simulated totals.

This range is narrower than adding up every low price and every high price.
It's very unlikely that every item comes in at its cheapest, or at its most
expensive, on the same project. The simulation uses a fixed starting point,
so the same tract always gets the same numbers.

## Confidence {#confidence}

Every line, and the total, carries a confidence:

- **High:** based on plenty of data from this exact area. For example, the
  well price uses depths from 30 or more nearby driller reports.
- **Medium:** based on a fact we know about this tract (its soils, slopes or
  road frontage), priced with a published range.
- **Low:** an important fact isn't public or didn't load, so the range is
  wider. Examples: where the nearest power line runs, a utility's tap fees,
  or a slope check that didn't load.

The total's confidence is the lowest of its lines. Missing information never
turns into $0: it widens the range and lowers the confidence.

## The building spot {#building-spot}

Driveway, power and site work depend on where the house goes, so we first
find the best building spot:

1. Within the tract, we mark every patch of ground that is under 15% slope,
   using USGS elevation data, and outside FEMA's 100-year floodplain.
2. We find the largest connected area of that ground. It has to be at least
   a quarter acre, room for a house, a turnaround and a septic area.
3. Within that area, we pick the point closest to a mapped public road.

If no such area exists, we say so, and price steep-site work or fill
instead.

This is a coarse screen, not a surveyed building envelope. It does not
subtract recorded pipeline easements, map the exact septic field or well
setbacks, or establish legal access. USDA septic ratings are tract-level
indications; a licensed site evaluator must test the actual proposed house
and drain-field area. Confirm the selected area, boundaries and easements
with a surveyor, and confirm flood requirements with the county.

## Water

- **Utility area:** if a public water system's service area covers the
  tract, we price a connection: the tap fee and possible line-extension or
  impact fees. Each utility sets its own fees, so this is Low confidence.
  Ask the utility.
- **Otherwise, a private well:**
  - **Depth:** the middle half of well depths that drillers reported nearby.
  - **Shallowest depth priced:** at least the typical depth to water plus a
    working water column. Shallow wells in creek valleys can make an area
    look cheaper to drill than it really is for most sites.
  - **Price:** drilling and casing per foot, plus a pump, pressure tank,
    electrical hookup and the line to the house.
  - **Thin data:** with too few nearby reports, we use statewide well depths
    and mark it Low.

  The Land check compares the private-well water component with the public
  connection path when a system-reported service area is mapped. A service
  area does not prove a nearby main, capacity or approval. The displayed
  utility connection range is a low-confidence statewide placeholder, not a
  current utility quote; ask the provider about fees, capacity and any line
  extension. Nearby well reports and the well cost range likewise do not
  guarantee yield or water quality at the proposed site.

### Utility connection fee research

The statewide utility-connection range is a temporary planning range, not a
quote. To build better evidence, a local fee collector fetches only the HTTPS
sources listed in the curated registry. It preserves each downloaded
document and its SHA-256 hash, then extracts fee-like amounts with their page
and text context into a candidate table.

These are **candidates for human review**, not confirmed fees. The initial
source is a PUCT FAQ with general water-supply-corporation membership-fee
guidance, not a current tap-fee quote. Its published Last-Modified date is
2014, so it is only a parser/reference check. Add utilities' publicly
accessible tariff documents or PUCT filings to the registry as they are
identified. Check the effective date, meter size, whether the charge is
refundable or recurring, and whether it covers only a tap or also a main
extension. Exclude monthly usage charges from the one-time connection
estimate.

The collector never edits the live cost assumptions or changes app
estimates. Review verified observations against the current range and update
the assumptions manually, with the source and scope recorded. A tariff's
listed fees alone do not price a line extension; that requires site-specific
utility information and remains unpriced unless a source supports it.

## Septic {#septic}

USDA soil maps rate each soil for septic drain fields. We price a
conventional system unless half or more of the tract's soil is rated "very
limited." In that case, or on the Edwards Aquifer recharge zone, we price an
engineered system (aerobic, drip or low-pressure dosing).

If the soil maps didn't load, or rated less than half of the tract (the rest
is "not rated"), the range covers both kinds, and we say how much of the
tract is unrated. We call soils "workable" only when at least half the tract
is rated fair or good.

Inside city limits the lot may be on city sewer, so we don't price a septic
system or its yearly upkeep as if sewer weren't available. The cost box
lists "sewer or septic" under "not priced", with the typical engineered
septic cost for comparison, and says to ask the city. A licensed site
evaluator's soil test decides the system.

## Electric

We price a power line from the road to the building spot, using the same
route as the driveway, plus typical co-op new-service fees.

This stays Low confidence. Utilities don't publish where their
neighborhood lines run, so the nearest line may not be along the road. If
the provider has to extend its lines to reach the tract, that cost is
listed as "not priced" rather than guessed. Ask the provider for a quote.

## Driveway {#driveway}

- **Length:**
  - **When we found a building spot:** the straight-line distance from it to
    the nearest mapped road. Driveways rarely run straight, so the high end
    allows up to 30% more.
  - **When no public road is mapped touching the tract:** a typical range
    (50 to 1,000 feet), at Low confidence. TxDOT's map doesn't include
    private, ranch and subdivision roads or recorded easements, so the gap
    to the nearest mapped road says nothing about the real access. A new
    road, a longer driveway or an easement purchase is listed as "not
    priced", and the report says to confirm legal access first.
  - **Otherwise** (no building spot found): a range based on the tract's
    size, capped at the typical range, at Low confidence. We don't price a
    driveway to the far side of a large tract.
- **Price:** gravel, per foot, at a typical 12-foot width.

## Flood {#flood}

- **Any of the tract in the 100-year floodplain:** we include an elevation
  certificate. Lenders and counties often ask for one.
- **No flood-free building spot:** we add fill or a raised foundation, and
  flood insurance under yearly costs.
- **No FEMA flood map for the area:** we include an elevation certificate at
  Low confidence. Unmapped does not mean safe.

## Slopes {#slopes}

- **The building spot is on flat ground:** basic grading.
- **No flat area big enough:** steep-site work (cut, fill and compaction,
  or a stepped foundation).
- **Slope data didn't load:** the range covers both, at Low confidence.

The land card says which side of the tract the steep ground is on only when
at least `steep_side_share` of it lies in that half of the tract (split at
the tract's center). This is our assumption, not a published rule;
otherwise the card says the steep ground is spread across the tract.

## Existing buildings {#existing-buildings}

The appraisal roll splits market value into land and improvements. When
the improvement value is at least `improvement_value_min`, we assume a house
is probably already there (our assumption; barns and sheds usually appraise
lower) and label the estimate as the cost of building a new home. We never
infer buildings from market value alone.

## Survey {#survey}

A boundary survey, priced by the tract's size: city lot, rural acreage, or
100 acres and up. If we don't know the size, the range covers all three.

## Contingency

10-20% on top of everything else. Buyers rarely have a soil report or
house plans yet, and price guides suggest a larger cushion when those are
missing.

## Every year

- **Septic upkeep:** a maintenance contract for an engineered system (Texas
  requires one), or pumping a conventional tank every few years, shown as a
  yearly average.
- **Flood insurance:** shown only if there's no flood-free place to build.

## Lots by road frontage {#frontage}

Next to the lot count based on acreage, we show a rough count based on
road frontage, for splitting the tract without building new roads:

- **Frontage:** the length of the tract's boundary within about 30 m of a
  mapped public road. Lot lines usually sit at the edge of the road
  right-of-way.
- **Per-lot frontage:** county rules vary. Austin County requires 50 ft of
  street frontage per lot, and Fayette County requires lots at least 170 ft
  wide. We show a range using 50-170 ft per lot.
- **Big lots can't be narrow strips:** 50 ft per lot suits town-size lots.
  When the lot size is larger (a 1.5-acre minimum, say), frontage per lot
  is at least the square root of the lot's area divided by 3, so no lot is
  more than 3 times as deep as it is wide (1.5 acres needs about 148 ft).
  The 3-to-1 limit is our assumption, not a published rule.

Building an internal road can add frontage, but that means a platted
subdivision. Check your county's subdivision rules.

## How many homesites {#lots}

We show a range of homesites on private wells and septic, not one number.

- **High end:** the largest count the rules allow: the biggest of your
  target lot size, the septic minimum lot (30 TAC §285.4) and any
  groundwater district minimum. It keeps 15% of the land for roads and
  drainage.
- **Low end:** two more cautious assumptions.
  - **Roads:** 25% of the land goes to new roads and right-of-way, as in a
    subdivision that builds internal roads.
  - **Engineered septic:** if the soils point to an engineered system
    (half or more rated "very limited", or the Edwards recharge zone), or
    weren't checked, each lot must fit a spray area. We size it for a
    3-bedroom home: up to 300 gallons a day (30 TAC §285.91(3) Table III)
    at the lowest spray rate in Texas, 0.035 gallons per square foot per
    day (§285.90(1)). That's about 8,600 sq ft.
  - **Separation distances:** the spray area stays 100 ft from the well and
    20 ft from lot lines (§285.91(10) Table X). The well stays 50 ft from
    lot lines (16 TAC §76.100). On a square lot that takes about 1.25
    acres.

Drip and low-pressure systems need less room, and western Texas allows a
higher spray rate, so the low end is cautious on purpose. A licensed
designer, the county's plat rules and the road layout decide the real
number. The 15% and 25% road shares are our assumptions.

## Asking price {#asking-price}

You can enter the listing's asking price. We never look it up: listing
sites don't offer a licensed data feed, so the price is whatever you type
(or put in an asking price column in Batch & compare).

- **Price per acre:** asking price ÷ tract acres.
- **Price per buildable acre:** asking price ÷ buildable acres, the tract
  minus the flood zone, steep slopes and pipeline easements.
- **Effective cost per homesite:** (asking price + cost to make buildable ×
  homesites) ÷ homesites, which is asking price ÷ homesites + the typical
  cost to make one homesite buildable. We show a range across the homesite
  range on wells and septic. It is not shown when buildings are already on
  the tract.
- **All-in for one home:** asking price + the typical cost to make one
  homesite buildable.

The homesite counts and build costs are estimates (see Lots and the cost
sections above), so these figures are too. The price is part of the share
link so the report reproduces.
