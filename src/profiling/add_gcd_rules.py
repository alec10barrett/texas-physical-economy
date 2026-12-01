"""Add (or update) one groundwater district's rules from a YAML entry.

  python src/profiling/add_gcd_rules.py path/to/district.yaml [--dry-run]

Steps:
1. Validate the entry (template: config/gcd_rules_template.yaml).
2. Write data/raw/external/gcd_rules/<slug>.json.
3. Re-run the quote verifier (build_gcd_rules.py) against the PDF(s).
4. Add the lot-yield parameters to data/curated/gcd_feasibility_params.json
   only if every field they cite survived verification; otherwise refuse.
5. Rebuild coverage (build_gcd_coverage.py).
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/external/gcd_rules"
CURATED = ROOT / "data/curated/gcd_feasibility_params.json"
DIRECTORY = ROOT / "data/processed/water_context/gcd_directory.csv"
sys.path.insert(0, str(Path(__file__).resolve().parent))

REQUIRED = ("district_name", "slug", "rules_document_title", "rules_url",
            "fields")
FIELDS = ("registration_required", "drilling_permit_required",
          "tract_size_rules", "spacing_property_line_ft",
          "spacing_other_wells_ft", "application_before_drilling",
          "production_limits", "fees", "other_notable")
PARAMS = ("exempt_tract_gt_acres", "small_lot_path", "min_lot_acres",
          "one_well_per_acres", "property_line_setback_ft", "well_spacing_ft",
          "shared_well_max_households", "subdivision_wells_not_exempt",
          "exempt_gpd_limit")


def validate(entry, directory_names, pdf_dir=RAW / "pdf"):
    """List of problems (empty = valid)."""
    problems = [f"missing {key}" for key in REQUIRED if not entry.get(key)]
    name = entry.get("district_name")
    if name and name not in directory_names:
        problems.append(f"district_name '{name}' isn't a TWDB district name")
    slug = entry.get("slug") or ""
    if slug and not list(Path(pdf_dir).glob(f"{slug}*.pdf")):
        problems.append(f"no PDF at {pdf_dir}/{slug}.pdf")
    for field, items in (entry.get("fields") or {}).items():
        if field not in FIELDS:
            problems.append(f"unknown field '{field}'")
            continue
        for i, item in enumerate(items if isinstance(items, list)
                                 else [items]):
            for key in ("value", "quote", "section"):
                if not item.get(key):
                    problems.append(f"{field}[{i}]: missing {key}")
    feas = entry.get("feasibility")
    if feas:
        unknown = set(feas) - set(PARAMS) - {"sources", "notes"}
        problems += [f"unknown feasibility key '{k}'" for k in sorted(unknown)]
        for label, ref in (feas.get("sources") or {}).items():
            field = str(ref).split(" / ")[0].strip()
            if field not in (entry.get("fields") or {}):
                problems.append(f"feasibility source '{label}' cites field "
                                f"'{field}', which the entry doesn't quote")
        if not feas.get("sources"):
            problems.append("feasibility has no sources")
    return problems


def raw_record(entry):
    return {
        "district_name": entry["district_name"], "slug": entry["slug"],
        "rules_document_title": entry["rules_document_title"],
        "rules_url": entry["rules_url"],
        "rules_page_url": entry.get("rules_page_url"),
        "rules_adopted_or_amended": entry.get("rules_adopted_or_amended"),
        "retrieved_at_utc": entry.get("retrieved_at_utc") or datetime.now(
            timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "extraction_notes": entry.get("extraction_notes"),
        "fields": entry["fields"],
    }


def params_record(entry, verified_fields):
    """Curated parameters, or (None, problems) if a cited field failed."""
    feas = entry.get("feasibility")
    if not feas:
        return None, []
    problems = []
    for label, ref in feas["sources"].items():
        field = str(ref).split(" / ")[0].strip()
        if field not in verified_fields:
            problems.append(f"'{label}' cites '{field}', whose quote wasn't "
                            "found in the PDF")
    if problems:
        return None, problems
    record = {key: feas.get(key) for key in PARAMS}
    record["sources"] = feas["sources"]
    record["notes"] = feas.get("notes", "")
    return record, []


def main(argv=None):
    import csv

    import build_gcd_coverage
    import build_gcd_rules

    parser = argparse.ArgumentParser()
    parser.add_argument("entry")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    entry = yaml.safe_load(Path(args.entry).read_text())
    names = {r["DistrictName"] for r in csv.DictReader(DIRECTORY.open())}
    problems = validate(entry, names)
    if problems:
        sys.exit("Entry has problems:\n  - " + "\n  - ".join(problems))
    if args.dry_run:
        print("Entry is valid (dry run: nothing written).")
        return
    raw_path = RAW / f"{entry['slug']}.json"
    raw_path.write_text(json.dumps(raw_record(entry), indent=2,
                                   ensure_ascii=False) + "\n")
    print(f"Wrote {raw_path.relative_to(ROOT)}; verifying quotes…")
    build_gcd_rules.main()
    verified = json.loads((build_gcd_rules.OUT / "gcd_rules.json")
                          .read_text())["districts"]
    fields = (verified.get(entry["district_name"]) or {}).get("fields", {})
    record, problems = params_record(entry, set(fields))
    if problems:
        sys.exit("Rules saved, but lot-yield parameters refused:\n  - "
                 + "\n  - ".join(problems))
    if record:
        curated = json.loads(CURATED.read_text())
        curated["districts"][entry["district_name"]] = record
        CURATED.write_text(json.dumps(curated, indent=1,
                                      ensure_ascii=False) + "\n")
        print(f"Added lot-yield parameters for {entry['district_name']}.")
    build_gcd_rules.check_curated_params()
    build_gcd_coverage.main()


if __name__ == "__main__":
    main()
