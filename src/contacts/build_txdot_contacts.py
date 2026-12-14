"""Build a county -> TxDOT district contact table, with no LLM.

* Which district serves each county: TxDOT's published Texas_County_Boundaries
  layer (TXDOT_DIST_NBR per county), joined to TxDOT_Districts for names.
* Each district's main phone and street address: parsed from the district's
  own page on txdot.gov ("call 512-832-7000 7901 N. I-35 Austin, TX 78753").

Run:  python src/contacts/build_txdot_contacts.py
Writes data/curated/txdot_county_districts.csv and
txdot_county_districts_manifest.json.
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

ARCGIS = ("https://services.arcgis.com/KTcxiTD9dsQw4r7Z/ArcGIS/rest/services/"
          "{}/FeatureServer/0/query")
PAGE = "https://www.txdot.gov/about/districts/{}-district.html"
OUT = Path(__file__).resolve().parents[2] / "data/curated"
COLUMNS = ["county", "fips_code", "district_number", "district_name",
           "district_phone", "district_address", "district_url"]


def features(session, service, fields):
    response = session.get(ARCGIS.format(service), params={
        "where": "1=1", "outFields": fields, "returnGeometry": "false",
        "resultRecordCount": 1000, "f": "json"}, timeout=40)
    response.raise_for_status()
    return [f["attributes"] for f in response.json()["features"]]


def page_text(html):
    html = re.sub(r"<(script|style).*?</\1>", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def parse_district_page(text, name):
    """(phone, address) from '<Name> District ... call 512-832-7000 7901 N.
    I-35 Austin , TX 78753 -->'."""
    match = re.search(
        r"call (\d{3}-\d{3}-\d{4}) (.+?\bTX\s+\d{5})", text)
    if not match:
        return "", ""
    address = re.sub(r"\s+,", ",", match.group(2)).strip()
    return match.group(1), address


def slug(name):
    return name.lower().replace(" ", "-")


def build(delay=0.4):
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    counties = features(session, "Texas_County_Boundaries",
                        "CNTY_NM,FIPS_ST_CNTY_CD,TXDOT_DIST_NBR")
    districts = {d["TXDOT_DIST_NBR"]: d["TXDOT_DIST_NM"] for d in features(
        session, "TxDOT_Districts", "TXDOT_DIST_NBR,TXDOT_DIST_NM")}
    if len(counties) != 254 or len(districts) != 25:
        raise SystemExit(f"Expected 254 counties and 25 districts, got "
                         f"{len(counties)} and {len(districts)}.")
    info, failures = {}, []
    for number, name in sorted(districts.items()):
        url = PAGE.format(slug(name))
        try:
            response = session.get(url, timeout=30)
            response.raise_for_status()
            phone, address = parse_district_page(
                page_text(response.text), name)
        except requests.RequestException as error:
            failures.append(f"{name}: {error}")
            phone = address = ""
        if not phone:
            failures.append(f"{name}: no phone/address found on {url}")
        info[number] = (phone, address, url)
        time.sleep(delay)
    rows = []
    for c in sorted(counties, key=lambda c: c["CNTY_NM"]):
        number = c["TXDOT_DIST_NBR"]
        phone, address, url = info[number]
        rows.append({
            "county": c["CNTY_NM"],
            "fips_code": c["FIPS_ST_CNTY_CD"],
            "district_number": number,
            "district_name": districts[number],
            "district_phone": phone, "district_address": address,
            "district_url": url})
    return rows, failures


def main():
    rows, failures = build()
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "txdot_county_districts.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    manifest = {
        "built": date.today().isoformat(),
        "sources": [ARCGIS.format("Texas_County_Boundaries"), PAGE],
        "counties": len(rows),
        "districts": len({r["district_number"] for r in rows}),
        "with_phone": sum(bool(r["district_phone"]) for r in rows),
        "problems": failures,
    }
    (OUT / "txdot_county_districts_manifest.json").write_text(
        json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
