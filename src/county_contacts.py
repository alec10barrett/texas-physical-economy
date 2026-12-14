"""Office contacts for each Texas county, from data/curated/county_offices.csv
(built by src/contacts/build_cad_contacts.py from the Comptroller's county
directory). Phone and website only, with the directory's last-updated date."""
import csv
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "data/curated/county_offices.csv"
KINDS = ("appraisal_district", "tax_office")
TXDOT_PATH = Path(__file__).resolve().parents[1] / \
    "data/curated/txdot_county_districts.csv"


@lru_cache(maxsize=1)
def _rows():
    try:
        with open(PATH, newline="") as handle:
            return {(r["county"].lower(), r["office"]): r
                    for r in csv.DictReader(handle)}
    except FileNotFoundError:
        return {}


def office(county, kind="appraisal_district"):
    """The record for a county's office, or {} when there isn't one."""
    name = (county or "").lower().removesuffix(" county").strip()
    return dict(_rows().get((name, kind)) or {})


def contact_text(county, kind="appraisal_district"):
    """'512-756-8291 · burnet-cad.org', or '' when the county has none."""
    rec = office(county, kind)
    site = (rec.get("website") or "").removeprefix("https://") \
        .removeprefix("http://").rstrip("/")
    return " · ".join(x for x in (rec.get("phone"), site) if x)


@lru_cache(maxsize=1)
def _txdot_rows():
    try:
        with open(TXDOT_PATH, newline="") as handle:
            return {r["county"].lower(): r for r in csv.DictReader(handle)}
    except FileNotFoundError:
        return {}


def txdot_district(county):
    """The TxDOT district serving a county: number, name, phone, address."""
    name = (county or "").lower().removesuffix(" county").strip()
    return dict(_txdot_rows().get(name) or {})
