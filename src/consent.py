"""Click-through acknowledgment, off by default (feature REQUIRE_CONSENT).

The wording lives in docs/CONSENT_TEXT.md (the text between its markers).
The exact text shown is stored verbatim with a short version id, so a
wording change re-prompts everyone and the record shows what was agreed to.

Stored (table `consents` in the usage database): UTC timestamp, anonymous
random session id, version, text. Never an email, IP, name, address or
coordinates.

NOT legal advice. The wording is a draft awaiting attorney review.
"""

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEXT_PATH = ROOT / "docs/CONSENT_TEXT.md"
START, END = "<!-- CONSENT-TEXT-START -->", "<!-- CONSENT-TEXT-END -->"
SPLIT = "<!-- CHECKBOX -->"
GATED_PAGES = ("Land check", "Batch & compare")
SESSION_KEY = "consent_version"


def parse(raw):
    """(body, checkbox) from the file contents, or ("", "") if the markers
    are missing."""
    raw = raw.replace("\r\n", "\n")
    if START not in raw or END not in raw or SPLIT not in raw:
        return "", ""
    inner = raw.split(START, 1)[1].split(END, 1)[0]
    body, box = inner.split(SPLIT, 1)
    return body.strip(), box.strip()


def load_parts(path=None):
    path = Path(path or TEXT_PATH)
    try:
        return parse(path.read_text(encoding="utf-8"))
    except OSError:
        return "", ""


def full_text(body, checkbox):
    """The exact words the visitor saw, in one string."""
    return f"{body}\n\n{checkbox}"


def version_of(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


BODY, CHECKBOX = load_parts()
TEXT = full_text(BODY, CHECKBOX) if BODY and CHECKBOX else ""
CONSENT_VERSION = version_of(TEXT) if TEXT else "missing"


def record_consent(text=None, version=None, session=None):
    """Store the acknowledgment (text verbatim). True if saved."""
    import usage
    text = TEXT if text is None else text
    version = version or version_of(text)
    return usage.save_consent(version, text, session)


def has_consented(state):
    return bool(TEXT) and state.get(SESSION_KEY) == CONSENT_VERSION


def render_gate(page):
    """Show the consent box and stop the script unless already agreed.
    Call only when the flag is on."""
    import streamlit as st
    if page not in GATED_PAGES or has_consented(st.session_state):
        return
    st.title("Texas Land Check")
    with st.container(border=True):
        if not TEXT:
            st.error("The consent text is missing, so the tool is "
                     "unavailable. Please try again later.")
            st.stop()
        st.markdown(BODY)
        agreed = st.checkbox(CHECKBOX, key="consent_box")
        cols = st.columns([1, 1, 3])
        go = cols[0].button("Continue", type="primary", disabled=not agreed,
                            key="consent_go")
        cols[1].button("Read the Terms", key="consent_terms",
                       on_click=_open_terms)
        if go and agreed:
            if record_consent():
                st.session_state[SESSION_KEY] = CONSENT_VERSION
                st.rerun()
            st.error("We couldn't save your acknowledgment. Please try "
                     "again.")
    st.stop()


def _open_terms():
    import streamlit as st
    st.session_state["nav_page"] = "Terms & sources"
