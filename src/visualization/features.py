"""Feature flags and plan tiers, in one place so pricing can change without
touching page code.

Flags are read, in order, from environment variables (TPEO_<NAME>), then
Streamlit secrets ([features] table in .streamlit/secrets.toml), then the
defaults below. Values "1/true/yes/on" are true.

No payment processing happens here. `tier()` decides what the current
session may use; until accounts exist it is "free" unless the PAID_PREVIEW
flag is on (for demos and testing).
"""

import os

import streamlit as st

DEFAULTS = {
    "SHOW_MARKET_DATA": True,   # driller/supplier market pages in the nav
    "PAYWALL": False,           # gate paid features (off = everything open)
    "PAID_PREVIEW": False,      # treat every session as paid (demos)
    "EMAIL_CAPTURE": True,      # ask for an email before the PDF download
    "USAGE_LOG": True,          # local SQLite usage log
    "PUBLIC_BUILD": False,      # hide developer-only text and controls
    "SHOW_DRAFT_TERMS": False,  # show the draft ToS (needs attorney review)
    "REQUIRE_CONSENT": False,   # Land check / Batch ask for acknowledgment
                                # first (src/consent.py); turn on only after
                                # counsel approves docs/CONSENT_TEXT.md
    "REQUIRE_CONSENT": False,   # Land check / Batch ask for acknowledgment
                                # first (see src/consent.py; turn on only
                                # after counsel approves docs/CONSENT_TEXT.md)
}

# What each tier includes. Change pricing by editing this table.
TIERS = {
    "free": {"summary_cards", "checklist"},
    "paid": {"summary_cards", "checklist", "details", "pdf_report",
             "batch", "compare", "broker_branding"},
}


def _truthy(value):
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def flag(name):
    env = os.environ.get(f"TPEO_{name}")
    if env is not None:
        return _truthy(env)
    try:
        section = st.secrets.get("features", {})
        if name in section:
            return _truthy(section[name])
    except Exception:  # no secrets file
        pass
    return DEFAULTS[name]


def tier():
    if not flag("PAYWALL") or flag("PAID_PREVIEW"):
        return "paid"
    return st.session_state.get("plan_tier", "free")


def allowed(feature):
    return feature in TIERS[tier()]
