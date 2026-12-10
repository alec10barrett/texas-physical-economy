# Legal packet

DRAFT. None of this is legal advice or approved by a lawyer. It exists so a
Texas attorney can review quickly. Every judgment call is marked
`[COUNSEL: ...]`.

## Files, in the order counsel should read them

1. `ATTORNEY_BRIEF.md`: the business, what is to be reviewed, 41 numbered
   questions grouped (a)-(g), plus data-source term findings.
2. `PRODUCT_FACTS.md`: what the product does and does not do, what is
   logged and stored, what is in share links, third-party hosts and what
   each receives. Built from the code.
3. `CLAIMS_INVENTORY.md`: every claim a user could rely on, with
   file:line, support level and risk.
4. `../TERMS_OF_SERVICE.md`: draft Terms (not shown to users unless
   `SHOW_DRAFT_TERMS`).
5. `../DISCLAIMER.md`: the short notice that IS shown to users today.
   Updated to match the product, so it differs from what is live in
   production until this branch is merged.
6. `PRIVACY_POLICY.md`: draft, matches `usage.py`.
7. `../CONSENT_TEXT.md`: the click-through wording (single source).

Supporting: `../accuracy/SUMMARY.md` (50-tract audit),
`../FAILURE_VISIBILITY.md`, `../DATA_SOURCES.md`.

## Consent gate (code in `src/consent.py`)

Off by default. To turn on, after counsel approves the wording: set
`TPEO_REQUIRE_CONSENT=1` (or `REQUIRE_CONSENT = true` under `[features]` in
`.streamlit/secrets.toml`), and also set `TPEO_SHOW_DRAFT_TERMS=1` once the
Terms are approved, so the "Terms" it points to are visible. Land check and
Batch & compare then show the notice and stop until the visitor ticks the
box and presses Continue; Terms & sources and other pages stay open. The
acknowledgment is stored in the `consents` table of the usage database
(timestamp, random session id, version, exact text). Editing
`CONSENT_TEXT.md` changes the version and asks everyone again. Read it with
`sqlite3 data/usage/usage.sqlite "select * from consents"`. If saving
fails, the visitor is not let through (decide whether you prefer the
opposite).

## Owner checklist: decisions before charging

1. Retain a Texas attorney; send this folder.
2. Operator legal name, entity, contact email and mailing address (fill all
   placeholders).
3. TxDOT roads/cities restriction: get permission or replace the layer.
4. Parcel/appraisal data: written confirmation from TxGIO about commercial
   use and owner-data handling.
5. Fix the address in share links (see below) and honest User-Agent.
6. Decide the wording of verdicts: keep, soften or drop "Looks good",
   "No red flags found", "No deal-killers found", "Is the water safe to
   drink?", "Nothing major found".
7. Show real Terms (turn on `SHOW_DRAFT_TERMS` only after approval) and
   stop saying "subject to the Terms" until they are visible.
8. Turn on the consent gate; keep the PDF disclaimer visible (larger type,
   first page).
9. Agent/broker terms: who is author, indemnity, required disclaimer.
10. Email: decide marketing use; add unsubscribe and deletion process;
    retention period; choose hosting and secure the SQLite file.
11. Privacy policy published and linked in the app.
12. Attribution lines (Census, FEMA, USGS, USFS CC BY 4.0, TWDB) in the
    app and PDF.
13. Pricing, refund and cancellation terms; payment processor terms.
14. Insurance (tech E&O) decision.
15. Re-run the accuracy audit (`docs/accuracy/SUMMARY.md`) before publishing
    any accuracy numbers or a speed claim such as "in 30 seconds".

## Known conflicts the owner may want to fix before counsel reads this

- A street address (the Census-matched label) and parcel ID go into the
  share-link URL: `src/visualization/land_check.py` `permalink_params`
  (the `parcel` and `label` parameters) conflicts with "no personal data in
  URLs". Not changed here because that file has another session's work.
- Government services are called with a browser User-Agent
  (`"Mozilla/5.0"`) in `matching/land_context.py`, `matching/parcels.py`
  and others.
- The sidebar and PDF say use is "subject to the Terms" while the Terms
  tab shows only the short notice.
- The PDF disclaimer is 7.5 pt gray at the end of the document.
