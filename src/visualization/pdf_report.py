"""Server-generated PDF land report (ReportLab).

Cover page: tract map on USGS imagery, parcel facts, the overall verdict,
biggest risks and rough extra cost, plus an optional "Prepared by" broker
name and logo. Then every answer card, the "before you buy" checklist with
contacts, sources with dates, and the disclaimer.

Fonts are matplotlib's bundled DejaVu Sans, so symbols (–, §, ≥) render and
nothing depends on fonts installed on the server.
"""

import io
import math
import os
from datetime import date

import matplotlib
import requests

from http_identity import USER_AGENT  # noqa: E402
from matplotlib.figure import Figure
from PIL import Image as PILImage
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (Image, KeepTogether, PageBreak, Paragraph,
                                SimpleDocTemplate, Spacer, Table, TableStyle)
from xml.sax.saxutils import escape

from costs.estimate import format_money

FONT_DIR = os.path.join(matplotlib.get_data_path(), "fonts", "ttf")
pdfmetrics.registerFont(TTFont("DejaVu", os.path.join(FONT_DIR,
                                                      "DejaVuSans.ttf")))
pdfmetrics.registerFont(TTFont("DejaVu-Bold", os.path.join(
    FONT_DIR, "DejaVuSans-Bold.ttf")))

IMAGERY = ("https://basemap.nationalmap.gov/arcgis/rest/services/"
           "USGSImageryOnly/MapServer/export")
STATUS_COLOR = {"good": colors.HexColor("#2e9e44"),
                "check": colors.HexColor("#c99400"),
                "problem": colors.HexColor("#d63b3b"),
                "unknown": colors.HexColor("#8a8a8a"),
                "failed": colors.HexColor("#e8710a"),
                "info": colors.HexColor("#2b6cb0")}
STATUS_WORD = {"good": "NOTHING FLAGGED", "check": "LOOK INTO THIS",
               "problem": "LIKELY PROBLEM", "unknown": "NOT ENOUGH DATA",
               "failed": "COULDN'T CHECK",
               "info": "ESTIMATE"}
DISCLAIMER = (
    "Screening estimate from public records. It is not engineering, "
    "geoscience, hydrogeologic, surveying, appraisal, title or legal work, "
    "is not sealed or certified by a licensed professional, and must not be "
    "represented as such. Records can be incomplete or out of date; rules "
    "change. Confirm every requirement with the agency named before you rely "
    "on it. See the Terms & sources page of the Texas Land Check app for "
    "the notice that applies to this report.")
NOTICE_SHORT = (
    "**A screening, not a clearance.** This report is built from public "
    "records and automated estimates. It is not engineering, surveying, "
    "title, legal or appraisal work, and it can be wrong or out of date. "
    "Confirm every item with the agency named before you rely on it.")


def _styles():
    base = dict(fontName="DejaVu", fontSize=9.5, leading=12.5,
                alignment=TA_LEFT)
    return {
        "title": ParagraphStyle("title", **{**base, "fontName": "DejaVu-Bold",
                                            "fontSize": 22, "leading": 26}),
        "sub": ParagraphStyle("sub", **{**base, "textColor": colors.grey}),
        "h2": ParagraphStyle("h2", **{**base, "fontName": "DejaVu-Bold",
                                      "fontSize": 13, "leading": 17,
                                      "spaceBefore": 10, "spaceAfter": 4}),
        "q": ParagraphStyle("q", **{**base, "fontSize": 7.5,
                                    "textColor": colors.grey}),
        "h": ParagraphStyle("h", **{**base, "fontName": "DejaVu-Bold",
                                    "fontSize": 10.5, "leading": 13.5}),
        "body": ParagraphStyle("body", **base),
        "small": ParagraphStyle("small", **{**base, "fontSize": 7.5,
                                            "leading": 9.5,
                                            "textColor": colors.grey}),
        # The notice a reader must be able to read: 9 pt, dark.
        "notice": ParagraphStyle("notice", **{
            **base, "fontSize": 9, "leading": 11.5,
            "textColor": colors.HexColor("#333333")}),
    }


def _p(text, style):
    """Paragraph from plain text with **bold** support."""
    safe = escape(text or "")
    parts = safe.split("**")
    safe = "".join(f"<b>{p}</b>" if i % 2 else p for i, p in enumerate(parts))
    return Paragraph(safe.replace("<b>", "<font name='DejaVu-Bold'>")
                     .replace("</b>", "</font>"), style)


