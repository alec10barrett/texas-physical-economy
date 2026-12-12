"""Stage 1: build a review sheet of candidate rule passages from a district's
rules PDF. Deterministic (pypdf text + keyword rules); nothing is published
from this step. A person marks rows `accept` in the CSV, then runs
gcd_apply_review.py.

  python src/profiling/gcd_candidates.py north-plains-gcd \
      --district "North Plains GCD" --pdf path/to/rules.pdf \
      --title "Adopted Rules ..." --url https://... --page-url https://... \
      --adopted "Adopted Aug 13, 2025; effective Sept 1, 2025"

Writes (under data/raw/external/gcd_rules/):
  pdf/<slug>.pdf                the document, unchanged
  review/<slug>.meta.json       source, sha256, retrieval time
  review/<slug>.candidates.csv  the review sheet
"""
import argparse
import csv
import json
import re
import shutil
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gcd_text import clean, normalize, pdf_pages, sha256  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/external/gcd_rules"
TOP_PER_FIELD = 8
MAX_QUOTE = 700
MIN_UNIT = 120

HEADING = re.compile(
    r"^\s*(?:(?:RULE|Rule|SECTION|Section|Sec\.|ARTICLE|Article|CHAPTER|"
    r"Chapter|Subchapter|SUBCHAPTER)\s+[\dIVXA-Z][\w.\-()]*"
    r"|§+\s*\d[\w.\-()]*|\d+\.\d+(?:\.\d+)*\.?\s+[A-Z]|"
    r"\d{3}\.\d+\s)", re.M)
ENUM = re.compile(r"^\s*(?:\([a-z0-9]{1,3}\)|[A-Z]\.|\d{1,2}\.|[a-z]\))\s+\S")

# field -> (patterns that must ALL appear, boosting patterns {regex: weight})
I = re.I
FIELDS = {
    "registration_required": (
        [r"\bregist(?:er|ration|ered)\b"],
        {r"\bwell\b": 1, r"\bexempt\b": 2, r"\bdomestic\b": 2,
         r"\bmust be registered\b|\brequired to (?:be )?regist": 3,
         r"\bprior to\b|\bbefore\b": 1}),
    "drilling_permit_required": (
        [r"\bexempt(?:ion|ed)?\b", r"\bpermit\b"],
        {r"\bdomestic\b": 3, r"\bwell\b": 1, r"\bdrill": 2,
         r"\bnot (?:be )?required to (?:obtain|have)\b": 3,
         r"\bpermit(?:ted)? by rule\b": 2, r"\blivestock|\bstock\b": 1}),
    "tract_size_rules": (
        [r"\btract\b|\bacre"],
        {r"\bminimum\b": 2, r"\bacres?\b": 2, r"\bdomestic\b": 2,
         r"\bwell\b": 1, r"\bsize\b": 1}),
    "spacing_property_line_ft": (
        [r"\b(?:property|boundary|lot) lines?\b|\bboundary\b"],
        {r"\b(?:feet|foot|ft\.?)\b": 3, r"\bwell\b": 1, r"\bspacing\b": 2,
         r"\bminimum\b": 1, r"\b\d{2,4}\b": 1}),
    "spacing_other_wells_ft": (
        [r"\bspacing\b|\bdistance\b|\bsetback\b"],
        {r"\b(?:feet|foot|ft\.?)\b": 3, r"\bwells?\b": 2,
         r"\bexisting well|\banother well|\bnearest well|\badjacent well": 3,
         r"\bminimum\b": 1, r"\b\d{2,4}\b": 1}),
    "application_before_drilling": (
        [r"\bapplication\b|\bapply\b|\bnotice\b|\bnotif"],
        {r"\b(?:prior to|before) (?:drilling|construct|the drilling)": 4,
         r"\bdrill": 2, r"\bwell\b": 1, r"\bmust\b|\bshall\b": 1,
         r"\bdays\b": 1}),
    "production_limits": (
        [r"\bproduction\b|\bgallons?\b|\bgpm\b|\bacre-?feet\b|\bmeter"],
        {r"\bannual|\bper (?:day|year|acre)\b|\bper 24": 2,
         r"\blimit|\bcap\b|\bmaximum\b": 2, r"\bgallons per minute\b|\bgpm\b": 2,
         r"\bmeter": 2, r"\bwell\b": 1, r"\bdomestic\b": 1}),
    "fees": (
        [r"\bfees?\b"],
        {r"\$\s?\d": 4, r"\bapplication fee|\bregistration fee|\bpermit fee": 3,
         r"\bwell\b": 1, r"\bschedule\b": 1}),
}


