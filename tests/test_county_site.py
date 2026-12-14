"""County-page generator: indexing rules and citation integrity."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FACTS = ROOT / "data/processed/site/county_facts"

pytestmark = pytest.mark.skipif(not FACTS.exists(), reason="county facts not built")


def facts():
    idx = json.loads((FACTS / "index.json").read_text())["counties"]
    return {c["slug"]: json.loads((FACTS / f"{c['slug']}.json").read_text()) for c in idx}


def test_all_254_counties():
    assert len(facts()) == 254


def test_indexable_requires_verified_rules_and_wells():
    for f in facts().values():
        if f["indexable"]:
            assert f["has_verified_rules"]
            assert f["wells"]["median_depth_ft"]


def test_every_quoted_rule_has_quote_and_section():
    for f in facts().values():
        for d in f["districts"]:
            for items in (d["rules"] or {}).get("fields", {}).values():
                for it in items:
                    assert it["quote"] and it["section"]
        for it in (f.get("septic") or {}).get("fields", {}).values():
            assert it["quote"] and it["section"]


def test_render_noindex_and_sitemap(tmp_path):
    subprocess.run([sys.executable, str(ROOT / "src/site/build_site.py"), "--out", str(tmp_path),
                    "--base-url", "https://example.org"], check=True)
    fs = facts()
    sm = (tmp_path / "sitemap.xml").read_text()
    for slug, f in fs.items():
        html = (tmp_path / "texas" / slug / "index.html").read_text()
        assert ("noindex" in html) == (not f["indexable"])
        assert (f"/texas/{slug}/" in sm) == f["indexable"]


def test_outbound_links_are_absolute(tmp_path):
    """A district website saved without https:// must not become a
    relative (broken) link on the county pages."""
    import re
    subprocess.run([sys.executable, str(ROOT / "src/site/build_site.py"), "--out", str(tmp_path)], check=True)
    bad = []
    for page in (tmp_path / "texas").glob("*/index.html"):
        for href in re.findall(r'href="([^"]*)" rel="nofollow"', page.read_text()):
            if not href.startswith(("http://", "https://")):
                bad.append((page.parent.name, href))
    assert not bad, bad[:5]


def test_county_page_has_who_to_call_and_an_early_cta(tmp_path):
    subprocess.run([sys.executable, str(ROOT / "src/site/build_site.py"), "--out", str(tmp_path), "--only", "burnet-county"], check=True)
    html = (tmp_path / "texas" / "burnet-county" / "index.html").read_text()
    assert 'id="who"' in html and "Who to call in Burnet County" in html
    assert 'href="tel:+15127568291"' in html
    assert html.index("Buying a specific tract?") < html.index('id="wells"')