def map_png(lat, lon, rings=None, flood_rings=None, size_px=900,
            timeout=15):
    """Tract outline over USGS imagery (falls back to a plain outline)."""
    if rings:
        xs = [p[0] for ring in rings for p in ring]
        ys = [p[1] for ring in rings for p in ring]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    else:
        x0 = x1 = lon
        y0 = y1 = lat
    pad = max(x1 - x0, y1 - y0) * 0.25 + 0.0015
    x0, x1, y0, y1 = x0 - pad, x1 + pad, y0 - pad, y1 + pad
    # square on the ground
    kx = math.cos(math.radians(lat))
    half = max((x1 - x0) * kx, y1 - y0) / 2
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    x0, x1 = cx - half / kx, cx + half / kx
    y0, y1 = cy - half, cy + half
    background = None
    try:
        response = requests.get(IMAGERY, params={
            "bbox": f"{x0},{y0},{x1},{y1}", "bboxSR": 4326, "imageSR": 4326,
            "size": f"{size_px},{size_px}", "format": "jpg", "f": "image"},
            timeout=timeout, headers={"User-Agent": USER_AGENT})
        response.raise_for_status()
        if "image" in response.headers.get("content-type", ""):
            background = PILImage.open(io.BytesIO(response.content))
    except requests.RequestException:
        background = None
    fig = Figure(figsize=(6, 6), dpi=150)
    ax = fig.add_axes([0, 0, 1, 1])
    if background is not None:
        ax.imshow(background, extent=(x0, x1, y0, y1), aspect="auto")
    else:
        ax.set_facecolor("#eef0ea")
    for ring in flood_rings or []:
        for part in ring:
            ax.fill([p[0] for p in part], [p[1] for p in part],
                    color="#3b7bd6", alpha=0.35, lw=0)
    for ring in rings or []:
        ax.plot([p[0] for p in ring], [p[1] for p in ring], color="#ffd400",
                lw=2.5)
    if not rings:
        ax.plot([lon], [lat], marker="o", color="#ffd400", markersize=12,
                markeredgecolor="black")
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_axis_off()
    ax.text(0.01, 0.01, "Imagery: USGS The National Map" if background
            is not None else "Imagery unavailable", transform=ax.transAxes,
            fontsize=7, color="white" if background is not None else "grey",
            va="bottom")
    out = io.BytesIO()
    fig.savefig(out, format="jpeg", pil_kwargs={"quality": 85})
    return out.getvalue()


