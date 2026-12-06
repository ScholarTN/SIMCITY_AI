"""CSV and PDF report generation.

Reports are built in memory and streamed; file names are generated server-side
from validated ids only (no user-controlled paths)."""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.sim.metrics import METRICS

METHODOLOGY = [
    "SimCity AI is a geospatial agent-based model (Mesa) of New York City at the level of the 262 2020 "
    "Neighborhood Tabulation Areas. Zones are initialised from observed data: ACS 2019–2023 5-year estimates "
    "(population, median income, median gross rent, tenure), NYC PLUTO (building stock, floor area by use, zoning "
    "and permitted FAR), MTA subway GTFS (stations and weekday service), Zillow ZORI (rent history), NYC DOT traffic "
    "counts and DOB permits (reference/validation).",
    "Household, worker, business and landlord/developer agents interact annually: landlords set rents from realised "
    "demand and build when development is feasible and permitted by zoning capacity; businesses open, expand or close "
    "on profitability; workers choose jobs and travel modes on a congested zone network; households re-evaluate "
    "housing on affordability, commute, transit access and amenities, and are displaced when costs exceed their "
    "tolerance and no affordable alternative exists.",
    "Policy interventions modify the simulated environment (zoning capacity, commercial space, transit stations "
    "and links) at the start of year 1. Baseline and intervention scenarios share identical seeds and inputs.",
]

LIMITATIONS = [
    "Outputs are modelled scenarios, not forecasts. The model has not been validated as a predictor of "
    "ten-year outcomes; see docs/model_validation.md for the back-tests that were performed and their results.",
    "Each agent represents thousands of real households; zone-level results at low agent counts are noisy.",
    "Behavioural parameters (elasticities, tolerances, mode-choice weights) are assumptions, partly calibrated "
    "against historical rent and population data.",
    "Rent regulation, public housing, evictions, regional commuting, freight and non-commute travel are simplified "
    "or omitted. The traffic index is relative and not an observed level of service.",
    "The gentrification indicator is an estimated risk indicator; it does not establish that gentrification "
    "or displacement has occurred.",
]


def _fmt(v) -> str:
    if v is None:
        return "–"
    if isinstance(v, float):
        if abs(v) >= 1000:
            return f"{v:,.0f}"
        return f"{v:.3f}"
    return str(v)


def to_csv(results: dict, compare: dict | None = None) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["# SimCity AI simulation export", datetime.now(timezone.utc).isoformat(timespec="seconds")])
    w.writerow(["# All values are SIMULATED ESTIMATES (modelled scenario), not observations or forecasts."])
    w.writerow(["# parameters"] + [f"{k}={v}" for k, v in results["params"].items()])
    keys = [k for k in results["yearly"][0] if k != "income_distribution"]
    w.writerow([])
    w.writerow(["section", *keys])
    for row in results["yearly"]:
        w.writerow(["citywide", *[row.get(k) for k in keys]])
    w.writerow([])
    zkeys = list(results["zones"][-1][0].keys())
    w.writerow(["section", *zkeys])
    for row in results["zones"][-1]:
        w.writerow(["zone_final_year", *[row.get(k) for k in zkeys]])
    if compare:
        w.writerow([])
        w.writerow(["section", "metric", "baseline", "intervention", "difference", "relative_difference"])
        for k, v in compare["final"].items():
            w.writerow(["comparison_final_year", k, v["baseline"], v["intervention"], v["diff"], v["rel_diff"]])
    w.writerow([])
    w.writerow(["# methodology"])
    for m in METHODOLOGY:
        w.writerow([m])
    w.writerow(["# limitations"])
    for m in LIMITATIONS:
        w.writerow([m])
    return buf.getvalue().encode("utf-8")


def to_pdf(results: dict, meta: dict, compare: dict | None = None) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.6 * cm, rightMargin=1.6 * cm, topMargin=1.5 * cm,
                            bottomMargin=1.5 * cm, title="SimCity AI scenario report")
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Heading1"], textColor=colors.HexColor("#0B1120"))
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], textColor=colors.HexColor("#2563EB"))
    body = ParagraphStyle("b", parent=ss["BodyText"], fontSize=9, leading=12)
    small = ParagraphStyle("s", parent=body, fontSize=8, textColor=colors.HexColor("#475569"))
    story = [Paragraph("SimCity AI — Scenario Report", h1),
             Paragraph(f"Run: <b>{meta.get('label', '')}</b> (job {meta.get('job_id', '')}) · generated "
                       f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}", body),
             Paragraph("<b>All figures are simulated estimates from a modelled scenario — not observations and not "
                       "forecasts.</b>", small), Spacer(1, 8)]
    p = results["params"]
    story.append(Paragraph("Parameters", h2))
    prow = [[k, _fmt(v)] for k, v in p.items()]
    story.append(_table([["parameter", "value"], *prow], [7 * cm, 5 * cm]))
    if results.get("policies_applied"):
        story.append(Paragraph("Interventions applied", h2))
        for s in results["policies_applied"]:
            eff = ", ".join(f"{k}: {_fmt(v)}" for k, v in s["effects"].items())
            story.append(Paragraph(f"<b>{s['policy']}</b> ({s['type']}) — zones {', '.join(s['zones'][:12])}"
                                   f"{'…' if len(s['zones']) > 12 else ''}. {eff}", body))
    story.append(Paragraph("Citywide results (start vs final year)", h2))
    y0, y1 = results["yearly"][0], results["yearly"][-1]
    rows = [["metric", "unit", f"year {y0['year']}", f"year {y1['year']}"]]
    for k, m in METRICS.items():
        if k in y0 and k != "income_distribution":
            rows.append([m["label"], m["unit"], _fmt(y0.get(k)), _fmt(y1.get(k))])
    story.append(_table(rows, [6 * cm, 4 * cm, 3.5 * cm, 3.5 * cm]))
    if compare:
        story.append(Paragraph("Scenario comparison (intervention − baseline, final year)", h2))
        rows = [["metric", "baseline", "intervention", "difference"]]
        for k, v in compare["final"].items():
            rows.append([v["label"], _fmt(v["baseline"]), _fmt(v["intervention"]), _fmt(v["diff"])])
        story.append(_table(rows, [6 * cm, 3.6 * cm, 3.6 * cm, 3.6 * cm]))
    story.append(PageBreak())
    story.append(Paragraph("Metric definitions", h2))
    for k, m in METRICS.items():
        story.append(Paragraph(f"<b>{m['label']}</b> ({m['unit']}, {m['type']}): {m['definition']} "
                               f"<i>Method:</i> {m['method']} <i>Limitations:</i> {m['limitations']}", small))
    story.append(Paragraph("Methodology", h2))
    for t in METHODOLOGY:
        story.append(Paragraph(t, body))
    story.append(Paragraph("Limitations", h2))
    for t in LIMITATIONS:
        story.append(Paragraph("• " + t, body))
    doc.build(story)
    return buf.getvalue()


def _table(rows, widths):
    t = Table(rows, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#151F30")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#CBD5E1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1F5F9")]),
    ]))
    return t
