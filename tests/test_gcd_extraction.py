"""GCD rules extraction is deterministic and verbatim: pypdf text, keyword
candidates, human selection, no generated text."""
import csv
import json
import sys
from pathlib import Path

import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/profiling"))
import build_gcd_rules  # noqa: E402
import gcd_apply_review  # noqa: E402
import gcd_candidates  # noqa: E402
import gcd_text  # noqa: E402

PAGE1 = [
    "Rule 3.1 Well Registration",
    "(a) Every exempt well, including a domestic well, must be registered",
    "with the District before it is drilled or completed.",
    "Rule 3.2 Spacing",
    "(a) A new well must be at least 50 feet from the nearest property line",
    "and at least 300 feet from an existing well.",
]
PAGE2 = [
    "Rule 5.1 Fees",
    "(a) The application fee for a well permit is $250.",
]


def make_pdf(path):
    c = canvas.Canvas(str(path), pagesize=letter)
    for lines in (PAGE1, PAGE2):
        y = 720
        c.drawString(72, 760, "Test GCD Rules - Page header")
        for line in lines:
            c.drawString(72, y, line)
            y -= 16
        c.showPage()
    c.save()


def test_normalizers_agree():
    for s in ("Table 1 –\nOfficial", "well-\nhead  spacing", "“Quote” — x"):
        assert gcd_text.normalize(s) == build_gcd_rules.normalize(s)
        assert gcd_text.normalize(gcd_text.clean(s)) == gcd_text.normalize(s)


def test_candidates_are_verbatim_and_found(tmp_path):
    pdf = tmp_path / "r.pdf"
    make_pdf(pdf)
    pages = gcd_text.pdf_pages(pdf)
    rows = gcd_candidates.candidates(gcd_candidates.strip_running_lines(pages))
    whole = gcd_text.normalize("\n".join(pages))
    assert rows and all(gcd_text.normalize(r["quote"]) in whole for r in rows)
    by = {}
    for r in rows:
        by.setdefault(r["field"], []).append(r)
    assert any("registered" in r["quote"] and r["page"] == 1
               for r in by["registration_required"])
    assert any("50 feet" in r["quote"] for r in by["spacing_property_line_ft"])
    assert any("$250" in r["quote"] and r["page"] == 2 for r in by["fees"])
    assert all(r["decision"] == "" for r in rows)     # nothing pre-accepted


def test_apply_uses_only_accepted_rows_and_rejects_edited_quotes(
        tmp_path, monkeypatch):
    raw = tmp_path / "gcd"
    (raw / "pdf").mkdir(parents=True)
    (raw / "review").mkdir()
    pdf = raw / "pdf" / "test-gcd.pdf"
    make_pdf(pdf)
    meta = {"district_name": "Test GCD", "slug": "test-gcd",
            "rules_document_title": "T", "rules_url": "u",
            "rules_page_url": "", "rules_adopted_or_amended": "",
            "retrieved_at_utc": "2026-01-01T00:00:00Z",
            "pdf_sha256": gcd_text.sha256(pdf)}
    (raw / "review" / "test-gcd.meta.json").write_text(json.dumps(meta))
    rows = gcd_candidates.candidates(
        gcd_candidates.strip_running_lines(gcd_text.pdf_pages(pdf)))
    fee = next(r for r in rows if r["field"] == "fees")
    fee["decision"] = "accept"
    sheet = raw / "review" / "test-gcd.candidates.csv"

    def write(rs):
        with open(sheet, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rs)

    monkeypatch.setattr(gcd_apply_review, "RAW", raw)
    monkeypatch.setattr(sys, "argv", ["x", "test-gcd", "--dry-run"])
    write(rows)
    gcd_apply_review.main()                      # dry run passes
    fee["quote"] = fee["quote"].replace("$250", "$25")   # hand-edited quote
    write(rows)
    with pytest.raises(SystemExit, match="isn't on that page"):
        gcd_apply_review.main()


