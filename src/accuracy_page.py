"""Public "How accurate is this?" page.

Shows, in plain language, (1) the back-test of the well predictions
(docs/accuracy/backtest_results.json, made by tests/accuracy/backtest.py) and
(2) a counts-only summary of the 50-tract accuracy audit. Every figure and every
claim is built from those files: if a number is missing or its sample is too
small, the sentence is not shown. No tract coordinates, parcel or owner details
are read or displayed.

Use: `from accuracy_page import render_accuracy_page` and call it inside a page
(it does not call st.set_page_config).
"""

import csv
import json
import sys
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "src" / "visualization", ROOT / "src"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from common import (NEUTRAL, PRIMARY, SERIES_COLORS, show_chart)  # noqa: E402

DOCS = ROOT / "docs" / "accuracy"
MIN_WELLS = 300           # no headline from fewer scored wells than this
RATING_WORDS = {"problem": "possible deal-killer",
                "check": "some items to check",
                "good": "no red flags found"}
GRADE_ORDER = ["correct", "plausible-unverified", "overconfident",
               "misleading", "wrong"]
GRADE_WORDS = {"correct": "checked and correct",
               "plausible-unverified": "plausible, no independent source to check",
               "overconfident": "overconfident wording",
               "misleading": "misleading",
               "wrong": "wrong"}
# Fixed in the app after the audit (from the project's change log).
FIXED = [
    "A road missing from the state road map is now a \"check\", not a red "
    "problem, and the cost box no longer prices a driveway from that gap.",
    "\"Too small for a homesite\" is split from \"no buildable ground\" and "
    "no longer fires when public water or an existing lot applies.",
    "The overall verdict now mentions cards with not enough data, and floodplain "
    "is judged by whether the building site is affected.",
    "A county guessed from nearby wells is labelled unconfirmed, and a point near "
    "a county line says the land may continue next door.",
    "Septic is no longer called \"workable\" when the soils are unrated.",
]


# ----------------------------------------------------------- loading
def load_results(path=None):
    path = Path(path) if path else DOCS / "backtest_results.json"
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and "depth" in data else None


