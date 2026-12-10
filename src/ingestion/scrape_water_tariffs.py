"""Collect source-linked candidate water-connection fees for human review.

Only explicitly curated HTTPS sources are fetched. Extracted amounts are
evidence candidates, not verified prices, and never update the live model.

Run:
  python -m src.ingestion.scrape_water_tariffs

Add utility tariff URLs to config/water_tariff_sources.json before expanding
the collection. Sources can be official tariff documents or regulator filings.
"""

import argparse
import csv
import hashlib
import io
import json
import re
import sys
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

import requests
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "config/water_tariff_sources.json"
RAW = ROOT / "data/raw/external/water_tariffs"
OUT = ROOT / "data/processed/water_tariffs"
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
REQUEST_TIMEOUT = 60
USER_AGENT = "TexasLandCheck-water-tariff-research/1.0"

MONEY = re.compile(
    r"\$\s*((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?)"
)
FEE_TYPES = (
    ("tap_fee", re.compile(r"\btap(?:ping)?\s+fee\b|\btap\b", re.I)),
    ("meter_fee", re.compile(r"\bmeter(?: installation)?\b", re.I)),
    ("membership_fee", re.compile(r"\bmembership\b", re.I)),
    ("system_impact_fee", re.compile(r"\b(?:system\s+)?impact\s+fee\b", re.I)),
    ("line_extension_fee", re.compile(r"\bline\s+extension\b", re.I)),
    ("service_connection_fee", re.compile(
        r"\b(?:service|connection)\s+(?:connection\s+)?fee\b|\bconnect(?:ion)?\s+charge\b",
        re.I)),
    ("other_connection_fee", re.compile(
        r"\b(?:capital recovery|capital improvement|installation)\s+fee\b",
        re.I)),
)
RECURRING = re.compile(
    r"\b(?:monthly|annually|annual|per\s+(?:month|year|1,000\s+gallons?)|"
    r"gallon(?:s)?|commodity\s+charge|volume\s+charge)\b",
    re.I,
)
SIZE = re.compile(r"\b\d+(?:/\d+)?[- ]inch(?:\s+meter)?\b", re.I)
FIELDS = [
    "source_id", "utility_name", "source_type", "fee_type", "amount_usd",
    "amount_role", "meter_size", "evidence_status", "source_url",
    "source_note", "source_document", "source_sha256",
    "source_last_modified", "page", "snippet", "retrieved_at_utc",
]


