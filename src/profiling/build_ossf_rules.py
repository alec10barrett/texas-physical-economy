"""Verify and normalize septic (on-site sewage facility, OSSF) rules.

State:  data/raw/external/ossf_rules/texas_ossf_rules.json  (30 TAC Ch. 285,
        Cornell LII copies + TCEQ's 2023 adoption PDF for Table X)
Local:  data/raw/external/ossf_local/<county>.json  (authorized agents'
        orders and subdivision rules), if present
Output: data/processed/ossf_rules/ossf_state_normalized.json
        data/processed/ossf_rules/ossf_local_normalized.json
        data/processed/ossf_rules/ossf_audit.csv

Prose quotes must appear verbatim in the saved source text. Table rows
(quoted as "label | value | value ...") are checked as an ordered token
sequence in the source PDF text, since the cell separators aren't in the
PDF; the audit marks which method verified each item. The build stops if a
quote behind a normalized number fails.

Run:
  python src/profiling/build_ossf_rules.py
"""

import html as html_lib
import json
import re
from pathlib import Path

import pandas as pd
import pdfplumber

ROOT = Path(__file__).resolve().parents[2]
STATE_RAW = ROOT / "data/raw/external/ossf_rules"
LOCAL_RAW = ROOT / "data/raw/external/ossf_local"
OUT = ROOT / "data/processed/ossf_rules"


