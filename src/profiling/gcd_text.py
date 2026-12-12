"""Deterministic PDF text for groundwater-district rules (pypdf only).

No model is involved anywhere in this path: pypdf extracts the text, code
splits it into passages and ranks them with keyword rules, and a person picks
which passages to publish. Quotes are verbatim slices of the extracted text.
"""
import hashlib
import logging
import re
from pathlib import Path

from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)


def normalize(text):
    """The comparison form the verifier uses (kept identical to
    build_gcd_rules.normalize so both agree on what 'verbatim' means)."""
    text = re.sub(r"-\s*\n\s*", "", text or "")     # line-break hyphenation
    text = text.replace("’", "'").replace("‘", "'")
    text = text.replace("“", '"').replace("”", '"')
    text = text.replace("–", "-").replace("—", "-")
    text = re.sub(r"\s+", " ", text)
    return text.strip().lower()


def clean(text):
    """Make a passage readable in a spreadsheet without changing what the
    verifier sees: re-join line-break hyphenation, collapse whitespace.
    normalize(clean(x)) == normalize(x)."""
    text = re.sub(r"-\s*\n\s*", "", text)
    return re.sub(r"\s+", " ", text).strip()


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def pdf_pages(path):
    """One string per page, exactly as pypdf extracts it."""
    return [(p.extract_text() or "") for p in PdfReader(str(path)).pages]


def full_text(paths):
    """What the verifier compares quotes against: pages joined by newline."""
    return normalize("\n".join(t for p in paths for t in pdf_pages(p)))
