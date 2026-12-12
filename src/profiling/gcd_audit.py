"""Deterministic audit of a district's rules PDF and its review sheet.

  python src/profiling/gcd_audit.py north-plains-gcd     # or --all

No model is involved: every finding is a pattern match or a comparison
against the PDF text, and each says which one. Writes
review/<slug>.audit.md and prints it. Exit code 1 if there is any ERROR.

Document checks run before any row is accepted:
  checksum and page count, near-empty (image-only) pages, wording that
  suggests the document isn't current (repealed, superseded, draft...),
  and the dates on the cover against the adoption date on file.
Row checks run on rows marked accept:
  quote on its stated page, section label's rule number on that page,
  fragment / truncated flags, cross-references ("subject to Rule 4.05") and
  whether the rule they point to was accepted too, the same passage under
  two fields, differing numbers within a field, and fields left empty.
"""
import argparse
import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gcd_candidates import (FIELDS, LEADERS, STUB, is_fragment,  # noqa: E402
                            label_number, references)
from gcd_text import normalize, pdf_pages, sha256  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/external/gcd_rules"
ACCEPT = {"accept", "accepted", "yes", "y", "x"}

STALE = re.compile(r"\b(repealed|superseded|supersedes|rescinded|"
                   r"draft|proposed rules?|not yet (?:adopted|effective)|"
                   r"obsolete|expired)\b", re.I)
COVER_ONLY = re.compile(r"\bproposed\b", re.I)    # only meaningful on a cover
DATE = re.compile(
    r"\b(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?"
    r"\s+\d{1,2},?\s+\d{4}|\d{1,2}/\d{1,2}/\d{2,4})", re.I)
REFERS = re.compile(r"\b(?:subject to|except as|unless|pursuant to|"
                    r"in accordance with|as provided in|as set forth in|"
                    r"see|described in|under)\b", re.I)
NUMBER = re.compile(r"\$\s?\d[\d,.]*|\b\d[\d,.]*\s*(?:feet|foot|ft\.?|acres?|"
                    r"acre-feet|gallons?|gpm|gpd|inches|inch|days?|years?|"
                    r"percent|%)", re.I)


class Report:
    def __init__(self):
        self.items = []

    def add(self, level, check, text):
        self.items.append((level, check, text))

    def errors(self):
        return [i for i in self.items if i[0] == "ERROR"]

    def render(self, slug, meta, accepted):
        out = [f"# Audit: {meta['district_name']} ({slug})", "",
               f"Document: {meta['rules_document_title']}",
               f"On file as: {meta.get('rules_adopted_or_amended') or '(blank)'}",
               f"Accepted rows audited: {accepted}", ""]
        for level in ("ERROR", "WARN", "INFO"):
            rows = [i for i in self.items if i[0] == level]
            out.append(f"## {level} ({len(rows)})")
            out += [f"- **{c}**: {t}" for _, c, t in rows] or ["- none"]
            out.append("")
        return "\n".join(out)