def test_cleaning_helpers():
    # table-of-contents lines are recognised, body text is not
    assert gcd_candidates.is_toc("3.2. Spacing from Wells ........ 12")
    assert not gcd_candidates.is_toc("The well must be 50 feet from a line.")
    # section labels: leaders and page numbers off, body text cut at colon,
    # wrapped titles joined
    assert gcd_candidates.section_label(
        "§ 711.20 Eligibility for Exempt Well Status ........ 711-11"
    ) == "§ 711.20 Eligibility for Exempt Well Status"
    assert gcd_candidates.section_label(
        "2.15. Well Exemptions: Wells exempt from permitting under TWC"
    ) == "2.15. Well Exemptions"
    assert gcd_candidates.section_label(
        "1.6. General Requirements for Applications, Registrations and",
        "Reports") == (
        "1.6. General Requirements for Applications, Registrations and "
        "Reports")
    # body text that starts with a heading word is not a heading
    assert not gcd_candidates.is_heading(
        "Chapter 36, as amended; and (9) any other information the District")
    assert gcd_candidates.is_heading("RULE 5 -- REQUIRED REGISTRATION")
    assert gcd_candidates.is_heading("2.15. Well Exemptions: Wells exempt")
    # fragments and truncation are flagged, not fixed
    assert gcd_candidates.is_fragment("B. The Well shall be metered;") is True
    assert gcd_candidates.is_fragment("A. The Well shall be metered;") is False
    assert gcd_candidates.is_fragment("C. The Operator shall report") is True
    assert gcd_candidates.is_fragment("the well is exempt.") is True
    q, cut = gcd_candidates.trim("word " * 400)
    assert cut and len(q) <= gcd_candidates.MAX_QUOTE


# ---------------------------------------------------------------- audit

import gcd_audit  # noqa: E402


