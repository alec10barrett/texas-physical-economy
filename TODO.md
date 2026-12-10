# TODO (ideas parked while finishing cost + feedback features)

- Water treatment cost: the cost card doesn't price treatment when nearby
  lab results exceed limits (arsenic, nitrate, TDS). Needs a sourced range.
- Utility connection: replace the generic $900–$15,000 range with each
  water utility's PUC-filed tariff (tap, membership, line extension).
- Electric: distance to the nearest distribution line isn't public; ask
  co-ops for line data or use their per-job allowance ($350/$1,950 at
  Bluebonnet) to tighten the range.
- Parcel lookup by parcel ID (e.g. Real County 5218): the StratMap service
  doesn't allow queries; would need a bulk parcel download per county.
- Batch CSV: add the cost total and confidence columns once the cost UI
  lands.
- Feedback loop (planned and approved 2026-11-30, parked 2026-12-01):
  - Save every report to SQLite.
  - Add an unchecked opt-in box to the PDF email field, storing the consent
    text verbatim.
  - Have a standalone cron script send one follow-up at +90 days, through a
    file outbox until email is configured.
  - Link to a token-protected "what did it really cost?" form that saves
    actual costs per line item.
  - Revisit alongside Phase 4 analytics.
- Streamlit (newer versions): replace st.components.v1.html in common.scroll_to_top_on_page_change with st.iframe; it's deprecated.
