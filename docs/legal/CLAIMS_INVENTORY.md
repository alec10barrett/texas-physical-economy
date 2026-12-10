# Claims inventory

DRAFT. Not legal advice. Every statement a buyer or agent could rely on, where
it appears, how well supported it is today, and the risk. Support ratings
come from `docs/accuracy/SUMMARY.md` (50-tract audit, 2026-12-03: 94 of 704
card rows graded "correct", 515 "plausible but unverified", 36
"overconfident", 52 "misleading", 7 "wrong", before the fixes that were
then merged; **the audit has not been re-run after the fixes**) and
`docs/FAILURE_VISIBILITY.md` (a failed lookup now says "Couldn't check";
a valid-looking empty reply from a partly broken service can still read as
"nothing here"). "Weak" means I would not defend it as written. Line
numbers are on `review-fixes` and will drift.

Rating key: **Strong** = checked against an independent source or by test.
**Plausible** = sensible but unverified. **Weak** = known problems or
unsupported.

## A. Verdict and status wording

| Claim | Where | Support | Risk |
|---|---|---|---|
| "Looks good" (status pill on any card) | `land_check.py:53`; `pdf_report.py:48` ("LOOKS GOOD") | Plausible at best. Flood, soils, pipelines, wildfire, habitat, minerals and wells had no second source in the audit. A partly broken service can return a valid-looking empty reply that reads as good (FAILURE_VISIBILITY "Limits that remain"). | **High.** The words are a conclusion about a specific property. A buyer who skips a survey because of a green pill is the DTPA / negligent-misrepresentation fact pattern. Weak. |
| "No red flags found in public records." (overall, all cards good) | `verdict.py:116` | The audit found no false all-clear (none of the 50 tracts got it), so it is **untested in practice**. Scoped to "public records", which helps. | Medium-high. Still reads as an all-clear. Consider removing the "good" overall tier. |
| "No deal-killers found, but N items to look into" | `verdict.py:106-108` | Audit: verdict "barely discriminates"; 29 of 50 tracts were "possible deal-killer" and 21 "some items", often from missing map data. Fixed to mention unknown/failed checks, not re-audited. | **High.** "No deal-killers" is the phrase most likely to be quoted back. Weak. |
| "N possible deal-killers - look closely before you buy" | `verdict.py:99-101` | Several earlier "deal-killers" came from missing map data (road absent from TxDOT map) rather than the land. Rules were tightened afterward. | Medium. False alarms cost sellers and agents deals (disparagement of a listing if shared). |
| "Not a clear all-clear: no red flags in the checks that ..." | `verdict.py:112` | Accurate hedging. | Low. |
| "Couldn't check" / "Not enough data" | `land_check.py:56-60` | Strong for the tested fault modes (7 failure modes x 12 services). Live "first attempt" failures were not captured. | Low. This is the protective wording. |

## B. Marketing and landing text

| Claim | Where | Support | Risk |
|---|---|---|---|
| "in 30 seconds" | **Not found in the repository.** It is a line the owner intends to use. | The app builds a report in a "few seconds" (`land_check.py:2781`, PDF); the live checks run longer on a cold cache. Not measured. | Medium. A speed claim is a factual claim under the DTPA and FTC rules; keep it only if measured. |
| "Search an address above ... to screen a specific rural tract for one home" | `land_check.py:2999` | Accurate description. | Low. |
| "whether one tract is worth pursuing for one home"; "not a feasibility approval" | `README.md:117-122` | Accurate; the second half is protective. | Low. |
| "The core water data refreshes itself" | `README.md:47` | Pipeline exists (`docs/PIPELINE.md`); no uptime history. | Low-medium; internal README, but may be public. |
| Sidebar: "Screening estimates from public records, not engineering, geoscience, legal or survey work. Use is subject to the Terms (see Terms & sources)." | `app.py:503-505` | The sentence is accurate, but **the Terms are not shown** unless `SHOW_DRAFT_TERMS` is on; the page shows `docs/DISCLAIMER.md` ("Full terms of service are coming soon"). | **High.** "Subject to the Terms" with no terms to read invites an enforceability argument and a misleading-statement argument. |
| PDF: "Use is subject to the terms of use." | `pdf_report.py:57` | Same gap. | High, same issue; the PDF travels to third parties. |

