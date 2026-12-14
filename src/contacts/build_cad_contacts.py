"""Build office contact records for every Texas county from the
Comptroller's public county directory.

Plain HTML parsing (regex on the page text), no LLM. For each of the 254
counties it records the appraisal district and the tax assessor-collector:
office phone, email, website and addresses, with the page's own "Last
Updated" date and the URL, so every number can be traced to its source.
People's names are not kept: these are office contacts.

Run:  python src/contacts/build_cad_contacts.py
Writes data/curated/county_offices.csv and county_offices_county_offices_manifest.json.
"""
import csv
import json
import re
import sys
import time
from datetime import date
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from http_identity import USER_AGENT  # noqa: E402

BASE = "https://comptroller.texas.gov/taxes/property-tax/county-directory/"
OUT = Path(__file__).resolve().parents[2] / "data/curated"
FIELDS = ["Phone", "Toll Free", "Fax", "Email", "Website",
          "Mailing Address", "Street Address"]
OFFICES = {"Appraisal District": "appraisal_district",
           "Tax Assessor/Collector": "tax_office"}
COLUMNS = ["county", "fips_code", "office", "phone", "toll_free", "email",
           "website", "mailing_address", "street_address", "last_updated",
           "source_url"]


def page_text(html):
    html = re.sub(r"<(script|style).*?</\1>", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def county_links(index_html):
    """[(slug, number, name)] from the directory's county list."""
    return re.findall(r'([a-z]+)\.php">(\d{3}) ([^<]+)', index_html)


def parse_section(text, label):
    """Fields of one office block, or None when the county lists none."""
    start = text.find(f" {label} Last Updated:")
    if start >= 0:
        block = text[start + 1 + len(label):]
    elif label == "Appraisal District" and "Last Updated:" in text:
        # A few pages leave the heading blank: the first block on the page
        # is the appraisal district's.
        block = text[text.find("Last Updated:"):]
    else:
        return None
    # The block ends where the next office heading or the taxing-unit list
    # (or the collecting-unit list) starts.
    for stop in [f" {other} Last Updated:" for other in OFFICES
                 if other != label] + [" Active Taxing Units", " Collecting Unit",
                                       " Consolidated Taxing Units"]:
        cut = block.find(stop)
        if cut > 0:
            block = block[:cut]
    labels = ["Last Updated", "Chief Appraiser", "Taxpayer Liaison",
              "Tax Assessor-Collector"] + FIELDS
    # "Mailing Address" and "Street Address" are headings without a colon.
    pattern = "(" + "|".join(
        re.escape(x) + (":?" if x.endswith("Address") else ":")
        for x in labels) + ")"
    parts = re.split(pattern, block)
    found = {}
    for key, value in zip(parts[1::2], parts[2::2]):
        found.setdefault(key.rstrip(":"), value.strip())
    return found


def clean_phone(value):
    match = re.search(r"\(?\d{3}\)?[-. ]\d{3}-\d{4}", value or "")
    return match.group(0) if match else ""


def clean_site(value):
    value = (value or "").strip()
    if not value or " " in value:
        return ""
    return value if value.startswith("http") else "https://" + value


def record(county, fips, office, fields, url):
    email = (fields.get("Email") or "").strip()
    return {
        "county": county, "fips_code": fips, "office": office,
        "phone": clean_phone(fields.get("Phone")),
        "toll_free": clean_phone(fields.get("Toll Free")),
        "email": email if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)
        else "",
        "website": clean_site(fields.get("Website")),
        "mailing_address": fields.get("Mailing Address", ""),
        "street_address": fields.get("Street Address", ""),
        "last_updated": fields.get("Last Updated", ""),
        "source_url": url,
    }


def build(delay=0.4):
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    index = session.get(BASE, timeout=30)
    index.raise_for_status()
    counties = county_links(index.text)
    if len(counties) != 254:
        raise SystemExit(f"Expected 254 counties, found {len(counties)}: "
                         "the page layout changed.")
    rows, failures = [], []
    for slug, number, name in counties:
        url = f"{BASE}{slug}.php"
        try:
            response = session.get(url, timeout=30)
            response.raise_for_status()
        except requests.RequestException as error:
            failures.append(f"{name}: {error}")
            continue
        text = page_text(response.text)
        for label, office in OFFICES.items():
            fields = parse_section(text, label)
            if fields:
                rows.append(record(name, number, office, fields, url))
        time.sleep(delay)
    return rows, failures


def main():
    rows, failures = build()
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "county_offices.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    appraisal = [r for r in rows if r["office"] == "appraisal_district"]
    manifest = {
        "built": date.today().isoformat(),
        "source": BASE,
        "rows": len(rows),
        "counties_with_appraisal_district": len(appraisal),
        "appraisal_with_phone": sum(bool(r["phone"]) for r in appraisal),
        "appraisal_with_website": sum(bool(r["website"]) for r in appraisal),
        "failed_pages": failures,
    }
    (OUT / "county_offices_manifest.json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