def load_audit(folder=None):
    """Counts only. Returns None when there is no audit file. Prefers the
    after-fixes run when it exists."""
    folder = Path(folder) if folder else DOCS
    after = folder / "results_after_fixes.json"
    first = folder / "results.json"
    src = after if after.exists() else first
    try:
        tracts = json.loads(src.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(tracts, list) or not tracts:
        return None
    ratings = {}
    for t in tracts:
        key = ((t.get("verdict") or {}).get("rating") or ["unknown"])[0]
        ratings[key] = ratings.get(key, 0) + 1
    grades = {}
    csv_path = (folder / "results_after_fixes.csv"
                if after.exists() and (folder / "results_after_fixes.csv").exists()
                else folder / "results.csv")
    try:
        with open(csv_path, newline="") as fh:
            for row in csv.DictReader(fh):
                g = row.get("grade")
                if g:
                    grades[g] = grades.get(g, 0) + 1
    except OSError:
        pass
    regions = {}
    for t in tracts:
        regions[t.get("region", "?")] = regions.get(t.get("region", "?"), 0) + 1
    return {"tracts": len(tracts), "ratings": ratings, "grades": grades,
            "regions": regions, "after_fixes": after.exists(),
            "found": _found_titles(folder / "SUMMARY.md")}


def _found_titles(path):
    """Titles of the audit's ranked problems (bold lead of each numbered item
    in 'Systematic problems'); no tract names appear there."""
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return []
    out, inside, item = [], False, None

    def close():
        if item:
            text = " ".join(item)
            if text.count("**") >= 2:
                out.append(" ".join(text.split("**")[1].split())
                           .rstrip(".").replace("`", ""))
    for line in lines:
        if line.startswith("## "):
            close()
            item = None
            inside = line.lower().startswith("## systematic problems")
            continue
        if not inside:
            continue
        head = line[:3].strip().rstrip(".")
        if head.isdigit():
            close()
            item = [line[line.index(".") + 1:]]
        elif item is not None and line.strip():
            item.append(line.strip())
        elif item is not None:
            close()
            item = None
    close()
    return out


# ----------------------------------------------------------- number helpers
def _v(d, key):
    """(value, lo, hi) of a metric dict entry, or None."""
    m = (d or {}).get(key)
    if isinstance(m, dict) and m.get("value") is not None:
        return m["value"], m.get("lo"), m.get("hi")
    return None


def _pct(x):
    return f"{x * 100:.0f}%"


def _rng(v, fmt):
    value, lo, hi = v
    return f"{fmt(value)}, 95% interval {fmt(lo)} to {fmt(hi)}"


def _ft(x):
    return f"{int(x + 0.5):,} ft"


def _skill_sentence(subject, base_name, v):
    """Gate wording on the interval: only say 'beats' if the interval excludes 0."""
    value, lo, hi = v
    rng = f"(95% interval {_pct(lo)} to {_pct(hi)})"
    if lo is not None and lo > 0:
        return (f"{subject} the app's median error is {_pct(value)} smaller than "
                f"simply using {base_name} {rng}.")
    if hi is not None and hi < 0:
        return (f"{subject} the app was WORSE than simply using {base_name} "
                f"({_pct(-value)} larger error) {rng}.")
    return (f"{subject} the app was no better than simply using {base_name}: "
            f"{_pct(value)} smaller error, and the 95% interval ({_pct(lo)} to "
            f"{_pct(hi)}) includes zero.")


def headline_sentences(res):
    """Plain-language sentences, each built from the JSON and only emitted when
    the numbers and the sample size support them. Returns a list of
    (key, text)."""
    meta = res.get("meta", {})
    cutoff = meta.get("cutoff", "the cutoff")
    out = []
    d = (res.get("depth") or {}).get("estimate_shown") or {}
    x80, w50, mae = _v(d, "x80"), _v(d, "within50ft"), _v(d, "mae")
    if d.get("n", 0) >= MIN_WELLS and x80:
        out.append(("depth_x80", (
            f"Typical well depth: for 80% of wells drilled after {cutoff}, the "
            f"depth we would have shown was within {_ft(x80[0])} of the driller's "
            f"reported depth (95% interval {_ft(x80[1])} to {_ft(x80[2])}; "
            f"{d['n']:,} wells).")))
        if w50 and mae:
            out.append(("depth_50", (
                f"The median miss was {_ft(mae[0])}, and {_pct(w50[0])} of wells were "
                f"within 50 ft (95% interval {_pct(w50[1])} to {_pct(w50[2])}).")))
    lv = (res.get("level") or {}).get("estimate_shown") or {}
    lx = _v(lv, "x80")
    if lv.get("n", 0) >= MIN_WELLS and lx:
        out.append(("level_x80", (
            f"Depth to water: for 80% of wells the predicted depth to water was "
            f"within {_ft(lx[0])} of the reported level (95% interval "
            f"{_ft(lx[1])} to {_ft(lx[2])}; {lv['n']:,} wells).")))
    yl = (res.get("yield") or {}).get("estimate_shown") or {}
    f2 = _v(yl, "within_factor2")
    if yl.get("n", 0) >= MIN_WELLS and f2:
        out.append(("yield_f2", (
            f"Yield: {_pct(f2[0])} of wells produced within a factor of two of "
            f"the predicted gallons a minute (95% interval {_pct(f2[1])} to "
            f"{_pct(f2[2])}; {yl['n']:,} wells).")))
    for key, label, d_ in (("depth", "Well depth", d), ("level", "Depth to water", lv)):
        s = _v(d_, "skill_county")
        if d_.get("n", 0) >= MIN_WELLS and s:
            out.append((f"{key}_skill", _skill_sentence(
                f"{label}:", "the median of wells in the same county", s)))
    s = _v(yl, "skill_factor_county") or _v(yl, "skill_county")
    if yl.get("n", 0) >= MIN_WELLS and s:
        out.append(("yield_skill", _skill_sentence(
            "Yield:", "the median of wells in the same county", s)))
    return out


def calibration_rows(res):
    """[(label, n, cover50, cover80)] where the spread claims can be tested."""
    rows = []
    for key, label in (("depth", "Depth"), ("level", "Depth to water"),
                       ("yield", "Yield")):
        d = (res.get(key) or {}).get("estimate_shown") or {}
        c5, c8 = _v(d, "cover50"), _v(d, "cover80")
        if c5 and c8 and d.get("cal_n", 0) >= MIN_WELLS:
            rows.append((label, d["cal_n"], c5, c8))
    return rows


def calibration_sentence(rows):
    if not rows:
        return None
    parts = []
    for label, n, c5, c8 in rows:
        ok5 = c5[1] <= .5 <= c5[2]
        ok8 = c8[1] <= .8 <= c8[2]
        verdict = ("about right" if ok5 and ok8 else
                   "slightly wide" if c5[0] > .5 and c8[0] > .8 else
                   "slightly narrow" if c5[0] < .5 and c8[0] < .8 else "mixed")
        parts.append(f"{label.lower()} {_pct(c5[0])} and {_pct(c8[0])} ({verdict})")
    return ("When we show a typical range, the real well should land inside the "
            "middle 50% of nearby wells half the time and inside the middle 80% "
            "four times in five. For new wells the shares were, for the 50% and "
            "80% ranges: " + "; ".join(parts) + ".")


def not_better_notes(res):
    """Where the numbers say the app does NOT beat a naive guess, built from
    the JSON so it cannot go stale."""
    notes = []
    for key, label, skill in (("depth", "well depth", "skill_county"),
                              ("level", "depth to water", "skill_county"),
                              ("yield", "yield", "skill_factor_county")):
        d = (res.get(key) or {}).get("estimate_shown") or {}
        s = _v(d, skill) or _v(d, "skill_county")
        if d.get("n", 0) >= MIN_WELLS and s and s[1] is not None and s[1] <= 0:
            notes.append(
                f"For {label}, the nearby-well estimate was not measurably better "
                f"than the county median (skill {_pct(s[0])}, 95% interval "
                f"{_pct(s[1])} to {_pct(s[2])}). It was better than a statewide guess.")
    aq = res.get("aquifer") or {}
    top, naive = aq.get("top_ranked_correct_share"), aq.get("naive_most_common_aquifer_share")
    ci = aq.get("top_ranked_correct_ci")
    if top is not None and naive is not None and ci and ci[1] >= naive:
        notes.append(
            f"For the aquifer, naming the top aquifer from well depths was right "
            f"{_pct(top)} of the time (interval {_pct(ci[0])} to {_pct(ci[1])}), "
            f"no better than guessing the most common aquifer nearby "
            f"({_pct(naive)}). The estimate does add value by naming more than one "
            f"aquifer where several are common.")
    cov = ((res.get("depth") or {}).get("coverage_of_test_wells") or {})
    c50, c20 = (cov.get("share_with_50_or_more_reports"),
                cov.get("share_with_20_or_more_reports"))
    if c50 is not None and c20 is not None:
        notes.append(
            f"{_pct(c50)} of the new wells had 50 or more reports within 5 miles and "
            f"only {_pct(1 - c20)} had fewer than 20, so the test says little about "
            f"remote land with few nearby wells.")
    return notes


# ----------------------------------------------------------- charts
def chart_within(res):
    d = (res.get("depth") or {}).get("estimate_shown") or {}
    cats, app, county, state = [], [], [], []
    for t in (25, 50, 100):
        a = _v(d, f"within{t}ft")
        c, s = d.get(f"within{t}ft_county"), d.get(f"within{t}ft_state")
        if a and c is not None and s is not None:
            cats.append(f"within {t} ft")
            app.append(a[0] * 100)
            county.append(c * 100)
            state.append(s * 100)
    if not cats:
        return None
    fig = go.Figure()
    for name, vals, color in (("Land check (nearby wells)", app, PRIMARY),
                              ("Same-county median", county, SERIES_COLORS[1]),
                              ("Statewide median", state, NEUTRAL)):
        fig.add_bar(x=cats, y=vals, name=name, marker_color=color,
                    text=[f"{v:.0f}%" for v in vals], textposition="outside")
    fig.update_layout(barmode="group", height=340, margin=dict(t=30, b=10),
                      yaxis=dict(title="share of new wells", ticksuffix="%",
                                 range=[0, 100]),
                      legend=dict(orientation="h", y=-0.2))
    return fig


def chart_calibration(rows):
    if not rows:
        return None
    labels = [r[0] for r in rows]
    fig = go.Figure()
    for idx, (name, nominal, color) in enumerate((("middle 50% range", .5, PRIMARY),
                                                  ("middle 80% range", .8, SERIES_COLORS[1]))):
        vals = [r[2 + idx] for r in rows]
        fig.add_bar(x=labels, y=[v[0] * 100 for v in vals], name=name,
                    marker_color=color,
                    error_y=dict(type="data", symmetric=False,
                                 array=[(v[2] - v[0]) * 100 for v in vals],
                                 arrayminus=[(v[0] - v[1]) * 100 for v in vals]))
        fig.add_hline(y=nominal * 100, line_dash="dot", line_color=color,
                      annotation_text=f"{nominal:.0%} if honest",
                      annotation_position="top left")
    fig.update_layout(barmode="group", height=340, margin=dict(t=30, b=10),
                      yaxis=dict(title="real well inside the range",
                                 ticksuffix="%", range=[0, 100]),
                      legend=dict(orientation="h", y=-0.2))
    return fig


def region_table(res):
    rows = []
    for region, d in ((res.get("depth") or {}).get("by_region") or {}).items():
        mae, w50, sk = _v(d, "mae"), _v(d, "within50ft"), _v(d, "skill_county")
        if d.get("n", 0) >= 100 and mae and w50 and sk:
            rows.append({"Region": region, "Wells tested": f"{d['n']:,}",
                         "Typical miss": _ft(mae[0]),
                         "Within 50 ft": _pct(w50[0]),
                         "Better than county median by":
                             f"{_pct(sk[0])} ({_pct(sk[1])} to {_pct(sk[2])})"})
    return rows


# ----------------------------------------------------------- page
def _render_backtest(res):
    meta = res.get("meta", {})
    n = meta.get("sample_size")
    st.subheader("1. Back-test: could we have predicted wells drilled later?")
    st.markdown(
        "We froze the data on a past date, then asked the Land check to predict "
        "wells that were drilled afterwards, using only what was known on that "
        "date. We compared its typical depth, depth to water and yield "
        "(the median of nearby driller reports) with what the new wells' drillers "
        "reported.")
    if n:
        st.caption(
            f"Data frozen {meta.get('cutoff')}; {n:,} wells drilled afterwards, "
            f"sampled across {len(meta.get('test_wells_by_region') or {}) or 'several'} "
            f"regions of Texas and weighted back to all "
            f"{meta.get('test_pool_wells', 0):,} new water-supply wells; compared with "
            f"{meta.get('training_wells', 0):,} earlier reports. Run "
            f"{meta.get('run_date', '')}.")
    sentences = headline_sentences(res)
    if not sentences:
        st.info("The back-test sample is too small to publish a headline.")
    for _, text in sentences:
        st.markdown(f"- {text}")
    fig = chart_within(res)
    if fig:
        st.markdown("**How often the estimate was close, compared with simple guesses**")
        show_chart(fig)
        st.caption("Well depth, wells with 10 or more reports nearby. "
                   "A guess that ignores nearby wells is the bar to beat.")
    cal = calibration_rows(res)
    sent = calibration_sentence(cal)
    if sent:
        st.markdown("**Is the range honest?**")
        st.write(sent)
        fig = chart_calibration(cal)
        if fig:
            show_chart(fig)
    rows = region_table(res)
    if rows:
        st.markdown("**By region (well depth)**")
        st.dataframe(rows, hide_index=True, width="stretch")
        st.caption("Misses are in feet, so they are larger where wells are deeper "
                   "(Hill Country, East and South Texas).")
    notes = not_better_notes(res)
    if notes:
        st.markdown("**Where we do not beat a simple guess, and what this cannot tell you**")
        for note in notes:
            st.markdown(f"- {note}")
    rb = (res.get("robustness") or {})
    for cutoff, r2 in rb.items():
        d2 = (r2.get("depth") or {}).get("estimate_shown") or {}
        x2 = _v(d2, "x80")
        if x2 and d2.get("n", 0) >= MIN_WELLS:
            st.caption(
                f"Repeated with data frozen {cutoff}: 80% of wells within "
                f"{_ft(x2[0])} for depth (95% interval {_ft(x2[1])} to {_ft(x2[2])}).")


def _render_audit(audit):
    st.subheader("2. Audit: 50 tracts checked against independent sources")
    if not audit:
        st.info("Audit results not published yet.")
        return
    n = audit["tracts"]
    st.markdown(
        f"We ran {n} tracts spread across Texas through the Land check and compared "
        "each card with independent sources and with what is known about the place. "
        f"The tracts were picked to stress the tool (roughly one per county), so "
        f"counts below are not Texas-wide rates.")
    if audit["after_fixes"]:
        st.caption("Counts below are from the re-run after the fixes.")
    else:
        st.caption("Counts below are from the first run, before the fixes listed next.")
    r = audit["ratings"]
    if r:
        parts = [f"{c} \"{RATING_WORDS.get(k, k)}\"" for k, c in
                 sorted(r.items(), key=lambda kv: -kv[1])]
        st.markdown(f"- Overall verdicts across the {n} tracts: " + ", ".join(parts) + ".")
    g = audit["grades"]
    total = sum(g.values())
    if total:
        parts = [f"{g[k]} {GRADE_WORDS[k]}" for k in GRADE_ORDER if g.get(k)]
        st.markdown(f"- Of {total} tract-card answers graded: " + "; ".join(parts) + ".")
        st.caption("Only a minority were read by hand. A card is graded \"correct\" only "
                   "when an independent source confirmed it; the rest are \"plausible\" "
                   "if nothing contradicted them.")
        fig = go.Figure(go.Bar(
            y=[GRADE_WORDS[k] for k in GRADE_ORDER if g.get(k)][::-1],
            x=[g[k] for k in GRADE_ORDER if g.get(k)][::-1], orientation="h",
            marker_color=PRIMARY))
        fig.update_layout(height=260, margin=dict(t=10, b=10, l=10),
                          xaxis_title="tract-card answers")
        show_chart(fig)
    if audit["found"]:
        st.markdown("**What the audit found (ranked by risk to a buyer)**")
        for title in audit["found"]:
            st.markdown(f"- {title}")
        st.markdown("**What we fixed afterwards**")
        for text in FIXED:
            st.markdown(f"- {text}")


def _render_limits(res):
    st.subheader("3. What we can't verify")
    st.markdown(
        "- **The \"actual\" wells are the drillers' own reports**, not independent "
        "measurements. Reports contain errors, and the same kind of report is used "
        "to predict. The test shows the estimate is consistent over time and place; "
        "it does not prove any one well.\n"
        "- **Your well can differ from the typical well.** Use the range, not just "
        "the middle, and get a local driller's quote.\n"
        "- **Wells cluster where people drill.** New wells often sit near wells "
        "drilled a few years earlier, so the test flatters the tool compared with "
        "a first well in an undeveloped area.\n"
        "- **Flood, soils, pipelines, wildfire, habitat, minerals and water quality** "
        "have no second source for us to check against; the audit could only look "
        "for contradictions.\n"
        "- **Cost ranges** were checked for consistency only, not against real quotes.\n"
        "- **Groundwater district and aquifer expectations** in the audit come from "
        "general knowledge, so agreement shows consistency, not independent proof.")
    if res:
        st.caption("Method, tables and how to re-run: docs/accuracy/BACKTEST.md.")


def render_accuracy_page(results_path=None, audit_dir=None):
    """The public accuracy page. Reads docs/accuracy/*.json (or the given
    paths); with no back-test file it shows a neutral message."""
    st.header("How accurate is this?")
    st.write(
        "We test the Land check against what actually happened, and we tell you "
        "where it falls short. Two checks: a back-test of the well predictions, and "
        "an audit of 50 tracts.")
    res = load_results(results_path)
    if res:
        _render_backtest(res)
    else:
        st.subheader("1. Back-test: could we have predicted wells drilled later?")
        st.info("Back-test results not published yet.")
    _render_audit(load_audit(audit_dir))
    _render_limits(res)