## C. The cards (what a buyer reads)

| Claim | Where | Support | Risk |
|---|---|---|---|
| "Is the water safe to drink?" (card title; also a plan key) | `plan.py:14`; `land_check.py:290` | Based on lab samples from other, nearby wells in the TWDB database, not this site. Audit: private-well lab results showed as "problem" on city water (now capped at "Look into this" on public water, `land_check.py:300-302`). | **High.** A question that promises an answer about drinking-water safety. Never tested for the property's own well. Weak as a title. |
| "[Utility]'s service area covers this point; ask whether a line reaches the tract" and "Public water: X is mapped as serving this area, so you may not need a well" | `land_check.py:230-262` | Audit: service areas come from large, system-reported shapes (TWDB says they may not show every line); one "system" was a prison's own. The "Probably, X serves this area" wording was replaced; the "may not need a well" line remains. | **High.** "May not need a well" can lead to buying with no water. Hedged ("ask whether a line reaches"), but the opportunity line is not. |
| "Probably with a private well, but nearby data is limited." / "A private well may work; no public water service area is mapped here." | `land_check.py:274-276` | Plausible; based on nearby driller reports (location unverified per TWDB). | Medium. "Probably" is a prediction about water that a hydrogeologist would not make. |
| "A new home well typically costs $X-$Y" | `land_check.py:172` | Published cost guides; only internal consistency checked. | Medium. |
| "The soils look workable for septic." | `land_check.py:430` | NRCS ratings are generalized map units (said in the card). Audit: shown as "workable" with 0% rated fair or good (Galveston); fixed (`land_check.py:393`). Septic design needs a licensed site evaluator. | **High.** Septic feasibility is a regulated determination; "workable" sounds like one. |
| "Probably an engineered septic system" | `land_check.py:412-413` | Heuristic. Audit: six in-city lots got it wrongly. | Medium. |
| "Nothing major found." (land constraints) | `land_check.py:643` | Flood/slopes/pipelines unverified by a second source; empty-answer limit applies. | **High.** "Nothing major found" about floodplain and pipelines is the claim most likely to hurt. FEMA says only an effective-map determination meets NFIP requirements (see ATTORNEY_BRIEF section f). |
| "Little or no oil and gas activity nearby." | `land_check.py:711` | RRC map only. Does not address mineral ownership (card text says minerals are often severed, `land_check.py:671`). | Medium-high. Could be read as "minerals are not an issue". |
| "Fronts a public road: ..." | `buyer_checks.py:282` | TxDOT road map; audit: roads missing from the map made 12 of 50 tracts "problems"; now "check". "Fronts" is a legal-access conclusion. | Medium-high. Legal access is a title/survey question. |
| "Probably in [city]'s extraterritorial jurisdiction (ETJ)" | `buyer_checks.py:344` | A distance guess; verified only for Houston and Galveston; the audit found Galveston wrong in the earlier wording. | Medium. Regulatory status stated as probable. |
| "Outside city limits" | `buyer_checks.py` (city card) | TxDOT polygons lag (Galveston). Census cross-check added. | Medium. |
| "N to M homesites" / "Room for N homesites on wells and septic" | `land_check.py:975, 1050` | Audit: 4,118-5,831 homesites with water unknown; 31,139-acre polygon gave 18,700-26,500. Fixed to hide counts when water/district limit is unknown; not re-audited. These are formula outputs, not subdivision approvals. | **High** for the "split" plan: an agent may quote a count to a buyer or investor. |
| "Typically $X one-time (likely range $A-$B)"; itemized lines; "Not quotes." | `pdf_report.py:263-285`; `land_check.py:1737-1743` | Only internal consistency checked. "Not quotes" is stated. Earlier audit blow-ups (driveway priced to far side, up to $353k; $259k driveway from a road missing in the map) were fixed by hiding or marking Low confidence. | Medium-high. Numbers anchor negotiations. |
| "Cost to make it buildable" (box title) | `plan.py:44`; `pdf_report.py:258` | A modeled estimate of site-prep items. | Medium. "Buildable" is a legal conclusion if read literally. |
| Asking-price tiles: "Price per buildable acre", "effective cost per homesite" | `land_check.py:2285-2370` | Arithmetic on inputs and estimates. States estimates and that the asking price is what the user typed. | Medium. A buyer could use it to justify an offer; an agent could present it as valuation. |
| "A slope-suitable area was found" / "does not prove the tract is unbuildable" | `land_check.py:2089, 2099` | A coarse GIS screen; caption disclaims survey/septic approval (`2178-2181`). | Low-medium; well hedged. |
| "Confirm with the agency", "Ask the county ..." and checklist "Who:" contacts | many, e.g. `land_check.py:267, 1280`; `feasibility_page.py:172` | Contacts come from district/county data (`land_check.py:82`); accuracy of phone/email not verified. | Low-medium. Telling people whom to call is a protective feature; wrong contacts are a nuisance. |
| "Rules ... paraphrased with citations" (district rules) | `docs/TERMS_OF_SERVICE.md` 1.3 | Verification tool exists (`build_gcd_rules.py`); coverage partial (`methodology_page.render_district_coverage`). | Medium. Paraphrasing statutes/rules could be seen as legal information. |
| "It is not a hydrogeologic assessment, a guarantee that water exists" | `groundwater_page.py:1240` | Accurate disclaimer. | Low (protective). |

