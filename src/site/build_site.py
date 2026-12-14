"""Render the static county pages from data/processed/site/county_facts.

python src/site/build_site.py [--only hays-county burnet-county]
                              [--base-url https://example.org] [--tool-url URL]
                              [--out site_out]

Pages for counties without verified rules and enough well data are written
with noindex and left out of the sitemap, so thin pages never get indexed.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from jinja2 import Environment, FileSystemLoader, select_autoescape

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assets_css import CSS  # noqa: E402
import county_contacts  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
FACTS = ROOT / "data" / "processed" / "site" / "county_facts"
SEP_LABELS = {
    "min_lot_size_septic_public_water": "Minimum lot size, septic on public water",
    "min_lot_size_septic_private_well": "Minimum lot size, septic with a private well",
    "stricter_than_state": "Stricter than the state minimum?",
    "subdivision_review": "Subdivision review",
    "system_restrictions": "System restrictions",
    "fees": "Fees"}


def ordinal(n):
    s = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{s}"


def rank(r, of):
    return f"{ordinal(r)} of {of}" if r else "–"


def pct(x):
    return f"{round(x * 100):d}%"


def aquifer_phrase(f):
    names = [a["name"].split(";")[0].split("(")[0].strip() for a in f.get("aquifers", [])]
    names = list(dict.fromkeys(names))
    if not names:
        return None
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def paragraphs(f):
    c, w = f["county"], f.get("wells")
    glance, well_p, ctx = [], [], []
    aq = aquifer_phrase(f)
    if w and w["median_depth_ft"]:
        glance.append(f"Typical new domestic well: <strong>{w['median_depth_ft']:,} ft</strong> deep "
                      f"({rank(w['depth_rank'], w['depth_rank_of'])} deepest in Texas).")
        extra = f" Reports with a measured yield show a median of {w['median_yield_gpm']} gallons per minute." if w["median_yield_gpm"] else ""
        sl = f" The water level when drilled is typically {w['median_static_level_ft']:,} ft below ground." if w["median_static_level_ft"] else ""
        well_p.append(f"Driller reports filed with the state show {w['domestic_wells_recent']:,} domestic water wells "
                      f"drilled in {c} County since {w['recent_from']}. A typical one is about "
                      f"{w['median_depth_ft']:,} feet deep.{sl}{extra}"
                      + (f" Most of these wells draw on the {aq} aquifer{'s' if ' and ' in aq or ',' in aq else ''}." if aq else ""))
        well_p.append("Depth and yield vary a lot inside a county. Use these as a starting point and ask a licensed "
                      "driller for the numbers near your lot.")
    if f["districts"]:
        names = [d["name"] for d in f["districts"]]
        glance.append("Groundwater district: " + ", ".join(names) + ".")
    if f.get("septic"):
        glance.append("County septic order on file with verified, quoted rules (see below).")
    else:
        glance.append("County septic rules: <em>not yet verified</em>; state minimums apply at least.")
    dr = f["drought"]
    glance.append(f"Severe drought or worse (D2+) in about <strong>{pct(dr['pct_weeks_d2_plus_recent'])}</strong> of weeks, {dr['years']}.")
    lede = (f"{c} County{' sits over the ' + aq + ' aquifer' + ('s' if ' and ' in aq or ',' in aq else '') if aq else ''}. "
            "This page pulls together what Texas public records say about drilling a water well, "
            "groundwater district rules and septic requirements here, with each rule quoted and cited to its source document.")
    level = ""
    t = f.get("water_level_trend")
    if t:
        d = t["median_change_ft"]
        way = "deeper" if d > 0 else "shallower"
        level = (f"Across {t['wells']} state-monitored wells in {c} County with readings in both {t['periods'].replace(' vs ', ' and ')}, "
                 f"the median water level is {abs(d):g} ft {way} in the later period, and {pct(t['share_deeper'])} of those wells show a deeper level. "
                 "Monitored wells are not a random sample of the county, so treat this as a signal, not a forecast for your lot.")
        glance.append(f"Monitored water levels are a median {abs(d):g} ft {way} than in 2001–2010.")
    p = f.get("permits")
    if p and p["earlier_units"] > 0:
        ratio = p["recent_units"] / p["earlier_units"]
        ctx.append(f"Census permit data shows {p['recent_units']:,} housing units permitted in {c} County in {p['recent_years']}, "
                   f"versus {p['earlier_units']:,} in {p['earlier_years']} ({ratio:.1f}×). More homes mean more demand on shared groundwater and utilities.")
    ctx.append(f"The U.S. Drought Monitor placed {c} County in severe drought or worse (D2+) about {pct(dr['pct_weeks_d2_plus_recent'])} "
               f"of weeks in {dr['years']}. Its drought severity index averaged {dr['recent_avg_dsci']:g} over that period against {dr['long_avg_dsci']:g} since 2000.")
    fw = f.get("frac_water")
    if fw:
        ctx.append(f"Oil and gas completions reported to FracFocus used about {fw['water_acre_ft']:,} acre-feet of water across "
                   f"{fw['jobs']:,} jobs in {c} County in {fw['years']}, another source of local water demand.")
    return glance, well_p, level, ctx, lede


def description(f):
    w = f.get("wells") or {}
    bits = [f"{f['county']} County, Texas:"]
    if w.get("median_depth_ft"):
        bits.append(f"typical domestic well {w['median_depth_ft']:,} ft deep,")
    bits.append("groundwater district rules, septic requirements and water quality, with cited sources.")
    return " ".join(bits)[:158]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--base-url", help="public site URL (default: SITE_BASE_URL)")
    ap.add_argument("--tool-url", help="Land check URL (default: SITE_TOOL_URL)")
    ap.add_argument("--out", default=str(ROOT / "data/processed/site/public"))
    load_dotenv(ROOT / ".env")
    a = ap.parse_args()
    a.base_url = a.base_url or os.environ.get("SITE_BASE_URL") or None
    a.tool_url = a.tool_url or os.environ.get("SITE_TOOL_URL") or "#"
    if not a.base_url:
        print("note: no SITE_BASE_URL, so no canonical tags, sitemap or robots.txt")
    out = Path(a.out)
    env = Environment(loader=FileSystemLoader(Path(__file__).parent / "templates"),
                      autoescape=select_autoescape(["html", "j2"]))
    env.filters["urlencode"] = lambda s: __import__("urllib.parse", fromlist=["x"]).quote(str(s))
    tpl = env.get_template("county.html.j2")
    index = json.loads((FACTS / "index.json").read_text())["counties"]
    contacts = pd.read_csv(ROOT / "data/processed/water_context/gcd_directory.csv").fillna("")
    contacts = {r.DistrictName: r._asdict() for r in contacts.itertuples(index=False)}
    all_facts = {c["slug"]: json.loads((FACTS / f"{c['slug']}.json").read_text()) for c in index}
    by_district = {}
    for s, f in all_facts.items():
        for d in f["districts"]:
            by_district.setdefault(d["name"], []).append(s)

    (out / "assets").mkdir(parents=True, exist_ok=True)
    (out / "assets" / "site.css").write_text(CSS)
    built = []
    for c in index:
        if a.only and c["slug"] not in a.only:
            continue
        f = all_facts[c["slug"]]
        glance, well_p, level, ctx, lede = paragraphs(f)
        rel = []
        for d in f["districts"]:
            rel += [s for s in by_district[d["name"]] if s != c["slug"]]
        rel = [all_facts[s] for s in list(dict.fromkeys(rel))
               if all_facts[s]["indexable"]][:8]
        nd = len(f["districts"])
        d_intro = (f"{c['county']} County wells fall mainly in {'these groundwater conservation districts' if nd > 1 else 'this groundwater conservation district'}. "
                   "A district can require you to register or get approval before drilling, even for a domestic well, so check before you drill. "
                   "Where we have verified a district’s rules against its official document, each item below is quoted with its section and page.")
        s_intro = (f"{f['county']} County’s OSSF order applies to: {f['septic']['authorized_agent']}. "
                   "Each item is quoted from the county’s own documents." if f.get("septic") else "")
        who = county_contacts.directory(f["county"])
        for d in f["districts"]:
            ct = contacts.get(d["name"])
            if ct and (ct.get("Phone") or ct.get("Website")):
                site = (ct.get("Website") or "").strip()
                who.append({
                    "office": d["name"],
                    "why": "Well registration, permits and spacing rules",
                    "phone": ct.get("Phone", ""),
                    "tel": county_contacts._tel(ct.get("Phone")),
                    "website": county_contacts._site(site),
                    "updated": "", "source": ""})
        url = f"texas/{c['slug']}/"
        canon = (a.base_url.rstrip("/") + "/" + url) if a.base_url else None
        title = f"{f['county']} County, TX Water Wells, Groundwater Rules & Septic"
        ld = [{"@context": "https://schema.org", "@type": "Dataset",
               "name": f"{f['county']} County, Texas groundwater and septic facts",
               "description": description(f), "dateModified": f["built_at"][:10],
               "spatialCoverage": f"{f['county']} County, Texas",
               "isBasedOn": ["https://www.twdb.texas.gov/groundwater/data/",
                             "https://droughtmonitor.unl.edu/"]},
              {"@context": "https://schema.org", "@type": "BreadcrumbList",
               "itemListElement": [{"@type": "ListItem", "position": 1, "name": "Texas"},
                                   {"@type": "ListItem", "position": 2, "name": f"{f['county']} County"}]}]
        html = tpl.render(f=f, title=title, description=description(f), canonical=canon, root="../../",
                          jsonld=json.dumps(ld).replace("</", "<\\/"), lede=lede, glance=glance, well_paras=well_p,
                          level_para=level, context_paras=ctx, district_intro=d_intro, septic_intro=s_intro,
                          septic_labels=SEP_LABELS, contacts=contacts, who=who, related=rel, tool_url=a.tool_url,
                          rank=rank)
        d = out / url
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(html)
        built.append(f)

    # hub + sitemap + robots
    idx_c = [f for f in all_facts.values() if f["indexable"]]
    hub = ["<!doctype html><meta charset=utf-8><title>Texas county water well, groundwater rule and septic guides</title>"
           "<meta name=description content='County-by-county guides to Texas well drilling, groundwater district rules and septic requirements, quoted and cited.'>"
           "<link rel=stylesheet href=assets/site.css><header class=top><a href=index.html>Texas Land Check</a></header><main>"
           "<h1>Texas county guides: water wells, groundwater rules and septic</h1>"
           f"<p>{len(idx_c)} counties with verified, cited rules so far. More are added as each district’s and county’s rules are checked.</p><ul class=grid>"]
    for f in sorted(idx_c, key=lambda f: f["county"]):
        if (out / f"texas/{f['slug']}/index.html").exists():
            hub.append(f"<li><a href='texas/{f['slug']}/'>{f['county']} County</a></li>")
    hub.append("</ul></main>")
    (out / "index.html").write_text("".join(hub))
    if a.base_url:
        b = a.base_url.rstrip("/")
        urls = [b + "/"] + [f"{b}/texas/{f['slug']}/" for f in idx_c
                            if (out / f"texas/{f['slug']}/index.html").exists()]
        (out / "sitemap.xml").write_text(
            '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + "".join(f"<url><loc>{u}</loc></url>" for u in urls) + "</urlset>")
        (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {b}/sitemap.xml\n")
    print(f"rendered {len(built)} pages to {out} ({sum(f['indexable'] for f in built)} indexable)")


if __name__ == "__main__":
    main()