LEADERS = re.compile(r"\.{5,}|(?:\. ){5,}")
CONNECTOR = re.compile(r"(?:,|\b(?:and|or|of|for|the|to|in|on|a|an|with|is|are|be|by|as)) *$",
                       re.I)


def is_heading(line):
    """A heading line, not body text that happens to start with 'Chapter 36,
    as amended; ...'. Word headings must be short, single-clause and carry
    a number and a title."""
    if not HEADING.match(line):
        return False
    if re.match(r"\s*[A-Za-z]+\s+[\dIVXA-Z]", line) and not re.match(
            r"\s*(?:§|\d)", line):
        text = line.strip()
        return (len(text) <= 95 and ";" not in text
                and bool(re.search(r"[A-Za-z]{3,}", text.split(None, 2)[-1]))
                and len(text.split()) >= 3)
    return True


def is_toc(text):
    """Table-of-contents and index lines: dot leaders to a page number."""
    return bool(LEADERS.search(text))


def section_label(line, nxt=""):
    """A short label for a heading line: dot leaders and page numbers
    removed, a wrapped title joined to its next line, and 'N.N. Title: body'
    cut at the colon."""
    label = LEADERS.sub(" ", clean(line))
    label = re.sub(r"\s+\d{1,3}(?:-\d{1,3})?\s*$", "", label).strip()
    if CONNECTOR.search(label) and nxt and not is_heading(nxt) \
            and len(nxt.strip()) < 60 and not is_toc(nxt):
        label = f"{label} {clean(nxt)}"
    numbered = re.match(r"^((?:§\s*)?[\d.]+\s+[^:]{3,80}?):\s", label + " ")
    if numbered:
        label = numbered.group(1).rstrip(".")
    if len(label) > 90:
        label = label[:90].rsplit(" ", 1)[0] + "…"
    return label


