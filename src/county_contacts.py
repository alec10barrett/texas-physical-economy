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


def _site(url):
    url = (url or "").strip()
    return url if not url or url.lower().startswith("http") else "https://" + url


def _tel(phone):
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return f"tel:+1{digits}" if len(digits) == 10 else ""


def directory(county):
    """Who to call in a county, as rows of dicts: office, why, phone, tel,
    website, updated, source. Appraisal district, tax assessor-collector and
    the TxDOT district office; groundwater districts are added by callers
    (their directory lives with the water data). Empty offices are skipped."""
    rows = []
    for kind, label, why in (
            ("appraisal_district", "Appraisal district",
             "Tax record, owner of record, acreage, ag valuation"),
            ("tax_office", "Tax assessor-collector",
             "Tax bills and any taxes owed on the tract")):
        rec = office(county, kind)
        if rec and (rec.get("phone") or rec.get("website")):
            rows.append({"office": label, "why": why,
                         "phone": rec.get("phone", ""),
                         "tel": _tel(rec.get("phone")),
                         "website": _site(rec.get("website")),
                         "updated": rec.get("last_updated", ""),
                         "source": rec.get("source_url", "")})
    d = txdot_district(county)
    if d.get("district_phone"):
        rows.append({"office": f"TxDOT {d['district_name']} District",
                     "why": "Driveway permits on state highways and "
                            "farm-to-market roads",
                     "phone": d["district_phone"],
                     "tel": _tel(d["district_phone"]),
                     "website": _site(d.get("district_url")),
                     "updated": "", "source": d.get("district_url", "")})
    return rows


WATER_PATH = Path(__file__).resolve().parents[1] / \
    "data/curated/water_system_contacts.csv"


def _norm(name):
    import re
    return " ".join(re.sub(r"[^A-Z0-9]+", " ", (name or "").upper()).split())


@lru_cache(maxsize=1)
def _water_rows():
    try:
        with open(WATER_PATH, newline="") as handle:
            rows = list(csv.DictReader(handle))
    except FileNotFoundError:
        return {}, {}
    by_id = {r["pwsid"]: r for r in rows}
    by_name = {}
    for r in rows:
        by_name.setdefault(_norm(r["pws_name"]), []).append(r)
    return by_id, by_name


def water_system_phone(pwsid=None, name=None):
    """Phone for a community water system, from EPA's drinking-water
    records (organizational phones only). By PWS ID first; by name only when
    exactly one system has that name. '' when unknown."""
    by_id, by_name = _water_rows()
    rec = by_id.get((pwsid or "").strip())
    if not rec and name:
        matches = by_name.get(_norm(name), [])
        rec = matches[0] if len(matches) == 1 else None
    if not rec:
        return ""
    ext = f" ext. {rec['phone_ext']}" if rec.get("phone_ext") else ""
    return rec["phone"] + ext
