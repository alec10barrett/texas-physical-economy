"""Check every quote in data/curated/edwards_rules.json word for word
against the current rule text (Cornell LII copy of the Texas Administrative
Code). Exits non-zero if any quote is missing.

Run:
  python src/profiling/check_edwards_rules.py
"""

import html
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "data/curated/edwards_rules.json"


def _text(url):
    page = requests.get(url, timeout=60,
                        headers={"User-Agent": "Mozilla/5.0"}).text
    page = re.sub(r"<script.*?</script>|<style.*?</style>", "", page,
                  flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


def _norm(text):
    return re.sub(r"\s+", " ", text).strip()


def main():
    data = json.loads(PATH.read_text())
    pages, failed = {}, []
    for key, rule in data["rules"].items():
        url = rule["url"]
        if url not in pages:
            pages[url] = _norm(_text(url))
        ok = _norm(rule["quote"]) in pages[url]
        rule["verified"] = ok
        print(("OK   " if ok else "FAIL ") + key, rule["cite"])
        if not ok:
            failed.append(key)
    data["checked_at_utc"] = datetime.now(timezone.utc).isoformat()
    PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    if failed:
        sys.exit(f"{len(failed)} quote(s) not found: {failed}")


if __name__ == "__main__":
    main()