def parse_date(text):
    """datetime for 'Sept. 1, 2025' / 'September 1 2025' / '9/1/25', or None."""
    t = re.sub(r"\s+", " ", text.replace(",", "")).strip()
    m = re.match(r"([A-Za-z]{3,})\.? (\d{1,2}) (\d{4})$", t)
    if m:
        for fmt in ("%B", "%b"):
            try:
                return datetime.strptime(
                    f"{m.group(1)[:3] if fmt == '%b' else m.group(1)} "
                    f"{m.group(2)} {m.group(3)}", f"{fmt} %d %Y")
            except ValueError:
                pass
        return None
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{2,4})$", t)
    if m:
        y = int(m.group(3))
        y += 2000 if y < 100 else 0
        try:
            return datetime(y, int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
    return None


def snippet(text, m, width=70):
    a, b = max(m.start() - width, 0), min(m.end() + width, len(text))
    return "…" + re.sub(r"\s+", " ", text[a:b]).strip() + "…"


def document_checks(rep, slug, meta, pages):
    pdf = RAW / "pdf" / f"{slug}.pdf"
    if sha256(pdf) != meta["pdf_sha256"]:
        rep.add("ERROR", "checksum", "the PDF doesn't match the checksum "
                "recorded when the sheet was made")
    if len(pages) != meta["pages"]:
        rep.add("ERROR", "page count",
                f"PDF has {len(pages)} pages, sheet was built from "
                f"{meta['pages']}")
    empty = [i for i, t in enumerate(pages, 1) if len(t.strip()) < 50]
    share = len(empty) / len(pages)
    if share > 0.10:
        rep.add("ERROR", "image-only pages",
                f"{len(empty)} of {len(pages)} pages have almost no text "
                "layer; pypdf cannot read them, so rules there are missing")
    elif empty:
        rep.add("INFO", "near-empty pages",
                f"{len(empty)} page{'s' if len(empty) != 1 else ''} without a text layer (pages "
                f"{', '.join(map(str, empty[:12]))}"
                f"{'…' if len(empty) > 12 else ''}); likely blank or "
                "figure pages")
    # wording that suggests the document is not the operative one
    for i, t in enumerate(pages, 1):
        m = STALE.search(t) if i <= 2 else None
        if m and not (m.group(0).lower() == "draft" and i > 2):
            rep.add("ERROR" if i <= 2 else "WARN", "currency",
                    f"p.{i} (front pages) says “{m.group(0)}”: "
                    f"{snippet(t, m)}")
        elif i <= 2 and COVER_ONLY.search(t):
            m = COVER_ONLY.search(t)
            rep.add("WARN", "currency", f"p.{i}: {snippet(t, m)}")
    body = 0
    for i, t in enumerate(pages[2:], 3):
        for m in STALE.finditer(t):
            if m.group(0).lower() in ("repealed", "superseded", "rescinded",
                                      "obsolete", "expired"):
                body += 1
                if body <= 6:
                    rep.add("INFO", "currency (body)",
                            f"p.{i}: {snippet(t, m)}")
    if body > 6:
        rep.add("INFO", "currency (body)", f"{body - 6} more occurrences")
    # dates on the cover vs the adoption date on file
    cover = " ".join(pages[:3])
    dates = sorted({d for d in (m.group(0) for m in DATE.finditer(cover))})
    on_file = meta.get("rules_adopted_or_amended") or ""
    if not dates:
        rep.add("WARN", "cover date",
                "no date found on the first three pages; the document may "
                "not state when it was adopted")
    else:
        file_dates = [d for d in (parse_date(m.group(0))
                                  for m in DATE.finditer(on_file)) if d]
        cover_dates = {d: parse_date(d) for d in dates}
        latest_file = max(file_dates) if file_dates else None
        later = [d for d, v in cover_dates.items()
                 if v and latest_file and v > latest_file]
        if latest_file is None:
            rep.add("WARN", "cover date",
                    f"no date on file to compare with; the cover shows "
                    f"{', '.join(dates)}")
        elif later:
            rep.add("WARN", "cover date",
                    f"the cover shows {', '.join(later)}, later than the "
                    f"date on file ({on_file}); it may have been amended "
                    "after that date, so check the adoption record")
        elif not any(v == latest_file for v in cover_dates.values()):
            rep.add("WARN", "cover date",
                    f"the date on file isn't on the cover (cover: "
                    f"{', '.join(dates)})")
        else:
            rep.add("INFO", "cover date",
                    f"dates on the cover: {', '.join(dates)}")
    if not LEADERS.search("\n".join(pages[:12])):
        rep.add("INFO", "table of contents",
                "no dot-leader contents page found in the first 12 pages; "
                "sections were located by heading text only")


def heading_page(num, pages):
    """Page where `num` starts a heading line (not a contents line)."""
    pat = re.compile(rf"^\s*(?:RULE\s+|Rule\s+|§\s*|Section\s+|Sec\.\s+)?"
                     rf"{re.escape(num.rstrip('.'))}\b", re.M)
    for i, t in enumerate(pages, 1):
        for m in pat.finditer(t):
            line = t[m.start():t.find("\n", m.start())]
            if not LEADERS.search(line):
                return i
    return None


def row_checks(rep, rows, pages, all_rows=()):
    norm = [normalize(t) for t in pages]
    accepted_nums = {}
    for r in rows:
        n = label_number(r["section"])
        if n:
            accepted_nums.setdefault(n.split("(")[0], set()).add(r["field"])
    by_field, by_quote = {}, {}
    for r in rows:
        tag = f"{r['field']} p.{r['page']} “{r['quote'][:40]}…”"
        page = int(r["page"])
        if normalize(r["quote"]) not in norm[page - 1]:
            rep.add("ERROR", "quote not on page", tag)
        if not (r["section"] or "").strip():
            rep.add("ERROR", "section label", f"missing: {tag}")
        else:
            n = label_number(r["section"])
            if n is None:
                rep.add("INFO", "section label",
                        f"no rule number to verify in “{r['section']}” ({tag})")
            elif not any(normalize(n) in x for x in norm[:page]):
                rep.add("WARN", "section label",
                        f"rule number {n} doesn't appear on p.1–{page} "
                        f"({tag})")
        kind = r.get("truncated")
        if kind == "mid-sentence":
            rep.add("WARN", "truncated",
                    f"cut mid-sentence at the length limit: {tag}")
        elif kind == "sentence":
            rep.add("INFO", "shortened",
                    f"ends at a sentence boundary; more text follows on "
                    f"p.{page}: {tag}")
        if STUB.search(r["quote"]):
            rep.add("ERROR", "repealed/reserved",
                    f"the quote mentions a repealed, rescinded or reserved "
                    f"rule; don't publish it as current: {tag}")
        if is_fragment(r["quote"]):
            lead = (r.get("lead_in") or "").strip()
            accepted_page = any(x["page"] == r["page"] and x is not r
                                for x in rows)
            rep.add("INFO", "fragment",
                    ("starts at a sub-item; its lead-in is "
                     + ("on the same page" if lead and not
                        lead.startswith("(lead-in is on") else
                        "on an earlier page")
                     + (" (other accepted rows are on this page)"
                        if accepted_page else "")
                     if lead else
                     "ends without punctuation or starts mid-sentence")
                    + f": {tag}")
        if LEADERS.search(r["quote"]):
            rep.add("ERROR", "contents line", f"dot leaders in quote: {tag}")
        # cross-references: only a reference that limits the rule matters
        for text, num, internal, conditional in references(
                r["quote"], r["section"]):
            if not internal:
                rep.add("INFO", "reference (outside this document)",
                        f"“{text}” in {tag}")
                continue
            hp = heading_page(num, pages)
            covered = num in accepted_nums
            where = (f"heading at p.{hp}" if hp else
                     "no matching heading found (an appendix or table?)")
            if covered:
                rep.add("INFO", "cross-reference",
                        f"“{text}” in {tag}: {where}; also accepted")
            elif conditional:
                cand = [x for x in all_rows if x["page"] == str(hp)
                        and (label_number(x["section"]) or "").split("(")[0]
                        == num]
                rep.add("WARN", "cross-reference (limits this rule)",
                        f"“{text}” in {tag}: {where}; not accepted"
                        + ("; a suggested row for it is in the sheet"
                           if any(x.get("suggested") == "yes" for x in cand)
                           else "; a candidate row for it is in the sheet"
                           if cand else ""))
            else:
                rep.add("INFO", "cross-reference",
                        f"“{text}” in {tag}: {where}; not accepted "
                        "(doesn't limit the rule)")
        by_field.setdefault(r["field"], []).append(r)
        by_quote.setdefault(r["quote"], []).append(r["field"])
    for q, fs in by_quote.items():
        if len(set(fs)) > 1:
            rep.add("INFO", "same passage, several fields",
                    f"“{q[:50]}…” under {', '.join(sorted(set(fs)))}")
    for f, rs in by_field.items():
        nums = {re.sub(r"\s+", " ", n.lower()) for r in rs
                for n in NUMBER.findall(r["quote"])}
        if f in ("spacing_property_line_ft", "spacing_other_wells_ft",
                 "tract_size_rules", "production_limits", "fees") \
                and len(nums) > 1:
            rep.add("INFO", "several values in one field",
                    f"{f}: {', '.join(sorted(nums)[:10])}"
                    f"{'…' if len(nums) > 10 else ''} (a tier or exception "
                    "table? make sure the accepted rows show which applies)")
    for f in FIELDS:
        if f not in by_field:
            rep.add("INFO", "no accepted passage", f)


def audit(slug):
    meta = json.loads((RAW / "review" / f"{slug}.meta.json").read_text())
    pages = pdf_pages(RAW / "pdf" / f"{slug}.pdf")
    with open(RAW / "review" / f"{slug}.candidates.csv",
              encoding="utf-8") as fh:
        all_rows = list(csv.DictReader(fh))
    rows = [r for r in all_rows
            if (r["decision"] or "").strip().lower() in ACCEPT]
    rep = Report()
    document_checks(rep, slug, meta, pages)
    if rows:
        row_checks(rep, rows, pages, all_rows)
    else:
        rep.add("INFO", "rows", "no rows are marked accept yet; row checks "
                "will run once they are")
    text = rep.render(slug, meta, len(rows))
    (RAW / "review" / f"{slug}.audit.md").write_text(text)
    return rep, text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("slug", nargs="?")
    ap.add_argument("--all", action="store_true")
    a = ap.parse_args()
    slugs = ([p.name.split(".")[0] for p in
              sorted((RAW / "review").glob("*.meta.json"))]
             if a.all else [a.slug])
    bad = 0
    for s in slugs:
        rep, text = audit(s)
        print(text)
        bad += len(rep.errors())
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