## D. Disclaimers (the protective claims)

| Text | Where | Notes |
|---|---|---|
| Fixed PDF disclaimer ("Screening estimate ... not engineering, geoscience, hydrogeologic, surveying, appraisal, title or legal work ... must not be represented as such ... Use is subject to the terms of use.") | `pdf_report.py:53-58` | At the end of the PDF, small gray type (`styles["small"]`, 7.5 pt). Not conspicuous. Appears once, after the cards. |
| Short copies | `site_report.py:733`; `feasibility_page.py:973`; `land_check.py:2785` | Different wording in each place (some omit "title"). |
| "Terms of use" short page: "Screening information, not professional advice" | `docs/DISCLAIMER.md` | Says "We don't store the addresses you search" (true for the usage log; see PRODUCT_FACTS 6) and promises email deletion on request (no contact exists). |
| Draft Terms | `docs/TERMS_OF_SERVICE.md` | Not shown unless `SHOW_DRAFT_TERMS`. Mentions disclaimers in capitals but nothing in the app requires a user to see or accept them (until the consent gate is turned on). |

## E. Things that could be read as professional-service statements

Listed because the report names regulated activities even while disclaiming
them. Each should be read by counsel against the licensing statutes.

- Septic: "workable", "engineered system likely", "ask the county for a site
  evaluation" (`land_check.py:393-430`).
- Groundwater availability: well/aquifer summaries, "will the water last?",
  year-to-depletion estimates (`land_check.py:346`), district rule summaries
  (`feasibility.py:256`).
- Flood: "None of the tract is in FEMA's 100-year floodplain" (`land_check.py:
  591`); recommends an elevation certificate (`land_check.py:1280`).
- Surveying-adjacent: parcel outlines on imagery, acreage, "Fronts a public
  road", "lots along the road", easement widths as an input.
- Title/minerals: "minerals are often owned separately" and "Title company"
  checklist items (`land_check.py:671, 1234`).
- Appraisal-adjacent: price per acre/buildable acre, effective cost per
  homesite, market and land values from appraisal rolls.
- Real-estate brokerage: a broker or agent handing a branded report to a
  client (PRODUCT_FACTS 3a).

## F. Blunt summary

The weakest claims, in order: (1) "Looks good" and "No red flags found" /
"No deal-killers found" as outcomes; (2) "Is the water safe to drink?" and
"may not need a well"; (3) "Nothing major found" on flood and pipelines;
(4) septic "workable"; (5) homesite counts; (6) "subject to the Terms" with
no Terms shown; (7) the "in 30 seconds" speed claim if used. The product
has strong **failure** wording ("Couldn't check") but its **success**
wording ("Looks good", "No deal-killers") is stronger than the evidence:
the audit says most green results are plausible but unverified, and no
second source exists for flood, soils, pipelines, wildfire, habitat,
minerals, wells and water quality. Cost ranges and the ETJ call were checked
only for internal consistency or for two cities.