def normalize(text):
    text = html_lib.unescape(text or "")
    for a, b in [("’", "'"), ("‘", "'"), ("“", '"'),
                 ("”", '"'), ("–", "-"), ("—", "-"),
                 ("\xa0", " "), ("½", "1/2")]:
        text = text.replace(a, b)
    text = re.sub(r"-\s*\n\s*", "", text)
    text = re.sub(r"\s+\(", "(", text)  # "§ 285.91 (5)" == "§ 285.91(5)"
    # "set- back", "set-back" and "setback" (line-break hyphens) compare
    # equal; applied to quotes and sources alike.
    text = re.sub(r"(\w)-\s*(\w)", r"\1\2", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def source_text(path):
    if path.suffix.lower() == ".pdf":
        with pdfplumber.open(path) as pdf:
            raw = "\n".join(page.extract_text() or "" for page in pdf.pages)
    else:
        raw = path.read_text(errors="ignore")
        raw = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", raw)
        raw = re.sub(r"<[^>]+>", " ", raw)
    return normalize(raw)


def table_rows(path):
    """Every table row in a PDF, re-extracted here with pdfplumber's table
    reader and joined as 'cell | cell | ...' (normalized)."""
    rows = set()
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            for table in page.extract_tables():
                for row in table:
                    cells = [normalize(c or "") for c in row]
                    rows.add(" | ".join(cells).strip(" |"))
    return rows


def tokens(text):
    return re.findall(r"[a-z0-9/.]+", normalize(text))


def contains_sequence(haystack_tokens, needle_tokens, max_gap=6):
    """Needle tokens appear in order, each within max_gap tokens of the
    previous one (table cells may carry footnote markers between them)."""
    if not needle_tokens:
        return False
    first = needle_tokens[0]
    for start, token in enumerate(haystack_tokens):
        if token != first and not token.startswith(first):
            continue
        pos, ok = start, True
        for needle in needle_tokens[1:]:
            window = haystack_tokens[pos + 1:pos + 1 + max_gap]
            hit = next((i for i, t in enumerate(window)
                        if t == needle or t.startswith(needle)), None)
            if hit is None:
                ok = False
                break
            pos += hit + 1
        if ok:
            return True
    return False


class Verifier:
    def __init__(self):
        self.rows = []

    def check(self, label, quote, text, text_tokens, rows=None):
        if not quote:
            self.rows.append({"item": label, "verified": False,
                              "method": "missing", "quote": quote})
            return False
        if "|" in quote:
            wanted = " | ".join(normalize(c) for c in quote.split("|")
                                ).strip(" |")
            ok = bool(rows) and any(wanted in row for row in rows)
            if not ok:
                ok = contains_sequence(text_tokens,
                                       tokens(quote.replace("|", " ")))
                method = "table-row token sequence"
            else:
                method = "table row re-extracted from PDF"
        else:
            ok = normalize(quote) in text
            method = "verbatim"
        self.rows.append({"item": label, "verified": ok, "method": method,
                          "quote": quote})
        return ok


def build_state(verifier):
    data = json.loads((STATE_RAW / "texas_ossf_rules.json").read_text())
    texts, toks, tables = {}, {}, {}
    for source in data["sources"]:
        path = STATE_RAW / source["local_file"]
        texts[source["id"]] = source_text(path)
        toks[source["id"]] = tokens(texts[source["id"]])
        if path.suffix.lower() == ".pdf":
            tables[source["id"]] = table_rows(path)

    fields = data["fields"]
    ok_by_field = {}
    for name, field in fields.items():
        sid = field["source_id"]
        ok = verifier.check(f"state {name}", field["quote"], texts[sid],
                            toks[sid], tables.get(sid))
        for extra in field.get("additional_quotes") or []:
            esid = extra.get("source_id", sid)
            ok &= verifier.check(f"state {name} (additional)",
                                 extra.get("quote"), texts[esid],
                                 toks[esid], tables.get(esid))
        ok_by_field[name] = ok

    # The normalized numbers rest on these specific quotes; they must pass.
    critical = {
        "lot_size_minimums": "public water supply and using individual ossfs",
        "private well row": "wells and undergroun d cisterns | 50 | 100",
        "public well row": "public water wells2 | 50 | 150",
    }
    passed = " || ".join(normalize(r["quote"]) for r in verifier.rows
                         if r["verified"])
    for label, needle in critical.items():
        if needle not in passed:
            raise SystemExit(f"Critical septic quote '{label}' failed "
                             "verification; fix the source data first.")

    lots = fields["lot_size_minimums"]["numbers"]
    separation = fields["separation_distances"]["numbers"]
    absorption = separation.get("soil_absorption_and_unlined_ET", {})
    private_well_key = next((k for k in absorption
                             if k.startswith("wells_and_underground")), None)
    family = lots.get("family_partition_exemption") or {}
    return {
        "min_lot_public_water": lots["public_water_supply_min_lot_acres"],
        "min_lot_private_well": lots["no_public_water_supply_min_lot_acres"],
        "min_lot_cite": "30 TAC §285.4(a)(1)",
        "grandfathered_before": lots.get("grandfather_subdivided_before"),
        "family_partition": family,
        "drainfield_to_private_well_ft": (absorption.get(private_well_key)
                                          if private_well_key else None),
        "drainfield_to_public_well_ft": absorption.get("public_water_wells"),
        "separation_cite": "30 TAC §285.91(10), Table X",
        "planning_text": (
            "Subdivisions using septic systems need planning materials "
            "approved before any septic permit: prepared by a professional "
            "engineer or sanitarian, with a site plan, topography, 100-year "
            "floodplain, soil survey, well locations, drainage plan and the "
            "proposed system types. The permitting authority decides within "
            "45 days."),
        "planning_cite": fields["subdivision_planning_materials"]["citation"],
        "site_eval_text": (
            "Every lot needs a site evaluation (2 soil borings or pits) by a "
            "site evaluator or engineer. A standard drain field needs 2 ft "
            "of suitable soil above rock, clay subsoil or groundwater; "
            "otherwise a proprietary or non-standard system (for example "
            "low-pressure dosing, drip, or aerobic treatment with spray) is "
            "required."),
        "site_eval_cite": fields["site_evaluation"]["citation"],
        "local_stricter_text": (
            "A county or city that permits septic systems (an authorized "
            "agent) may adopt stricter standards, justified for public "
            "health and reviewed by TCEQ."),
        "local_stricter_cite": fields["authorized_agents"]["citation"],
        "sources": [{"title": s.get("title"), "url": s.get("url"),
                     "as_of": s.get("as_of")} for s in data["sources"]],
        "retrieved_at_utc": data.get("retrieved_at_utc"),
        "source_note": (
            "Chapter 285 text from Cornell LII (secondary copy); Table X "
            "separation distances from TCEQ's 2023 rule adoption document."),
    }


def build_local(verifier):
    out = {}
    if not LOCAL_RAW.exists():
        return out
    for path in sorted(LOCAL_RAW.glob("*.json")):
        record = json.loads(path.read_text())
        docs = {d.get("local_file"): d for d in record.get("documents", [])}
        texts = {}
        for local_file in docs:
            if local_file and (LOCAL_RAW / local_file).exists():
                texts[local_file] = source_text(LOCAL_RAW / local_file)
            # Scanned orders have no text layer; use the saved OCR text.
            if local_file:
                ocr = LOCAL_RAW / "text" / (Path(local_file).stem + ".ocr.txt")
                if ocr.exists():
                    texts[str(ocr)] = normalize(ocr.read_text(errors="ignore"))
        combined = " ".join(texts.values())
        combined_tokens = tokens(combined)
        fields = {}
        for name, field in (record.get("fields") or {}).items():
            if not field:
                continue
            ok = verifier.check(f"{record['county']} {name}",
                                field.get("quote"), combined,
                                combined_tokens)
            if ok:
                fields[name] = field
        entry = {
            "county": record["county"],
            "authorized_agent": (record.get("authorized_agent") or {}).get(
                "name"),
            "documents": [{"title": d.get("title"), "url": d.get("url"),
                           "adopted_or_amended": d.get("adopted_or_amended")}
                          for d in record.get("documents", [])],
            "fields": fields,
            "notes": record.get("notes"),
            "retrieved_at_utc": record.get("retrieved_at_utc"),
        }
        out[record["county"].strip().title()] = entry
    return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    verifier = Verifier()
    state = build_state(verifier)
    (OUT / "ossf_state_normalized.json").write_text(json.dumps(state,
                                                               indent=2))
    local = build_local(verifier)
    (OUT / "ossf_local_normalized.json").write_text(json.dumps(local,
                                                               indent=2))
    audit = pd.DataFrame(verifier.rows)
    audit.to_csv(OUT / "ossf_audit.csv", index=False)
    print(f"Quotes verified: {int(audit['verified'].sum())} of {len(audit)} "
          f"({(audit['method'] == 'table row re-extracted from PDF').sum()} "
          "table rows matched against a fresh table extraction)")
    failed = audit[~audit["verified"]]
    if not failed.empty:
        print("Dropped / failed:")
        print(failed[["item", "method"]].to_string(index=False))
    print("State:", {k: state[k] for k in ("min_lot_public_water",
                                           "min_lot_private_well",
                                           "drainfield_to_private_well_ft")})
    for county, entry in local.items():
        print(f"  {county}: {len(entry['fields'])} verified fields")
    check_curated_local(local)


def check_curated_local(local):
    """Curated county lot parameters must cite fields that verified."""
    path = ROOT / "data/curated/ossf_local_params.json"
    if not path.exists():
        return
    curated = json.loads(path.read_text())["counties"]
    problems = []
    for county, params in curated.items():
        fields = (local.get(county) or {}).get("fields", {})
        for field in params.get("source_fields", []):
            if field not in fields:
                problems.append(f"{county}: cites unverified field '{field}'")
    if problems:
        print("Curated county septic parameters need review:")
        for problem in problems:
            print("  -", problem)
    else:
        print(f"Curated county septic parameters: all {len(curated)} counties "
              "cite verified fields.")


if __name__ == "__main__":
    main()
