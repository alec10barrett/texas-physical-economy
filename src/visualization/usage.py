"""Privacy-respecting usage log in a local SQLite file.

What is recorded: the event name, a random per-session id, the county, and
a few non-identifying details (search type, which lookups failed, which
detail view was opened, whether a parcel was found). What is never
recorded: search text, street addresses, coordinates finer than ~1 km,
IP addresses or browser details.

Emails typed before a PDF download are personal data. They go in a
separate table so they can be exported or deleted on request, and are
never joined to searches.

Database: data/usage/usage.sqlite (override with TPEO_USAGE_DB).
Read it with:  sqlite3 data/usage/usage.sqlite "select * from events"
"""

import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st

import features

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = Path(os.environ.get("TPEO_USAGE_DB",
                              ROOT / "data/usage/usage.sqlite"))
_LOCK = threading.Lock()

SCHEMA = """
create table if not exists events (
    ts text not null,
    session text not null,
    event text not null,
    county text,
    detail text
);
create index if not exists events_event on events(event);
create table if not exists emails (
    ts text not null,
    email text not null,
    county text
);
"""

# Consent records (see src/consent.py). Created only when the first consent
# is recorded. No email, IP, name, coordinates or search text: just when,
# an anonymous random session id, the version and the exact words shown.
CONSENT_SCHEMA = """
create table if not exists consents (
    ts text not null,
    session text not null,
    version text not null,
    text text not null
);
"""

# Consent records (see src/consent.py), created when the first consent is
# recorded. No email, IP, name, coordinates or search text: only when, an
# anonymous random session id, the version and the exact words shown.
CONSENT_SCHEMA = """
create table if not exists consents (
    ts text not null,
    session text not null,
    version text not null,
    text text not null
);
"""


def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.executescript(SCHEMA)
    return conn


def _session_id():
    try:
        if "usage_session" not in st.session_state:
            st.session_state["usage_session"] = uuid.uuid4().hex[:12]
        return st.session_state["usage_session"]
    except Exception:  # outside a Streamlit session (tests, batch scripts)
        return "offline"


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(event, county=None, **detail):
    """Record one event. Never raises: logging must not break the page."""
    if not features.flag("USAGE_LOG"):
        return
    try:
        with _LOCK, _connect() as conn:
            conn.execute(
                "insert into events values (?, ?, ?, ?, ?)",
                (_now(), _session_id(), event, county,
                 json.dumps(detail, default=str) if detail else None))
    except Exception:
        pass


def log_once(key, event, county=None, **detail):
    """Log an event only once per session for a given key (reruns repeat
    the whole script, so plain log() would count every rerun)."""
    try:
        seen = st.session_state.setdefault("usage_seen", set())
    except Exception:
        seen = set()
    if key in seen:
        return
    seen.add(key)
    log(event, county, **detail)


def save_email(email, county=None):
    email = (email or "").strip()
    if not email or not features.flag("USAGE_LOG"):
        return
    try:
        with _LOCK, _connect() as conn:
            conn.execute("insert into emails values (?, ?, ?)",
                         (_now(), email, county))
    except Exception:
        pass


def session_id():
    """The anonymous random id for this browser session."""
    return _session_id()


def save_consent(version, text, session=None):
    """Store one acknowledgment, text verbatim. Returns True if stored.
    Independent of the USAGE_LOG flag: it is a record the owner may need."""
    try:
        with _LOCK, _connect() as conn:
            conn.executescript(CONSENT_SCHEMA)
            conn.execute("insert into consents values (?, ?, ?, ?)",
                         (_now(), session or _session_id(), version, text))
        return True
    except Exception:
        return False


def save_consent(version, text, session=None):
    """Store one acknowledgment, text verbatim. True if stored. Not gated
    by the USAGE_LOG flag: it is a record the owner may need."""
    try:
        with _LOCK, _connect() as conn:
            conn.executescript(CONSENT_SCHEMA)
            conn.execute("insert into consents values (?, ?, ?, ?)",
                         (_now(), session or _session_id(), version, text))
        return True
    except Exception:
        return False


def summary():
    """Counts by event and county, for a quick look."""
    with _connect() as conn:
        return conn.execute(
            "select event, county, count(*) from events "
            "group by event, county order by count(*) desc").fetchall()