def _card(answer, st):
    kind = answer.get("kind") or answer["status"]
    color = STATUS_COLOR[kind]
    rows = [[_p(answer["question"].upper(), st["q"])],
            [_p(f"{STATUS_WORD[kind]} · {answer['headline']}",
                st["h"])]]
    rows += [[_p(d, st["body"])] for d in answer["details"]]
    sources = "; ".join(f"{n} ({w})" if w else n
                        for n, w in answer.get("sources") or [])
    if sources:
        rows.append([_p("Source: " + sources, st["small"])])
    table = Table(rows, colWidths=[7.0 * inch])
    table.setStyle(TableStyle([
        ("LINEBEFORE", (0, 0), (0, -1), 4, color),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cccccc")),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    return KeepTogether([table, Spacer(1, 6)])


def _cost_table(items, st, per_year=False):
    unit = "/yr" if per_year else ""
    rows = [[_p("Item", st["q"]), _p("Range", st["q"]),
             _p("Confidence", st["q"]), _p("Based on", st["q"])]]
    for i in items:
        rows.append([_p(i.label, st["body"]),
                     _p(f"{_money(i.low)}–{_money(i.high)}{unit}",
                        st["body"]),
                     _p(i.confidence, st["body"]),
                     _p(i.based_on, st["small"])])
    table = Table(rows, colWidths=[1.5 * inch, 1.25 * inch, 0.8 * inch,
                                   3.45 * inch], repeatRows=1)
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#dddddd")),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    return table


def _money(value):
    return format_money(value)


def build_pdf(report):
    """report: dict with title, summary_rows [(label, value)], verdict,
    answers, checklist [(task, why, who)], lat, lon, rings, flood_rings,
    prepared_by, logo_bytes, data_as_of."""
    st = _styles()
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=letter, leftMargin=0.75 * inch,
                            rightMargin=0.75 * inch, topMargin=0.7 * inch,
                            bottomMargin=0.7 * inch,
                            title=f"Land report — {report['title']}")
    story = []

    header = []
    if report.get("logo_bytes"):
        try:
            logo = PILImage.open(io.BytesIO(report["logo_bytes"]))
            ratio = logo.height / max(logo.width, 1)
            header.append(Image(io.BytesIO(report["logo_bytes"]),
                                width=1.4 * inch, height=1.4 * inch * ratio))
        except Exception:
            pass
    story += header
    story.append(_p("Land report", st["title"]))
    story.append(_p(report["title"], st["h"]))
    prepared = f"Prepared {date.today():%B %d, %Y}"
    if report.get("prepared_by"):
        prepared += f" by {report['prepared_by']}"
    prepared += " · Texas Land Check"
    if report.get("data_as_of"):
        prepared += f" · data as of {report['data_as_of']}"
    story.append(_p(prepared, st["sub"]))
    story.append(Spacer(1, 8))

    map_img = Image(io.BytesIO(map_png(report["lat"], report["lon"],
                                       report.get("rings"),
                                       report.get("flood_rings"))),
                    width=3.3 * inch, height=3.3 * inch)
    facts = Table([[_p(label, st["q"]), _p(str(value), st["body"])]
                   for label, value in report["summary_rows"]],
                  colWidths=[1.15 * inch, 2.35 * inch])
    facts.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                               ("LINEBELOW", (0, 0), (-1, -1), 0.25,
                                colors.HexColor("#dddddd"))]))
    top = Table([[map_img, facts]], colWidths=[3.45 * inch, 3.55 * inch])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP")]))
    story.append(top)

    v = report["verdict"]
    story.append(_p("Summary", st["h2"]))
    rated = ("failed" if v["rating"][0] == "unknown" and v.get("failed")
             else v["rating"][0])
    story.append(_p(f"{STATUS_WORD[rated]} · {v['rating'][1]}", st["h"]))
    if v["risks"]:
        story.append(_p("Biggest risks:", st["q"]))
        for a in v["risks"]:
            story.append(_p(f"• {report.get('risk_text', lambda x: x['headline'])(a)}",
                            st["body"]))
    if v.get("opportunities"):
        story.append(_p("Opportunities:", st["q"]))
        for text in v["opportunities"]:
            story.append(_p(f"+ {text}", st["body"]))
    story.append(Spacer(1, 6))
    notice = Table([[_p(NOTICE_SHORT, st["notice"])]], colWidths=[7.0 * inch])
    notice.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#bbbbbb")),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f6f6f4")),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    story.append(notice)
    story.append(Spacer(1, 6))
    cost = v["cost"]
    if cost.get("hidden"):
        story.append(_p("Cost to make it buildable", st["h2"]))
        story.append(_p("**Not shown.** " + cost["hidden"], st["body"]))
    else:
        cost = v["cost"]
        existing = cost.get("existing_buildings")
        story.append(_p("Cost to make it buildable (one homesite"
                        + (", if you build a new home" if existing else "")
                        + ")", st["h2"]))
        if existing:
            head, rest = existing.split(":", 1)
            story.append(_p(f"**{head}:**{rest}", st["body"]))
        story.append(_p(f"**Typically {_money(cost['typical'])} one-time** "
                        f"(likely range {_money(cost['p10'])}–"
                        f"{_money(cost['p90'])}) · {cost['confidence']} "
                        "confidence", st["body"]))
        if not v.get("acres_known", True):
            story.append(_p("Tract size unknown: driveway, power and survey "
                            "ranges are wide.", st["small"]))
        story.append(_cost_table(cost["items"], st))
        if cost["annual"]:
            story.append(Spacer(1, 4))
            story.append(_p(f"**Every year: {_money(cost['annual_total'][0])}–"
                            f"{_money(cost['annual_total'][1])}/yr**",
                            st["body"]))
            story.append(_cost_table(cost["annual"], st, per_year=True))
        for text in cost.get("not_priced") or []:
            story.append(_p(f"**Not priced:** {text}", st["small"]))
        story.append(_p(report.get("cost_note", ""), st["small"]))


    story.append(PageBreak())
    story.append(_p("Answers", st["h2"]))
    for answer in report["answers"]:
        story.append(_card(answer, st))

    story.append(_p("Before you buy", st["h2"]))
    for task, why, who in report["checklist"]:
        story.append(KeepTogether([
            _p(f"☐ **{task}** — {why}", st["body"]),
            _p(f"Who: {who}", st["small"]), Spacer(1, 4)]))

    sources = {}
    for answer in report["answers"]:
        for name, when in answer.get("sources") or []:
            sources[name] = when
    story.append(_p("Sources", st["h2"]))
    for name, when in sorted(sources.items()):
        story.append(_p(f"• {name}" + (f" — {when}" if when else ""),
                        st["small"]))
    story.append(_p("Disclaimer", st["h2"]))
    story.append(_p(DISCLAIMER, st["notice"]))

    def footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont("DejaVu", 7)
        canvas.setFillColor(colors.grey)
        canvas.drawString(0.75 * inch, 0.45 * inch,
                          f"Land report · {report['title'][:80]}")
        canvas.drawRightString(letter[0] - 0.75 * inch, 0.45 * inch,
                               f"Page {doc_.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()