class _TextExtractor(HTMLParser):
    """Keep useful document boundaries while ignoring markup."""

    BLOCKS = {"br", "p", "div", "li", "tr", "td", "th", "h1", "h2", "h3"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def _validate_source(source):
    required = ("source_id", "source_type", "source_url", "source_note")
    missing = [key for key in required if not source.get(key)]
    if missing:
        raise ValueError(f"source is missing required fields: {', '.join(missing)}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,79}", source["source_id"]):
        raise ValueError(f"invalid source_id: {source['source_id']!r}")
    parsed = urlparse(source["source_url"])
    if parsed.scheme != "https" or not parsed.hostname or parsed.username:
        raise ValueError(f"source URL must be an HTTPS URL: {source['source_url']}")
    return source


def load_sources(path=SOURCES):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or not isinstance(data.get("sources"), list):
        raise ValueError("source registry must have schema_version 1 and a sources list")
    sources = [_validate_source(source) for source in data["sources"]]
    ids = [source["source_id"] for source in sources]
    if len(ids) != len(set(ids)):
        raise ValueError("source_id values must be unique")
    return sources


def _download(url, session):
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise ValueError(f"refusing non-HTTPS source: {url}")
    with session.get(url, timeout=REQUEST_TIMEOUT, stream=True,
                     allow_redirects=True) as response:
        response.raise_for_status()
        if urlparse(response.url).scheme != "https":
            raise ValueError(f"refusing non-HTTPS redirect from {url}")
        content_type = response.headers.get("Content-Type", "").split(";")[0]
        chunks, size = [], 0
        for chunk in response.iter_content(64 * 1024):
            if not chunk:
                continue
            size += len(chunk)
            if size > MAX_DOCUMENT_BYTES:
                raise ValueError(f"source exceeds {MAX_DOCUMENT_BYTES} bytes: {url}")
            chunks.append(chunk)
        return b"".join(chunks), content_type, response.url, \
            response.headers.get("Last-Modified")


def _document_pages(payload, content_type, url):
    is_pdf = (content_type == "application/pdf"
              or payload.startswith(b"%PDF-")
              or urlparse(url).path.lower().endswith(".pdf"))
    if is_pdf:
        reader = PdfReader(io.BytesIO(payload))
        return [(index, page.extract_text() or "")
                for index, page in enumerate(reader.pages, start=1)], "pdf"
    if content_type in ("text/html", "application/xhtml+xml") or \
            urlparse(url).path.lower().endswith((".html", ".htm", "/")):
        parser = _TextExtractor()
        parser.feed(payload.decode("utf-8", errors="replace"))
        parser.close()
        return [(1, "".join(parser.parts))], "html"
    raise ValueError(f"unsupported document type {content_type or '(missing)'}: {url}")


def _fee_type(snippet):
    for fee_type, pattern in FEE_TYPES:
        if pattern.search(snippet):
            return fee_type
    return None


def extract_candidates(source, pages, document_hash, document_path, retrieved_at,
                       source_last_modified=None):
    candidates = []
    for page_number, text in pages:
        lines = [re.sub(r"\s+", " ", line).strip()
                 for line in text.splitlines()]
        for index, line in enumerate(lines):
            if not line:
                continue
            context = " ".join(lines[max(0, index - 1):index + 2])
            if RECURRING.search(line):
                continue
            fee_type = _fee_type(line) or _fee_type(context)
            if not fee_type:
                continue
            matches = list(MONEY.finditer(line))
            for match_index, match in enumerate(matches):
                amount = float(match.group(1).replace(",", ""))
                if amount <= 0:
                    continue
                amount_role = "quoted_amount"
                if len(matches) == 2:
                    connector = line[matches[0].end():matches[1].start()]
                    if re.fullmatch(r"\s*(?:to|through|[-\u2013\u2014])\s*",
                                    connector, re.I):
                        amount_role = ("range_low" if match_index == 0
                                       else "range_high")
                snippet = context[:500]
                candidates.append({
                    "source_id": source["source_id"],
                    "utility_name": source.get("utility_name", ""),
                    "source_type": source["source_type"],
                    "fee_type": fee_type,
                    "amount_usd": f"{amount:.2f}",
                    "amount_role": amount_role,
                    "meter_size": (SIZE.search(context).group(0)
                                   if SIZE.search(context) else ""),
                    "evidence_status": "needs_manual_review",
                    "source_url": source["source_url"],
                    "source_note": source["source_note"],
                    "source_document": document_path,
                    "source_sha256": document_hash,
                    "source_last_modified": source_last_modified or "",
                    "page": page_number,
                    "snippet": snippet,
                    "retrieved_at_utc": retrieved_at,
                })
    unique = {}
    for candidate in candidates:
        key = (candidate["page"], candidate["fee_type"],
               candidate["amount_usd"], candidate["snippet"])
        unique[key] = candidate
    return list(unique.values())


def _write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def collect(sources, output_dir=OUT, raw_dir=RAW, session=None):
    session = session or requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    raw_dir, output_dir = Path(raw_dir), Path(output_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)
    retrieved_at = datetime.now(timezone.utc).isoformat()
    candidates, manifests = [], []

    for index, source in enumerate(sources):
        _validate_source(source)
        payload, content_type, final_url, last_modified = _download(
            source["source_url"], session)
        digest = hashlib.sha256(payload).hexdigest()
        pages, extension = _document_pages(payload, content_type, final_url)
        filename = f"{source['source_id']}-{digest[:12]}.{extension}"
        raw_path = raw_dir / filename
        raw_path.write_bytes(payload)
        relative_path = raw_path.relative_to(ROOT).as_posix() \
            if raw_path.is_relative_to(ROOT) else str(raw_path)
        rows = extract_candidates(source, pages, digest, relative_path,
                                  retrieved_at, last_modified)
        candidates.extend(rows)
        manifests.append({
            "source_id": source["source_id"],
            "source_url": source["source_url"],
            "final_url": final_url,
            "source_type": source["source_type"],
            "content_type": content_type,
            "last_modified": last_modified,
            "retrieved_at_utc": retrieved_at,
            "sha256": digest,
            "document": relative_path,
            "pages": len(pages),
            "candidate_count": len(rows),
        })
        if index + 1 < len(sources):
            time.sleep(1)

    _write_csv(output_dir / "candidates.csv", candidates)
    (output_dir / "manifest.json").write_text(json.dumps({
        "purpose": "Unverified tariff fee candidates; not used by app estimates.",
        "retrieved_at_utc": retrieved_at,
        "sources": manifests,
        "candidate_count": len(candidates),
        "manual_review_required": True,
    }, indent=2), encoding="utf-8")
    return candidates


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, default=SOURCES,
                        help="Curated JSON source registry")
    parser.add_argument("--output-dir", type=Path, default=OUT)
    parser.add_argument("--raw-dir", type=Path, default=RAW)
    args = parser.parse_args(argv)
    candidates = collect(load_sources(args.sources), args.output_dir,
                         args.raw_dir)
    print(f"Collected {len(candidates)} fee candidates. "
          f"Review {args.output_dir / 'candidates.csv'}; "
          "the live cost model was not changed.")


if __name__ == "__main__":
    try:
        main()
    except (OSError, requests.RequestException, ValueError) as exc:
        sys.exit(f"Water tariff collection failed: {exc}")
