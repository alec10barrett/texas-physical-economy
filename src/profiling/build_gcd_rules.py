"""Verify and publish the cited groundwater-district rules dataset.

Input:  data/raw/external/gcd_rules/<slug>.json  (one per district; each rule
        field carries a plain-English value, a verbatim quote, the rule
        section and PDF page) and the source PDFs in gcd_rules/pdf/.
Output: data/processed/gcd_rules/gcd_rules.json   verified rules, by district
        data/processed/gcd_rules/gcd_rules_audit.csv  every field + status

Every quote is re-checked against text extracted here from the district's
own PDFs (whitespace, curly quotes and hyphenation normalized). A field
whose quote can't be found is dropped from the published dataset.

Run:
  python src/profiling/build_gcd_rules.py
"""

import json
import re
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/external/gcd_rules"
OUT = ROOT / "data/processed/gcd_rules"

FIELD_LABELS = {
    "registration_required": "Registration",
    "drilling_permit_required": "Permit or exemption",
    "tract_size_rules": "Tract size",
    "spacing_property_line_ft": "Distance from property line",
    "spacing_other_wells_ft": "Distance from other wells",
    "application_before_drilling": "Before drilling",
    "production_limits": "Production limits / meters",
    "fees": "Fees",
    "other_notable": "Also note",
}


def normalize(text):
    text = re.sub(r"-\s*\n\s*", "", text or "")     # line-break hyphenation
    text = text.replace("’", "'").replace("‘", "'")
    text = text.replace("“", '"').replace("”", '"')
    text = text.replace("–", "-").replace("—", "-")
    text = re.sub(r"\s+", " ", text)
    return text.strip().lower()


def pdf_text(paths, extractor="pdfplumber"):
    """Text of the district's PDFs. Records written by gcd_apply_review.py
    use pypdf; older records keep pdfplumber (it reads a few table layouts
    that pypdf scrambles)."""
    if extractor == "pypdf":
        from gcd_text import full_text
        return full_text(paths)
    import pdfplumber
    chunks = []
    for path in paths:
        try:
            with pdfplumber.open(path) as pdf:
                chunks.extend(page.extract_text() or "" for page in pdf.pages)
        except Exception as exc:  # unreadable PDF: its quotes fail
            print(f"  could not read {path.name}: {exc}")
    return normalize("\n".join(chunks))


def entries(value):
    """A field is one {value, quote, ...} object or a list of them."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    published, audit = {}, []
    for path in sorted(RAW.glob("*.json")):
        record = json.loads(path.read_text())
        slug = record["slug"]
        pdfs = sorted((RAW / "pdf").glob(f"{slug}*.pdf"))
        print(f"{record['district_name']}: {len(pdfs)} PDF(s)")
        text = pdf_text(pdfs, record.get("extractor", "pdfplumber"))
        fields_out = {}
        for field, value in (record.get("fields") or {}).items():
            kept = []
            for item in entries(value):
                quote = normalize(item.get("quote"))
                ok = bool(quote) and quote in text
                audit.append({
                    "district": record["district_name"], "field": field,
                    "section": item.get("section"), "verified": ok,
                    "quote": item.get("quote"),
                })
                if ok:
                    kept.append({k: item.get(k) for k in
                                 ("value", "quote", "section", "page")})
            if kept:
                fields_out[field] = kept
        notes = record.get("extraction_notes") or ""
        cautions = []
        if not record.get("rules_adopted_or_amended"):
            cautions.append("The rules document doesn't state its own "
                            "adoption date; confirm with the district that "
                            "it is the current version.")
        if re.search(r"internet archive|archive\.org|wayback", notes,
                     re.IGNORECASE):
            cautions.append("Checked against an archived copy of the "
                            "district's rules PDF because the district's "
                            "site was unavailable.")
        published[record["district_name"]] = {
            "cautions": cautions,
            "rules_document_title": record.get("rules_document_title"),
            "rules_url": record.get("rules_url"),
            "rules_page_url": record.get("rules_page_url"),
            "rules_adopted_or_amended": record.get("rules_adopted_or_amended"),
            "retrieved_at_utc": record.get("retrieved_at_utc"),
            "extraction_notes": record.get("extraction_notes"),
            "quotes_only": record.get("extractor") == "pypdf",
            "fields": fields_out,
        }
    (OUT / "gcd_rules.json").write_text(json.dumps(
        {"field_labels": FIELD_LABELS, "districts": published}, indent=2))
    audit = pd.DataFrame(audit)
    audit.to_csv(OUT / "gcd_rules_audit.csv", index=False)
    print(f"\n{len(published)} districts; quotes verified: "
          f"{int(audit['verified'].sum())} of {len(audit)}")
    failed = audit[~audit["verified"]]
    if not failed.empty:
        print("Dropped (quote not found):")
        print(failed[["district", "field", "section"]].to_string(index=False))



def check_curated_params():
    """Every curated feasibility parameter must point at a district and a
    rule field that survived verification."""
    curated_path = ROOT / "data/curated/gcd_feasibility_params.json"
    if not curated_path.exists():
        return
    curated = json.loads(curated_path.read_text())["districts"]
    verified = json.loads((OUT / "gcd_rules.json").read_text())["districts"]
    problems = []
    for district, params in curated.items():
        if district not in verified:
            problems.append(f"{district}: not in verified rules")
            continue
        fields = verified[district]["fields"]
        for name, ref in params.get("sources", {}).items():
            field = ref.split(" / ")[0].strip()
            if field not in fields:
                problems.append(f"{district}: '{name}' cites missing field "
                                f"'{field}'")
    if problems:
        print("Curated feasibility parameters need review:")
        for problem in problems:
            print("  -", problem)
    else:
        print(f"Curated feasibility parameters: all {len(curated)} districts "
              "cite verified rule fields.")


if __name__ == "__main__":
    main()
    check_curated_params()
