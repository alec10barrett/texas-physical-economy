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
EXTENDED = 1500
MIN_UNIT = 120

HEADING = re.compile(
    r"^\s*(?:(?:RULE|Rule|SECTION|Section|Sec\.|ARTICLE|Article|CHAPTER|"
    r"Chapter|Subchapter|SUBCHAPTER)\s+[\dIVXA-Z][\w.\-()]*"
    r"|§+\s*\d[\w.\-()]*|\d+\.\d+(?:\.\d+)*\.?\s+[A-Z]|"
    r"\d+-\d+(?:\.\d+)*\.?\s+[A-Z]|"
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
        [r"\bexempt(?:ion|ed|s)?\b", r"\bpermit(?:s|ted|ting)?\b"],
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
        after = re.sub(r"^\s*[A-Za-z]+\s+[\w.\-()]+[\s.:\-–—]*", "", text)
        if re.match(r"\s*[A-Za-z]+\s+[\w.\-()]+,", text):
            return False                      # "Chapter 36, Subchapter H ..."
        if after and after[0].islower():      # "Rule 8.2 herein." is a reference
            return False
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


STUB = re.compile(r"\b(?:repealed|rescinded)\b|\[\s*reserved\s*\]", re.I)
RESERVED_HEADING = re.compile(r"\breserved\.?\s*$", re.I)
SUBITEM_FIRST = re.compile(r"\s*(?:1\.|A\.|\(a\)|\(1\)|a\))\s")
CONDITIONAL = re.compile(r"\b(?:subject to|except|unless|provided that|"
                         r"notwithstanding|limited by|other than|"
                         r"does not apply|shall not apply)\b", re.I)
REF = re.compile(r"(?:\b(Rule|Section|Sec\.|Subchapter|Chapter|Appendix|"
                 r"Table)\s+|(§)\s*)([\dA-Z][\w.\-]*(?:\([a-z0-9]+\))*)")
EXTERNAL = re.compile(r"(?:TWC|Water Code|TAC|ADMIN\.? CODE|Admin\. Code|"
                      r"Tex\.|Texas|Government Code|Health (?:and|&) Safety|"
                      r"Local Government Code|U\.S\.C\.|C\.F\.R\.)\s*$", re.I)


def label_number(section):
    m = re.search(r"(?:§\s*)?(\d+(?:\.\d+)*(?:\([a-z0-9]+\))*|[IVX]+\b)",
                  section or "")
    return m.group(1) if m else None


def is_subitem(text):
    """Starts at a list item that isn't the first one, so its lead-in is in
    an earlier passage."""
    return bool(ENUM.match(text.split("\n", 1)[0])
                and not SUBITEM_FIRST.match(text)
                and not is_heading(text.split("\n", 1)[0]))


def is_stub(text):
    """A heading line that only records a repealed/reserved rule."""
    first = text.split("\n", 1)[0]
    return (is_heading(first) and len(clean(text)) < 160
            and bool(STUB.search(first) or RESERVED_HEADING.search(first)))


def references(quote, own_section=""):
    """[(text, number, internal, conditional)] for rules the quote points
    at. Statute and code citations are marked external. A reference is
    conditional when the sentence around it limits the rule."""
    own = (label_number(own_section) or "").split("(")[0]
    found = []
    for m in REF.finditer(quote):
        before = quote[max(m.start() - 28, 0):m.start()]
        num = m.group(3).rstrip(".,;:)")
        base = num.split("(")[0]
        external = bool(EXTERNAL.search(before))
        if base == own:
            continue                         # points at its own section
        a = max(quote.rfind(".", 0, m.start()), quote.rfind(";", 0, m.start()))
        b = min([x for x in (quote.find(".", m.end()),
                             quote.find(";", m.end())) if x >= 0]
                or [len(quote)])
        conditional = bool(CONDITIONAL.search(quote[a + 1:b + 1]))
        found.append((m.group(0), base, not external, conditional))
    return found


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


def is_title_line(line, running):
    """An unnumbered heading ('Exemptions:', 'Groundwater Reduction
    Requirements'): short, no sentence end, mostly capitalised words. Used
    only for documents whose headings carry no rule numbers."""
    t = clean(line).strip()
    if not 3 <= len(t) <= 70 or t in running or ENUM.match(t) or t[0] in "•-–":
        return False
    if re.search(r"[.;,]$|\.\.|\d{3,}|\bpage\b|\b(?:search|menu|sign in|"
                 r"contact us|mailing list)\b", t, re.I):
        return False
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'’-]*", t)]
    if not words or len(words) > 9:
        return False
    small = {"of", "and", "or", "the", "for", "to", "in", "on", "a", "an",
             "with", "by", "as", "at"}
    caps = [w for w in words if w[0].isupper() or w.lower() in small]
    return len(caps) == len(words) and any(w[0].isupper() for w in words[:1])


def running_lines(pages):
    """Lines that repeat on many pages (running headers/footers)."""
    from collections import Counter
    c = Counter(clean(l).strip() for t in pages for l in set(t.splitlines())
                if l.strip())
    return {l for l, n in c.items() if n >= max(3, len(pages) // 4)}


def units(pages):
    """(page, section_label, text) passages. A passage never crosses a page
    break, so every quote is contiguous in the extracted text. Where no
    numbered heading has been seen, the latest unnumbered title line is the
    section label (the label is always text from the document)."""
    out, section, title = [], "", ""
    running = running_lines(pages)
    for pno, text in enumerate(pages, 1):
        buf, bsec = [], section or title
        def flush():
            if buf:
                out.append((pno, bsec, "\n".join(buf)))
        lines = [l for l in text.splitlines() if l.strip()]
        for i, line in enumerate(lines):
            if not buf and re.fullmatch(r"\s*\d{1,3}\s*", line):
                continue                  # page number opening a passage
            is_head = is_heading(line)
            is_title = not is_head and not section \
                and is_title_line(line, running)
            if is_title:
                flush()
                buf = []
                title = section_label(line)
                bsec = title
            if is_head or (ENUM.match(line) and sum(map(len, buf)) >= MIN_UNIT):
                flush()
                buf = []
                if is_head:
                    section = section_label(
                        line, lines[i + 1] if i + 1 < len(lines) else "")
                bsec = section or title
            buf.append(line)
        flush()
    return out


def trim(text):
    """(text, kind). kind is "" for the whole passage, "sentence" when it
    ends at a sentence/item end and more text follows, "mid-sentence" when
    it had to be cut at a word. Over MAX_QUOTE, look for an end within
    MAX_QUOTE, then within EXTENDED, before cutting. Always a prefix."""
    text = clean(text)
    if len(text) <= MAX_QUOTE:
        return text, ""
    ends = [m.end() for m in re.finditer(r"[.;:] (?=[A-Z(\d$])", text)]
    within = [e for e in ends if MIN_UNIT < e <= MAX_QUOTE]
    if within:
        return text[:within[-1]].rstrip(), "sentence"
    beyond = [e for e in ends if MAX_QUOTE < e <= EXTENDED]
    if beyond:
        return text[:beyond[0]].rstrip(), "" if beyond[0] >= len(text) \
            else "sentence"
    if len(text) <= EXTENDED and re.search(r"[.;:)\"”]$", text):
        return text, ""
    return text[:MAX_QUOTE].rsplit(" ", 1)[0], "mid-sentence"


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


def merge_units(us):
    """Join too-short units to the next one on the page. Repealed/reserved
    stubs are never merged into a neighbour (that would put a dead rule
    inside a live passage) and never become candidates."""
    merged, i = [], 0
    while i < len(us):
        p, sec, t = us[i]
        if is_stub(t):
            merged.append((p, sec, t, True))
            i += 1
            continue
        while (len(t) < MIN_UNIT and i + 1 < len(us) and us[i + 1][0] == p
               and not is_stub(us[i + 1][2])):
            i += 1
            t = t + "\n" + us[i][2]
        merged.append((p, sec, t, False))
        i += 1
    return merged


def lead_in(merged, j):
    """Verbatim tail of the passage a sub-item belongs to: the nearest
    earlier passage that is not itself a sub-item (this page, else the
    page before). Review aid only; it is never part of the quote."""
    if not is_subitem(merged[j][2]):
        return ""
    for k in range(j - 1, -1, -1):
        p, sec, t, stub = merged[k]
        if merged[j][0] - p > 1:
            break
        if not stub and not is_subitem(t):
            tag = "" if p == merged[j][0] else f"(p.{p}) "
            return tag + clean(t)[-260:]
    return "(lead-in is on an earlier page)"


def candidates(pages, suggest=True):
    merged = merge_units(units(pages))
    rows = []
    for field, (req, boost) in FIELDS.items():
        scored, seen = [], set()
        for j, (p, sec, t, stub) in enumerate(merged):
            if stub or is_toc(t) or is_toc(sec):
                continue                      # dead rule / table of contents
            sc = score(t, req, boost)
            if not sc:
                continue
            q, kind = trim(t)
            if q in seen:
                continue                      # exact duplicate in this field
            seen.add(q)
            scored.append((sc, p, sec, q, kind, lead_in(merged, j)))
        scored.sort(key=lambda r: (-r[0], r[1]))
        for rank, (sc, p, sec, q, kind, ctx) in enumerate(
                scored[:TOP_PER_FIELD], 1):
            rows.append(make_row(field, rank, sc, p, sec, q, kind, ctx))
    where = {}
    for r in rows:
        where.setdefault(r["quote"], []).append(r["field"])
    for r in rows:
        r["also_under"] = ", ".join(f for f in where[r["quote"]]
                                    if f != r["field"])
    if suggest:
        rows += suggested_rows(rows, merged)
    return rows


def make_row(field, rank, sc, p, sec, q, kind, ctx, notes="", suggested=""):
    return {"field": field, "rank": rank, "score": sc, "page": p,
            "section": sec, "quote": q, "truncated": kind,
            "fragment": "yes" if is_fragment(q) else "",
            "stale": "yes" if STUB.search(q) else "", "suggested": suggested,
            "also_under": "", "lead_in": ctx, "decision": "", "notes": notes}


def suggested_rows(rows, merged):
    """For each rule an existing candidate points at ("subject to Rule
    4.5"), add the passage that starts at that rule's heading, so the
    reviewer can accept it with the rule that depends on it. Left
    undecided; deduplicated against rows already in the sheet."""
    heads = {}
    for p, sec, t, stub in merged:
        first = t.split("\n", 1)[0]
        n = label_number(sec)
        if n and is_heading(first) and not stub and not is_toc(t):
            heads.setdefault(n.split("(")[0], (p, sec, t))
    have = {(r["page"], r["quote"]) for r in rows}
    out, seen = [], set()
    for r in rows:
        for text, num, internal, _cond in references(r["quote"], r["section"]):
            if not internal or num not in heads or num in seen:
                continue
            p, sec, t = heads[num]
            q, kind = trim(t)
            if (p, q) in have or is_toc(q):
                continue
            seen.add(num)
            out.append(make_row(
                r["field"], 0, 0, p, sec, q, kind, "",
                notes=f"suggested: “{text}” is referenced from "
                      f"{r['field']} p.{r['page']}", suggested="yes"))
    return out[:40]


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
        if Path(a.pdf).resolve() != Path(dest).resolve():
            shutil.copyfile(a.pdf, dest)
    pages = pdf_pages(dest)
    chars = [len(p) for p in pages]
    empty = sum(1 for c in chars if c < 50)
    print(f"{a.slug}: {len(pages)} pages, {sum(chars):,} characters, "
          f"{empty} near-empty pages (scanned or image-only if many)")
    out = RAW / "review" / f"{a.slug}.candidates.csv"
    old_rows = []
    if a.redo and out.exists():
        old_rows = list(csv.DictReader(open(out, encoding="utf-8")))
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
    # a decision survives only for a row whose field, page and quote are
    # unchanged; anything new or changed starts undecided
    kept = {(r["field"], r["page"], r["quote"]): r for r in old_rows
            if (r.get("decision") or "").strip()}
    carried = 0
    for r in rows:
        prior = kept.pop((r["field"], str(r["page"]), r["quote"]), None)
        if prior:
            r["decision"] = prior["decision"]
            r["notes"] = prior.get("notes") or r["notes"]
            carried += 1
    if old_rows:
        print(f"decisions carried over: {carried}; earlier decisions on rows "
              f"that no longer exist or changed: {len(kept)}")
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    by = Counter(r["field"] for r in rows)
    print(f"wrote {len(rows)} candidates to {out}: {dict(by)}")


if __name__ == "__main__":
    main()