def _audit_fixture(tmp_path, monkeypatch, pages, adopted, accept=()):
    raw = tmp_path / "gcd"
    (raw / "pdf").mkdir(parents=True)
    (raw / "review").mkdir()
    pdf = raw / "pdf" / "t.pdf"
    c = canvas.Canvas(str(pdf), pagesize=letter)
    for lines in pages:
        y = 740
        for line in lines:
            c.drawString(60, y, line)
            y -= 16
        c.showPage()
    c.save()
    meta = {"district_name": "T GCD", "slug": "t", "rules_document_title": "T",
            "rules_url": "u", "rules_page_url": "", "retrieved_at_utc": "x",
            "rules_adopted_or_amended": adopted,
            "pdf_sha256": gcd_text.sha256(pdf), "pages": len(pages)}
    (raw / "review" / "t.meta.json").write_text(json.dumps(meta))
    rows = gcd_candidates.candidates(
        gcd_candidates.strip_running_lines(gcd_text.pdf_pages(pdf)))
    for r in rows:
        r["decision"] = "accept" if any(a in r["quote"] for a in accept) else ""
    with open(raw / "review" / "t.candidates.csv", "w", newline="",
              encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    monkeypatch.setattr(gcd_audit, "RAW", raw)
    return gcd_audit.audit("t")[0]


def levels(rep, check):
    return [lv for lv, c, _ in rep.items if c == check]


def test_audit_flags_stale_cover_and_later_cover_date(tmp_path, monkeypatch):
    pages = [["Test District Rules DRAFT", "Adopted January 5, 2020",
              "Amended March 3, 2024"], PAGE1, PAGE2]
    rep = _audit_fixture(tmp_path, monkeypatch, pages,
                         "Adopted January 5, 2020")
    assert "ERROR" in levels(rep, "currency")          # "draft" on the cover
    assert "WARN" in levels(rep, "cover date")         # later date than on file


def test_audit_cross_references_and_row_checks(tmp_path, monkeypatch):
    p2 = ["Rule 4.5 Exempt Wells",
          "(a) A domestic well is exempt from permitting, subject to Rule 4.6,",
          "but it must be registered with the District before it is drilled.",
          "Rule 4.6 Meters",
          "(a) An exempt well shall be metered if it produces more than",
          "25,000 gallons per day."]
    pages = [["Test Groundwater Conservation District Rules",
              "Adopted January 5, 2020, effective immediately"], p2]
    rep = _audit_fixture(tmp_path, monkeypatch, pages,
                         "Adopted January 5, 2020",
                         accept=("exempt from permitting",))
    assert not rep.errors()
    refs = [(lv, t) for lv, c, t in rep.items
            if c == "cross-reference (limits this rule)"]
    assert any("Rule 4.6" in t and "not accepted" in t and lv == "WARN"
               for lv, t in refs)           # "subject to" limits the rule
    assert any("candidate row" in t for _, t in refs)   # 4.6 is a candidate
    assert any(c == "no accepted passage" for _, c, _ in rep.items)
    assert levels(rep, "cover date") == ["INFO"]


def test_trim_kinds():
    whole, k = gcd_candidates.trim("A short rule. It ends here.")
    assert k == ""
    long_ok = "Sentence one is here. " * 40            # ~880 chars
    q, k = gcd_candidates.trim(long_ok)
    assert k == "sentence" and q.endswith(".") and len(q) <= 700
    q, k = gcd_candidates.trim("word " * 400)
    assert k == "mid-sentence"


def test_stub_units_are_not_merged_and_subitems_get_a_lead_in(tmp_path):
    pdf = tmp_path / "r.pdf"
    c = canvas.Canvas(str(pdf), pagesize=letter)
    y = 740
    for line in [
            "3.3. Auxiliary Well: Repealed November 15, 2022.",
            "3.4. Replacement Well Spacing: A replacement well must be at",
            "least 50 feet from the nearest property line and any other well.",
            "3.5. Registration: Every exempt well must be registered before it",
            "is drilled, and the owner shall provide all of the following:",
            "A. The name and address of the owner of the well;",
            "B. The location of the well and the size of the tract;"]:
        c.drawString(60, y, line)
        y -= 16
    c.showPage()
    c.save()
    pages = gcd_text.pdf_pages(pdf)
    rows = gcd_candidates.candidates(pages, suggest=False)
    assert rows and not any("Repealed" in r["quote"] for r in rows)
    assert not any(r["stale"] for r in rows)
    sub = [r for r in rows if r["quote"].startswith("B. ")]
    if sub:                                   # B. has the registration lead-in
        assert "must be registered" in sub[0]["lead_in"]


def test_suggested_rows_follow_references():
    pages = ["Rule 4.5 Exempt Wells\n(a) A domestic well is exempt from "
             "permitting, subject to Rule 7.1, but it must be registered "
             "with the District before it is drilled.\n"
             "Rule 7.1 Definitions\n(a) Terms in these rules have the "
             "meanings given in the Act and the Water Code."]
    rows = gcd_candidates.candidates(pages)
    sug = [r for r in rows if r["suggested"] == "yes"]
    assert any("7.1 Definitions" in r["quote"] and r["decision"] == ""
               and "Rule 7.1" in r["notes"] for r in sug)
    whole = gcd_text.normalize("\n".join(pages))
    assert all(gcd_text.normalize(r["quote"]) in whole for r in rows)
    # "permitting" counts as a permit word
    assert any(r["field"] == "drilling_permit_required" for r in rows)


def test_audit_errors_on_accepted_repealed_text(tmp_path, monkeypatch):
    pages = [["Test Groundwater Conservation District Rules",
              "Adopted January 5, 2020, effective immediately"],
             ["Rule 4.5 Exempt Wells",
              "(a) A domestic well is exempt from permitting. Former Rule",
              "4.4, the old exemption, was Repealed March 1, 2019 and may",
              "not be relied on for any well drilled after that date."]]
    rep = _audit_fixture(tmp_path, monkeypatch, pages,
                         "Adopted January 5, 2020", accept=("exempt from",))
    assert "ERROR" in levels(rep, "repealed/reserved")