def strip_running_lines(pages):
    """Lines that repeat on many pages (headers, footers, page numbers)."""
    seen = Counter()
    for t in pages:
        lines = [l.strip() for l in t.splitlines() if l.strip()]
        for l in set(lines[:2] + lines[-2:]):
            seen[re.sub(r"\d+", "#", l)] += 1
    limit = max(3, len(pages) // 4)
    drop = {k for k, n in seen.items() if n >= limit}
    out = []
    for t in pages:
        lines = [l for l in t.splitlines() if l.strip()]
        norm = [re.sub(r"\d+", "#", l.strip()) in drop for l in lines]
        lo, hi = 0, len(lines)
        # only peel running lines off the page's edges, never from the
        # middle, so a passage stays contiguous in the original text
        while lo < hi and norm[lo]:
            lo += 1
        while hi > lo and norm[hi - 1]:
            hi -= 1
        out.append("\n".join(lines[lo:hi]))
    return out


def units(pages):
    """(page, section_label, text) passages. A passage never crosses a page
    break, so every quote is contiguous in the extracted text."""
    out, section = [], ""
    for pno, text in enumerate(pages, 1):
        buf, bsec = [], section
        def flush():
            if buf:
                out.append((pno, bsec, "\n".join(buf)))
        lines = [l for l in text.splitlines() if l.strip()]
        for i, line in enumerate(lines):
            is_head = is_heading(line)
            if is_head or (ENUM.match(line) and sum(map(len, buf)) >= MIN_UNIT):
                flush()
                buf = []
                if is_head:
                    section = section_label(
                        line, lines[i + 1] if i + 1 < len(lines) else "")
                bsec = section
            buf.append(line)
        flush()
    return out


def trim(text):
    """(text, truncated). A passage over MAX_QUOTE is cut at a sentence end
    when there is one; the cut is always a prefix of the original."""
    text = clean(text)
    if len(text) <= MAX_QUOTE:
        return text, False
    cut = text[:MAX_QUOTE]
    end = max(cut.rfind(". "), cut.rfind("; "))
    return (cut[:end + 1] if end > MIN_UNIT
            else cut.rsplit(" ", 1)[0]), True


def is_fragment(quote):
    """Starts mid-sentence or at a sub-item, or ends without punctuation."""
    return bool(re.match(r"[a-z]", quote)
                or re.match(r"\(?[A-Za-z0-9]{1,3}[.)]\s", quote)
                and not re.match(r"(?:1\.|A\.|\(a\)|\(1\))\s", quote)
                or not re.search(r"[.;:)\"”]$", quote))


def score(text, req, boost):
    if not all(re.search(p, text, I) for p in req):
        return 0
    return 1 + sum(w for p, w in boost.items() if re.search(p, text, I))


def candidates(pages):
    us = units(pages)
    # merge too-short units into the next one on the same page
    merged, i = [], 0
    while i < len(us):
        p, sec, t = us[i]
        while (len(t) < MIN_UNIT and i + 1 < len(us)
               and us[i + 1][0] == p):
            i += 1
            t = t + "\n" + us[i][2]
        merged.append((p, sec, t))
        i += 1
    # the end of the passage before each one, for the reviewer only
    before = {id(m): clean(merged[j - 1][2])[-200:]
              if j and merged[j - 1][0] == m[0] else ""
              for j, m in enumerate(merged)}
    rows = []
    for field, (req, boost) in FIELDS.items():
        scored, seen = [], set()
        for m in merged:
            p, sec, t = m
            if is_toc(t) or is_toc(sec):
                continue                      # table of contents / index
            sc = score(t, req, boost)
            if not sc:
                continue
            q, cut = trim(t)
            if q in seen:
                continue                      # exact duplicate in this field
            seen.add(q)
            scored.append((sc, p, sec, q, cut, before[id(m)]))
        scored.sort(key=lambda r: (-r[0], r[1]))
        for rank, (sc, p, sec, q, cut, ctx) in enumerate(
                scored[:TOP_PER_FIELD], 1):
            rows.append({"field": field, "rank": rank, "score": sc,
                         "page": p, "section": sec, "quote": q,
                         "truncated": "yes" if cut else "",
                         "fragment": "yes" if is_fragment(q) else "",
                         "also_under": "", "context_before": ctx,
                         "decision": "", "notes": ""})
    where = {}
    for r in rows:
        where.setdefault(r["quote"], []).append(r["field"])
    for r in rows:
        r["also_under"] = ", ".join(f for f in where[r["quote"]]
                                    if f != r["field"])
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("slug")
    ap.add_argument("--redo", action="store_true",
                    help="rebuild the sheet from the saved meta.json and PDF")
    ap.add_argument("--district", help="TWDB district name")
    ap.add_argument("--pdf")
    ap.add_argument("--title")
    ap.add_argument("--url")
    ap.add_argument("--page-url", default="")
    ap.add_argument("--adopted", default="")
    a = ap.parse_args()
    (RAW / "pdf").mkdir(parents=True, exist_ok=True)
    (RAW / "review").mkdir(parents=True, exist_ok=True)
    dest = RAW / "pdf" / f"{a.slug}.pdf"
    meta_path = RAW / "review" / f"{a.slug}.meta.json"
    if a.redo:
        old = json.loads(meta_path.read_text())
        if sha256(dest) != old["pdf_sha256"]:
            sys.exit("the PDF changed since the sheet was made; start over")
        a.district, a.title, a.url = (old["district_name"],
                                      old["rules_document_title"],
                                      old["rules_url"])
        a.page_url, a.adopted = (old["rules_page_url"],
                                 old["rules_adopted_or_amended"])
    else:
        missing = [n for n in ("district", "pdf", "title", "url")
                   if not getattr(a, n)]
        if missing:
            sys.exit(f"missing {missing}")
        if meta_path.exists() and any(
                r.get("decision") for r in csv.DictReader(open(
                    RAW / "review" / f"{a.slug}.candidates.csv",
                    encoding="utf-8"))):
            sys.exit("this sheet already has decisions; not overwriting")
        shutil.copyfile(a.pdf, dest)
    pages = pdf_pages(dest)
    chars = [len(p) for p in pages]
    empty = sum(1 for c in chars if c < 50)
    print(f"{a.slug}: {len(pages)} pages, {sum(chars):,} characters, "
          f"{empty} near-empty pages (scanned or image-only if many)")
    out = RAW / "review" / f"{a.slug}.candidates.csv"
    if a.redo and out.exists() and any(r.get("decision") for r in csv.DictReader(
            open(out, encoding="utf-8"))):
        sys.exit("this sheet already has decisions; not overwriting")
    rows = candidates(strip_running_lines(pages))
    # every candidate must be verbatim in what the verifier will see
    full = normalize("\n".join(pages))
    bad = [r for r in rows if normalize(r["quote"]) not in full]
    if bad:
        sys.exit(f"{len(bad)} candidate quotes aren't verbatim in the PDF "
                 "text; refusing to write the sheet")
    meta = {"district_name": a.district, "slug": a.slug,
            "rules_document_title": a.title, "rules_url": a.url,
            "rules_page_url": a.page_url, "rules_adopted_or_amended": a.adopted,
            "retrieved_at_utc": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"),
            "pdf_sha256": sha256(dest), "pages": len(pages),
            "extractor": "pypdf"}
    if a.redo:   # keep the original retrieval time
        meta["retrieved_at_utc"] = old["retrieved_at_utc"]
    meta_path.write_text(json.dumps(meta, indent=2))
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    by = Counter(r["field"] for r in rows)
    print(f"wrote {len(rows)} candidates to {out}: {dict(by)}")


if __name__ == "__main__":
    main()
