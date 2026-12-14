import csv

import county_contacts
from contacts import build_cad_contacts as build

PAGE = (
    "county directory Travis - 227 Travis County Tax Notices Translation: "
    "Appraisal District Last Updated: 08/19/2026 Chief Appraiser: A B "
    "Taxpayer Liaison: C D Phone: 512-834-9317 Toll Free: Fax: "
    "Email: info@example.org Website: www.traviscad.org Mailing Address "
    "P.O. Box 1 Austin, TX 78714 Street Address 850 E. Anderson Ln. "
    "Austin, TX 78752 Active Taxing Units 227-000-00 Travis County "
    "Tax Assessor/Collector Last Updated: 04/29/2025 Tax "
    "Assessor-Collector: E F Phone: 512-854-9473 Website: www.tax.gov "
    "Mailing Address P.O. Box 2 Street Address 2433 Ridgepoint Dr. "
    "Collecting Unit Travis County Footer text")


def test_parses_appraisal_block_and_stops_at_taxing_units():
    f = build.parse_section(PAGE, "Appraisal District")
    rec = build.record("Travis", "227", "appraisal_district", f, "u")
    assert rec["phone"] == "512-834-9317"
    assert rec["website"] == "https://www.traviscad.org"
    assert rec["street_address"] == "850 E. Anderson Ln. Austin, TX 78752"
    assert rec["last_updated"] == "08/19/2026"
    assert "Chief" not in str(rec.values())


def test_tax_office_block_stops_at_collecting_unit():
    f = build.parse_section(PAGE, "Tax Assessor/Collector")
    rec = build.record("Travis", "227", "tax_office", f, "u")
    assert rec["street_address"] == "2433 Ridgepoint Dr."
    assert rec["phone"] == "512-854-9473"


def test_untitled_first_block_is_the_appraisal_district():
    text = ("Translation: Last Updated:08/15/2023 Chief Appraiser: X "
            "Phone: 254-897-4094 Website: www.somervellcad.net Mailing "
            "Address 1 Main St. Active Taxing Units Tax Assessor/Collector "
            "Last Updated: 02/21/2025")
    f = build.parse_section(text, "Appraisal District")
    assert f["Phone"] == "254-897-4094"


def test_shipped_directory_covers_every_county():
    with open(county_contacts.PATH, newline="") as handle:
        rows = list(csv.DictReader(handle))
    appraisal = [r for r in rows if r["office"] == "appraisal_district"]
    assert len(appraisal) == 254
    assert all(r["phone"] and r["source_url"] for r in appraisal)


def test_contact_text_handles_county_suffix_and_unknowns():
    assert county_contacts.contact_text("Burnet County") == \
        county_contacts.contact_text("burnet")
    assert county_contacts.contact_text("Burnet").startswith("512-")
    assert county_contacts.contact_text("Nowhere") == ""
    assert county_contacts.contact_text(None) == ""
