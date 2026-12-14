"""Phone numbers for Texas community water systems, from EPA's public
drinking-water records (SDWIS, via the Envirofacts API). No LLM.

Joined in the app by the system's PWS ID, which the TWDB service-area layer
already carries. Privacy rule: the records name a contact person for many
small systems, so only the phone number is kept (never a name or email), and
only when it plausibly belongs to an organization: the system is owned by a
local, state or federal government or a tribe, or its own name reads like an
organization (water supply corporation, MUD, utility, company, ...). A small
private system named for a person is skipped.

Run:  python src/contacts/build_water_system_contacts.py
Writes data/curated/water_system_contacts.csv and
water_system_contacts_manifest.json.
"""
import csv
import json
import re
import sys
from datetime import date
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from http_identity import USER_AGENT  # noqa: E402

BASE = ("https://data.epa.gov/efservice/WATER_SYSTEM/PRIMACY_AGENCY_CODE/TX/"
        "PWS_TYPE_CODE/CWS/PWS_ACTIVITY_CODE/A")
OUT = Path(__file__).resolve().parents[2] / "data/curated"
COLUMNS = ["pwsid", "pws_name", "owner_type", "population_served", "phone",
           "phone_ext", "source_url"]
OWNER_OK = {"L", "S", "F", "N", "M"}   # local, state, federal, tribal, mixed
ORG_WORDS = re.compile(
    r"\b(WSC|W\.?S\.?C|WATER|SUPPLY|CORP|CORPORATION|COMPANY|CO|INC|LLC|LP|"
    r"UTILIT\w*|DISTRICT|MUD|SUD|WCID|PUD|FWSD|CITY|TOWN|VILLAGE|COOP\w*|"
    r"ASSOCIATION|ASSN|AUTHORITY|SYSTEM|SERVICES?|MUNICIPAL|COUNTY|ISD|"
    r"SCHOOL|PARK|ESTATES|SUBDIVISION|HOA)\b", re.IGNORECASE)


def clean_phone(value):
    match = re.search(r"\(?(\d{3})\)?[-. ]*(\d{3})[-. ]*(\d{4})", value or "")
    return f"{match.group(1)}-{match.group(2)}-{match.group(3)}" if match \
        else ""


def organizational(record):
    return (record.get("owner_type_code") in OWNER_OK
            or bool(ORG_WORDS.search(record.get("pws_name") or "")))


def to_row(record):
    """A contact row, or None when there's no usable organizational phone."""
    pwsid = (record.get("pwsid") or "").strip()
    phone = clean_phone(record.get("phone_number"))
    if not pwsid.startswith("TX") or not phone or not organizational(record):
        return None
    ext = re.sub(r"\D", "", record.get("phone_ext_number") or "")
    return {"pwsid": pwsid, "pws_name": (record.get("pws_name") or "").strip(),
            "owner_type": record.get("owner_type_code") or "",
            "population_served": record.get("population_served_count") or "",
            "phone": phone, "phone_ext": ext,
            "source_url": f"{BASE.split('/WATER_SYSTEM')[0]}/WATER_SYSTEM/"
                          f"PWSID/{pwsid}/JSON"}


def fetch_all(session, page=1000):
    total = session.get(BASE + "/COUNT/JSON", timeout=60).json()[0][
        "TOTALQUERYRESULTS"]
    records = []
    for start in range(0, total, page):
        response = session.get(f"{BASE}/rows/{start}:{start + page - 1}/JSON",
                               timeout=120)
        response.raise_for_status()
        records += response.json()
    if len(records) < total * 0.98:
        raise SystemExit(f"Expected about {total} systems, got "
                         f"{len(records)}.")
    return records, total


def main():
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    records, total = fetch_all(session)
    rows = [r for r in (to_row(x) for x in records) if r]
    rows.sort(key=lambda r: r["pwsid"])
    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "water_system_contacts.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    manifest = {
        "built": date.today().isoformat(),
        "source": "EPA Envirofacts WATER_SYSTEM (SDWIS), Texas community "
                  "water systems, active",
        "systems_in_source": total, "systems_with_phone": len(rows),
        "kept_rule": "owner is government/tribal/mixed, or the system's own "
                     "name reads like an organization; phone only, no names "
                     "or emails stored"}
    (OUT / "water_system_contacts_manifest.json").write_text(
        json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
