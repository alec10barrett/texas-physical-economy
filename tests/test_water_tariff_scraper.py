import csv
import io
import json

import pytest
from pypdf import PdfWriter

from ingestion import scrape_water_tariffs as scraper


def source(**overrides):
    return {
        "source_id": "sample_tariff",
        "utility_name": "Sample Water Supply Corporation",
        "source_type": "utility_tariff",
        "source_url": "https://example.org/tariff.pdf",
        "source_note": "Public tariff document.",
        **overrides,
    }


def test_source_registry_rejects_non_https_and_duplicate_ids(tmp_path):
    path = tmp_path / "sources.json"
    path.write_text(json.dumps({
        "schema_version": 1,
        "sources": [source(source_url="http://example.org/tariff.pdf")],
    }))
    with pytest.raises(ValueError, match="HTTPS"):
        scraper.load_sources(path)

    path.write_text(json.dumps({
        "schema_version": 1,
        "sources": [source(), source()],
    }))
    with pytest.raises(ValueError, match="unique"):
        scraper.load_sources(path)


def test_extract_candidates_keeps_fee_context_and_marks_for_review():
    rows = scraper.extract_candidates(
        source(),
        [(1, "3/4-inch tap fee $900\nMembership fee $50\n"
             "Monthly charge $35 per month")],
        "a" * 64, "tariff.pdf", "2026-12-07T00:00:00+00:00")
    assert [(row["fee_type"], row["amount_usd"], row["meter_size"])
            for row in rows] == [
                ("tap_fee", "900.00", "3/4-inch"),
                ("membership_fee", "50.00", "3/4-inch"),
            ]
    assert all(row["evidence_status"] == "needs_manual_review" for row in rows)


def test_range_bounds_are_not_misrepresented_as_separate_quotes():
    rows = scraper.extract_candidates(
        source(),
        [(1, "Membership fee ranges from $50 to $250.")],
        "a" * 64, "tariff.pdf", "2026-12-07T00:00:00+00:00")
    assert [(row["amount_usd"], row["amount_role"]) for row in rows] == [
        ("50.00", "range_low"),
        ("250.00", "range_high"),
    ]


def test_html_and_pdf_text_extraction():
    html, kind = scraper._document_pages(
        b"<p>3/4-inch tap fee $900</p>", "text/html",
        "https://example.org/tariff")
    assert kind == "html" and "tap fee $900" in html[0][1]

    pdf = PdfWriter()
    pdf.add_blank_page(width=72, height=72)
    buffer = io.BytesIO()
    pdf.write(buffer)
    pages, kind = scraper._document_pages(
        buffer.getvalue(), "application/pdf",
        "https://example.org/tariff.pdf")
    assert kind == "pdf" and len(pages) == 1


def test_collect_writes_candidate_csv_and_manifest(tmp_path, monkeypatch):
    class FakeResponse:
        headers = {"Content-Type": "text/html", "Last-Modified": "Mon"}
        url = "https://example.org/tariff"

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def raise_for_status(self):
            return None

        def iter_content(self, _size):
            yield b"<p>3/4-inch tap fee $900</p>"

    class FakeSession:
        headers = {}

        def get(self, *_args, **_kwargs):
            return FakeResponse()

    monkeypatch.setattr(scraper.time, "sleep", lambda _seconds: None)
    output = tmp_path / "processed"
    raw = tmp_path / "raw"
    rows = scraper.collect([source(source_url="https://example.org/tariff")],
                           output, raw, FakeSession())

    assert len(rows) == 1 and rows[0]["amount_usd"] == "900.00"
    with (output / "candidates.csv").open(newline="") as handle:
        assert next(csv.DictReader(handle))["evidence_status"] == \
            "needs_manual_review"
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["manual_review_required"] is True
    assert manifest["sources"][0]["sha256"] == rows[0]["source_sha256"]
