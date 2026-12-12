"""Stage 2: turn a reviewed candidates sheet into a district rules record.

  python src/profiling/gcd_apply_review.py north-plains-gcd [--dry-run]

Reads data/raw/external/gcd_rules/review/<slug>.candidates.csv. Only rows
whose `decision` is `accept` are used. Each accepted quote is re-checked
against the PDF text (pypdf) and the record is written with the verbatim
quote, the section label and page from the sheet, and no summary text. Then
the standard verifier and coverage builders run.

Nothing here writes or rewrites passage text: a person chooses rows (and may
correct the `section` label); the code only copies and verifies.
"""
import argparse
import csv
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gcd_candidates import FIELDS  # noqa: E402
from gcd_text import full_text, normalize, pdf_pages, sha256  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/external/gcd_rules"
ACCEPT = {"accept", "accepted", "yes", "y", "x"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("slug")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    meta = json.loads((RAW / "review" / f"{a.slug}.meta.json").read_text())
    pdf = RAW / "pdf" / f"{a.slug}.pdf"
    if sha256(pdf) != meta["pdf_sha256"]:
        sys.exit("the PDF no longer matches the sheet's checksum")
    pages = pdf_pages(pdf)
    whole = normalize("\n".join(pages))
    problems, fields, notes = [], {}, []
    with open(RAW / "review" / f"{a.slug}.candidates.csv",
              encoding="utf-8") as fh:
        for n, row in enumerate(csv.DictReader(fh), 2):
            if (row["decision"] or "").strip().lower() not in ACCEPT:
                continue
            where = f"row {n} ({row['field']}, p.{row['page']})"
            if row["field"] not in FIELDS and row["field"] != "other_notable":
                problems.append(f"{where}: unknown field")
                continue
            page = int(row["page"])
            if normalize(row["quote"]) not in normalize(pages[page - 1]):
                problems.append(f"{where}: quote isn't on that page of the PDF")
                continue
            if not (row["section"] or "").strip():
                problems.append(f"{where}: add a section label")
                continue
            fields.setdefault(row["field"], []).append(
                {"quote": row["quote"].strip(), "section": row["section"].strip(),
                 "page": page})
            if (row.get("notes") or "").strip():
                notes.append(f"{row['field']} p.{page}: {row['notes'].strip()}")
    if problems:
        sys.exit("fix these in the sheet first:\n  " + "\n  ".join(problems))
    if not fields:
        sys.exit("no rows are marked accept")
    record = {k: meta[k] for k in (
        "district_name", "slug", "rules_document_title", "rules_url",
        "rules_page_url", "rules_adopted_or_amended", "retrieved_at_utc")}
    record.update(
        extractor="pypdf", pdf_sha256=meta["pdf_sha256"], fields=fields,
        extraction_notes=(
            "Passages were located with keyword rules over pypdf text and "
            "selected by a person; quotes are verbatim and there is no "
            "paraphrase. Page numbers are PDF page indices (printed page "
            "numbers differ)." + ("  Reviewer notes: " + " | ".join(notes)
                                  if notes else "")))
    count = sum(len(v) for v in fields.values())
    print(f"{a.slug}: {count} accepted passages in {len(fields)} fields")
    if a.dry_run:
        return
    (RAW / f"{a.slug}.json").write_text(json.dumps(record, indent=2))
    for script in ("build_gcd_rules.py", "build_gcd_coverage.py"):
        subprocess.run([sys.executable, str(ROOT / "src/profiling" / script)],
                       check=True, cwd=ROOT)


if __name__ == "__main__":
    main()
