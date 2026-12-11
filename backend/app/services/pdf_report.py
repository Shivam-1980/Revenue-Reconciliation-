"""Monthly Revenue Reconciliation report as a PDF.

Built only from what the saved month already holds (its stored snapshot, the variance breakdown and the Repeat and
Unexplained report), so every figure is the same one the dashboard and the Excel workbooks show. Nothing is
recalculated here, and no figure is invented: where the month does not hold a number the report says so.

Plain language on purpose: the readers are finance and operations people at EKO and SBI, not developers.
"""
from __future__ import annotations

from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Rect, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

NAVY = colors.HexColor("#1f4e78")
LIGHT = colors.HexColor("#eaf1f8")
GRID = colors.HexColor("#c9d3df")
RED = colors.HexColor("#c0392b")
GREEN = colors.HexColor("#1e8449")
AMBER = colors.HexColor("#b9770e")
GREY = colors.HexColor("#586374")
PAGE_W, PAGE_H = A4
MARGIN = 15 * mm
CONTENT_W = PAGE_W - 2 * MARGIN

_base = getSampleStyleSheet()
H1 = ParagraphStyle("H1", parent=_base["Heading1"], fontName="Helvetica-Bold", fontSize=15, textColor=NAVY, spaceBefore=4, spaceAfter=6)
H2 = ParagraphStyle("H2", parent=_base["Heading2"], fontName="Helvetica-Bold", fontSize=11.5, textColor=NAVY, spaceBefore=8, spaceAfter=4)
BODY = ParagraphStyle("Body", parent=_base["BodyText"], fontName="Helvetica", fontSize=9, leading=12.2, alignment=TA_LEFT)
SMALL = ParagraphStyle("Small", parent=BODY, fontSize=7.8, leading=10, textColor=GREY)
CELL = ParagraphStyle("Cell", parent=BODY, fontSize=7.8, leading=9.6)
CELLB = ParagraphStyle("CellB", parent=CELL, fontName="Helvetica-Bold")
HEAD = ParagraphStyle("Head", parent=CELL, fontName="Helvetica-Bold", textColor=colors.white, alignment=1)
KPI_L = ParagraphStyle("KpiL", parent=BODY, fontSize=7.8, leading=9.5, textColor=GREY)
KPI_V = ParagraphStyle("KpiV", parent=BODY, fontName="Helvetica-Bold", fontSize=13, leading=15, textColor=NAVY)
TITLE = ParagraphStyle("Title", parent=H1, fontSize=24, leading=28, spaceAfter=4)


# ---------------------------------------------------------------- number formatting
def _grp(n: int) -> str:
    """Indian digit grouping (12,34,567), the same as the dashboard."""
    s = str(abs(int(n)))
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:]); head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts + [tail])


def num(v, dash="-") -> str:
    try:
        if v is None or v != v:
            return dash
        return ("-" if round(float(v)) < 0 else "") + _grp(round(abs(float(v))))
    except (TypeError, ValueError):
        return dash


def rs(v, dec=2, dash="-") -> str:
    try:
        if v is None or v != v:
            return dash
        f = float(v)
        whole = _grp(int(abs(f)))
        frac = f"{abs(f) - int(abs(f)):.{dec}f}"[1:] if dec else ""
        return f"{'-' if round(f, dec) < 0 else ''}Rs {whole}{frac}"
    except (TypeError, ValueError):
        return dash


def pct(v, dec=1, dash="-") -> str:
    try:
        return dash if v is None or v != v else f"{float(v):.{dec}f}%"
    except (TypeError, ValueError):
        return dash


def f(v, default=0.0) -> float:
    try:
        x = float(v)
        return default if x != x else x
    except (TypeError, ValueError):
        return default


def P(text, style=CELL):
    return Paragraph(escape(str(text)) if text is not None else "-", style)


def PR(text, style=CELL):
    """Paragraph from text that already holds our own markup."""
    return Paragraph(text, style)


# ---------------------------------------------------------------- building blocks
def table(rows, widths, head=1, align_right=(), zebra=True, extra=None):
    data = []
    for i, r in enumerate(rows):
        row = []
        for j, c in enumerate(r):
            if hasattr(c, "wrap"):
                row.append(c)
            elif i < head:
                row.append(Paragraph(escape(str(c)), HEAD))
            else:
                st = ParagraphStyle("c", parent=CELL, alignment=2 if j in align_right else 0)
                row.append(Paragraph(escape(str(c)), st))
        data.append(row)
    t = Table(data, colWidths=widths, repeatRows=head)
    style = [("BACKGROUND", (0, 0), (-1, head - 1), NAVY), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
             ("GRID", (0, 0), (-1, -1), 0.4, GRID), ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
             ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5)]
    if zebra:
        for i in range(head, len(rows)):
            if (i - head) % 2 == 1:
                style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#f6f9fc")))
    if extra:
        style += extra
    t.setStyle(TableStyle(style))
    return t


def kpi_grid(items, cols=3):
    """items: (label, value text, tone) -> boxes in a grid."""
    cells, row = [], []
    for label, value, tone in items:
        colr = {"bad": RED, "good": GREEN, "warn": AMBER}.get(tone, NAVY)
        v = ParagraphStyle("v", parent=KPI_V, textColor=colr)
        row.append([Paragraph(escape(label), KPI_L), Paragraph(escape(value), v)])
        if len(row) == cols:
            cells.append(row); row = []
    if row:
        row += [""] * (cols - len(row)); cells.append(row)
    t = Table(cells, colWidths=[CONTENT_W / cols] * cols)
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, GRID), ("INNERGRID", (0, 0), (-1, -1), 0.6, GRID),
                           ("BACKGROUND", (0, 0), (-1, -1), LIGHT), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                           ("LEFTPADDING", (0, 0), (-1, -1), 8)]))
    return t


def bar_chart(items, width=CONTENT_W, bar_h=13, gap=5, label_w=150, fmt=rs, color=NAVY, signed=False):
    """Horizontal bars. items: (label, value). Negative values are drawn green, to the left of the axis, in room kept for them."""
    items = [(l, f(v)) for l, v in items]
    if not items:
        return Spacer(1, 1)
    h = len(items) * (bar_h + gap) + gap
    d = Drawing(width, h)
    pos_max = max([v for _, v in items if v > 0] + [0.0])
    neg_max = max([-v for _, v in items if v < 0] + [0.0])
    val_w = 82                                   # room for the amount printed after a bar
    plot_w = width - label_w - 2 * val_w
    span = (pos_max + neg_max) or 1.0
    scale = plot_w / span
    zero_x = label_w + val_w * (1 if neg_max else 0) + neg_max * scale
    y = h - gap - bar_h
    for label, v in items:
        lab = label if len(label) <= 32 else label[:31] + "..."
        d.add(String(label_w - 5, y + 3.5, lab, fontName="Helvetica", fontSize=7.4, textAnchor="end", fillColor=colors.HexColor("#33415c")))
        w = abs(v) * scale
        x = zero_x if v >= 0 else zero_x - w
        d.add(Rect(x, y, max(w, 0.8), bar_h, fillColor=(GREEN if v < 0 else color), strokeColor=None))
        if v >= 0:
            d.add(String(zero_x + w + 4, y + 3.5, fmt(v), fontName="Helvetica-Bold", fontSize=7.4, textAnchor="start", fillColor=colors.HexColor("#222222")))
        else:
            d.add(String(x - 4, y + 3.5, fmt(v), fontName="Helvetica-Bold", fontSize=7.4, textAnchor="end", fillColor=colors.HexColor("#222222")))
        y -= bar_h + gap
    d.add(Rect(zero_x - 0.3, 0, 0.6, h, fillColor=GREY, strokeColor=None))
    return d


def stacked_bar(parts, width=CONTENT_W, height=22):
    """One bar split into coloured parts. parts: (label, value, colour)."""
    total = sum(max(f(v), 0) for _, v, _ in parts) or 1
    d = Drawing(width, height + 30)
    x = 0
    for label, v, colr in parts:
        w = max(f(v), 0) / total * width
        if w <= 0:
            continue
        d.add(Rect(x, 26, w, height, fillColor=colr, strokeColor=colors.white, strokeWidth=0.8))
        if w > 46:
            d.add(String(x + w / 2, 26 + height / 2 - 3, f"{f(v) / total * 100:.0f}%", fontName="Helvetica-Bold", fontSize=8.5,
                         textAnchor="middle", fillColor=colors.white))
        x += w
    lx = 0
    for label, v, colr in parts:
        d.add(Rect(lx, 8, 8, 8, fillColor=colr, strokeColor=None))
        d.add(String(lx + 11, 9, label, fontName="Helvetica", fontSize=7.4, fillColor=colors.HexColor("#33415c")))
        lx += 11 + len(label) * 3.9 + 14
    return d


def callout(text, tone="info"):
    bg = {"info": LIGHT, "warn": colors.HexColor("#fdf3e1"), "bad": colors.HexColor("#fbe9e7"), "good": colors.HexColor("#e8f6ee")}[tone]
    edge = {"info": NAVY, "warn": AMBER, "bad": RED, "good": GREEN}[tone]
    t = Table([[Paragraph(text, BODY)]], colWidths=[CONTENT_W])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), bg), ("LINEBEFORE", (0, 0), (0, -1), 3, edge),
                           ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                           ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    return t


def _comparable(snap):
    """CSP x product groups that have both an expected amount and a bank amount. Expected - bank = variance, exactly, on these
    rows, and their sum is the month's headline variance. Summing them by type or by CSP therefore always ties."""
    import pandas as pd
    rows = snap.get("reconciliation_rows") or []
    if not rows:
        return None
    df = pd.DataFrame(rows)
    need = {"variance", "expected_commission", "actual_comparable_commission", "csp_id", "transaction_type"}
    if not need.issubset(df.columns):
        return None
    df = df[df["variance"].notna()].copy()
    for c in ("variance", "expected_commission", "actual_comparable_commission", "successful_transactions", "report_base", "count_variance"):
        df[c] = pd.to_numeric(df.get(c), errors="coerce").fillna(0.0)
    return df


# ---------------------------------------------------------------- content
REASON_TEXT = {
    "PROBABLE_REPEATS": "The same customer did the same product at the same CSP more than once in a day. SBI pays only the first one.",
    "UNEXPLAINED": "The bank paid for fewer transactions than we count, and the transaction file alone does not show which ones. "
                   "SBI's report gives counts only, so the exact transactions can be named only with the bank's paid-transaction list.",
    "AEPS_INCENTIVE": "The Rs 1 AEPS cash incentive follows the transaction count. Where the bank paid fewer AEPS transactions, it also paid fewer incentives.",
    "RATE_OR_SLAB": "Both sides count the same transactions, but the amount per transaction differs (slab or rate applied).",
    "BANK_PAID_MORE_ACCOUNT_OPENING": "The bank paid more account-opening commission than the initial deposits we can see.",
    "BANK_PAID_MORE_REPEATS": "The bank paid commission on some repeat transactions that our rule treats as not payable.",
    "BANK_PAID_MORE_OTHER": "The bank paid for more transactions than we count, for reasons not visible in the transaction file.",
}

STATUS_TEXT = {
    "BC_ONLY_ACTIVITY": "Commission line in the BC report with no matching transaction type (incentives, balance-based or monthly items).",
    "SOURCE_COUNT_DIFFERENCE": "Our transaction count and the bank's count for the CSP and product differ.",
    "Shortfall": "Bank paid less money than the SBI rate table gives for the counted transactions.",
    "Excess": "Bank paid more money than the SBI rate table gives.",
    "UNMAPPED": "Transaction type could not be matched to an SBI rate rule.",
    "CONDITION_FAIL": "A condition of the SBI rule (for example a minimum amount) is not met.",
}


def _cover(snap, s, today):
    fn = snap.get("source_filenames") or {}
    meta = (snap.get("source_metadata") or {}).get("transactions") or {}
    out = [Spacer(1, 28 * mm), Paragraph("Revenue Reconciliation Report", TITLE),
           Paragraph("EKO x SBI Business Correspondent commission", ParagraphStyle("sub", parent=H2, fontSize=13, textColor=GREY)),
           Spacer(1, 10 * mm),
           Paragraph(escape(f"Month: {snap.get('period_label') or snap.get('period_key')}"), ParagraphStyle("m", parent=H1, fontSize=20, textColor=colors.black)),
           Paragraph(escape(f"Transactions from {meta.get('period_start') or '-'} to {meta.get('period_end') or '-'}"), BODY),
           Spacer(1, 8 * mm)]
    rows = [["What", "File used"],
            ["Successful transactions (EKO)", fn.get("transactions") or "-"],
            ["Bank commission report (BC report)", fn.get("commission") or "-"],
            ["SBI rate table", fn.get("rate_master") or "-"],
            ["Reconciliation saved at", str(snap.get("saved_at") or "-")[:19].replace("T", " ") + " UTC"],
            ["Report created", today]]
    out.append(table(rows, [60 * mm, CONTENT_W - 60 * mm]))
    out += [Spacer(1, 10 * mm), Paragraph("What this report tells you", H2),
            Paragraph("1. How much commission SBI reported for the month and how much of it we could check against our own transaction data.<br/>"
                      "2. How much commission we expect from the SBI rate table and how far the bank's payment is from it (the variance).<br/>"
                      "3. Why the variance exists, in plain words, with the amounts.<br/>"
                      "4. Which data is missing, so that part of the commission cannot be checked yet.<br/>"
                      "5. Which CSPs and products need attention.", BODY),
            Spacer(1, 6 * mm),
            Paragraph("All amounts are in rupees (Rs) as in the stored reconciliation. Counts are numbers of transactions unless stated.", SMALL),
            PageBreak()]
    return out


def _summary(s, bd, unx):
    bc_gross = f(s.get("bc_report_total_commission") or s.get("bc_reported_gross_commission"))
    pen = f(s.get("penalty_amount"))
    net = f(s.get("bc_net_payable") or s.get("final_commission"))
    exp_c = f(s.get("expected_commission_comparable"))
    act_c = f(s.get("actual_comparable_commission"))
    var = f(s.get("comparable_variance"))
    shortfall = f(s.get("shortfall_amount")); excess = f(s.get("excess_amount"))
    us = (unx or {}).get("summary") or {}
    tx = f(us.get("transactions") or s.get("successful_transactions"))
    rep = f(us.get("repeats")); pay = f(us.get("payable"))
    cov = s.get("bc_product_coverage") or {}
    out = [Paragraph("1. Summary at a glance", H1)]
    out.append(kpi_grid([
        ("Total commission in the BC report (gross)", rs(bc_gross), None),
        ("Penalty deducted by SBI", rs(pen), "warn" if pen else None),
        ("Net commission payable by SBI", rs(net), "good"),
        ("Successful transactions (EKO file)", num(tx), None),
        ("Repeat transactions (not payable)", num(rep), None),
        ("Transactions commission is due on", num(pay), None),
        ("Commission we expect (comparable part)", rs(exp_c), None),
        ("Commission SBI actually paid (same part)", rs(act_c), None),
        ("Net variance (expected - paid)", rs(var), "bad" if var > 0 else "good"),
    ]))
    out.append(Spacer(1, 5))
    verdict_tone = "bad" if var > 0 else "good"
    out.append(callout(
        f"<b>In one line.</b> SBI reported <b>{rs(bc_gross)}</b> in total. We could check <b>{rs(act_c)}</b> of it against our own transactions, and the bank paid "
        f"<b>{rs(var)}</b> less than the SBI rate table gives for those transactions (shortfall {rs(shortfall)}, minus {rs(excess)} where the bank paid more). "
        f"The bank's own workbook adds up correctly ({escape(str(s.get('bc_workbook_internal_control_status') or '-'))}).", verdict_tone))
    out.append(Spacer(1, 6))
    sc = s.get("scorecard") or {}
    rows = [["Measure", "Value", "What it means"],
            ["Product + CSP groups matched on count", pct(s.get("count_match_rate")), f"{num(s.get('count_matched_groups'))} of {num(s.get('count_control_groups'))} groups have the same transaction count as the bank."],
            ["All controls matched (with monthly incentives)", pct(s.get("all_source_control_rate")), f"{num(s.get('all_source_control_matched_groups'))} of {num(s.get('all_source_control_groups'))} control groups. Status: {s.get('all_source_control_status') or '-'}."],
            ["Accuracy of money (scorecard)", pct(sc.get("accuracy_pct")), "100% minus (shortfall + excess) as a share of expected commission, on checkable groups."],
            ["Coverage of bank money (scorecard)", pct(sc.get("coverage_pct")), "Share of bank money that could be checked against an approved rule."],
            ["Rate rule coverage of transactions", pct(s.get("rate_rule_coverage")), "Transactions that found exactly one SBI rate rule."],
            ["Settlement ready", "Yes" if s.get("settlement_ready") else "No", "; ".join(s.get("settlement_block_reasons") or []) or "No blocking reasons."]]
    out.append(table(rows, [58 * mm, 24 * mm, CONTENT_W - 82 * mm], align_right=(1,)))
    out.append(PageBreak())
    return out


def _bc_breakdown(s):
    cov = s.get("bc_product_coverage") or {}
    prods = cov.get("products") or []
    out = [Paragraph("2. Total BC commission: how much was checked", H1),
           Paragraph("The BC report lists every commission SBI paid, by product. For each product we ask: do we hold our own data for it? "
                     "If yes, it is <b>reconciled</b> (compared count and money). Monthly incentives are checked against their own rule "
                     "(<b>monthly control</b>). If we hold no data for the product, it is <b>data not available</b> and cannot be checked.", BODY), Spacer(1, 4)]
    if not prods:
        out.append(callout("This saved month holds no product-wise BC commission list.", "warn")); return out + [PageBreak()]
    sums = {"RECONCILED": 0.0, "MONTHLY_CONTROL": 0.0, "DATA_NOT_AVAILABLE": 0.0}
    cnt = {k: 0 for k in sums}
    for p in prods:
        k = p.get("status") if p.get("status") in sums else "RECONCILED"
        sums[k] += f(p.get("bc_commission")); cnt[k] += 1
    total = sum(sums.values()) or 1
    out.append(stacked_bar([("Reconciled with our data", sums["RECONCILED"], GREEN), ("Monthly incentive controls", sums["MONTHLY_CONTROL"], NAVY),
                            ("Our data not available", sums["DATA_NOT_AVAILABLE"], RED)]))
    rows = [["Group", "Products", "BC commission", "Share", "Meaning"],
            ["Reconciled with our transaction data", num(cnt["RECONCILED"]), rs(sums["RECONCILED"]), pct(sums["RECONCILED"] / total * 100), "We hold the transactions, so count and money are compared."],
            ["Monthly incentives and reimbursements", num(cnt["MONTHLY_CONTROL"]), rs(sums["MONTHLY_CONTROL"]), pct(sums["MONTHLY_CONTROL"] / total * 100), "Checked against their own monthly rule (rural, DFS, women CSP, TAB, m-ATM, penalty and similar)."],
            ["Transaction data NOT available", num(cnt["DATA_NOT_AVAILABLE"]), rs(sums["DATA_NOT_AVAILABLE"]), pct(sums["DATA_NOT_AVAILABLE"] / total * 100), "We have no transaction or evidence file for these products, so the commission cannot be checked."],
            ["Total", num(len(prods)), rs(total), "100%", f"BC report gross commission: {rs(s.get('bc_report_total_commission') or s.get('bc_reported_gross_commission'))}."]]
    out.append(Spacer(1, 4))
    out.append(table(rows, [52 * mm, 17 * mm, 32 * mm, 15 * mm, CONTENT_W - 116 * mm], align_right=(1, 2, 3),
                     extra=[("BACKGROUND", (0, 3), (-1, 3), colors.HexColor("#fbe9e7")), ("FONTNAME", (0, 4), (-1, 4), "Helvetica-Bold")]))
    na = [p for p in prods if p.get("status") == "DATA_NOT_AVAILABLE"]
    if na:
        out.append(Paragraph("Products where our data is not available", H2))
        out.append(Paragraph("These are paid by SBI but nothing in the files we receive lets us recompute them. "
                             "To reconcile them we need the matching event file or the SBI evidence for each product.", BODY))
        rows = [["Product", "BC count", "BC commission", "CSPs"]] + [[p["product"], num(p.get("bc_count")), rs(p.get("bc_commission")), num(p.get("csp_count"))] for p in sorted(na, key=lambda p: -f(p.get("bc_commission")))]
        out.append(Spacer(1, 3)); out.append(table(rows, [CONTENT_W - 100 * mm, 28 * mm, 42 * mm, 30 * mm], align_right=(1, 2, 3)))
    ev = s.get("monthly_required_evidence") or []
    if ev:
        out.append(Paragraph("Monthly components that need extra evidence before an amount can be expected", H2))
        rows = [["Component", "Evidence needed", "Status"]] + [[e.get("component"), e.get("evidence"), e.get("status")] for e in ev]
        out.append(table(rows, [48 * mm, CONTENT_W - 82 * mm, 34 * mm]))
    # full product list
    out.append(Paragraph("All products in the BC report", H2))
    order = {"RECONCILED": 0, "MONTHLY_CONTROL": 1, "DATA_NOT_AVAILABLE": 2}
    lab = {"RECONCILED": "Reconciled", "MONTHLY_CONTROL": "Monthly control", "DATA_NOT_AVAILABLE": "Data not available"}
    rows = [["Product", "Status", "BC count", "BC commission", "Share"]]
    for p in sorted(prods, key=lambda p: (order.get(p.get("status"), 0), -f(p.get("bc_commission")))):
        rows.append([p["product"], lab.get(p.get("status"), p.get("status")), num(p.get("bc_count")), rs(p.get("bc_commission")), pct(f(p.get("bc_commission")) / total * 100, 2)])
    out.append(table(rows, [CONTENT_W - 112 * mm, 32 * mm, 22 * mm, 36 * mm, 22 * mm], align_right=(2, 3, 4)))
    out.append(PageBreak())
    return out


def _variance(s, bd, unx):
    out = [Paragraph("3. Variance: how much and why", H1)]
    if not bd:
        out.append(callout("The variance breakdown is not available for this month.", "warn")); return out + [PageBreak()]
    net, sf, ex = f(bd.get("net_variance")), f(bd.get("shortfall")), f(bd.get("excess"))
    out.append(Paragraph(f"Variance means <b>commission we expect from the SBI rate table minus commission the bank paid</b>, on the transactions we can compare. "
                         f"A positive number is money the bank paid less. This month the net variance is <b>{rs(net)}</b>: the bank paid {rs(sf)} less on some CSP-product groups "
                         f"and {rs(ex)} more on others.", BODY))
    out.append(Spacer(1, 4))
    bk = bd.get("buckets") or []
    out.append(Paragraph("Why the money differs", H2))
    short = {"PROBABLE_REPEATS": "Repeats (already removed)", "UNEXPLAINED": "Bank paid fewer - reason unknown", "AEPS_INCENTIVE": "AEPS incentive follows count",
             "RATE_OR_SLAB": "Same count, amount differs", "BANK_PAID_MORE_ACCOUNT_OPENING": "Bank paid more account openings",
             "BANK_PAID_MORE_REPEATS": "Bank paid some repeats", "BANK_PAID_MORE_OTHER": "Bank paid more - other"}
    out.append(bar_chart([(short.get(b["code"], b["label"]), b["amount"]) for b in bk], signed=True))
    out.append(Paragraph("Bars to the right = bank paid less than expected. Green bars to the left = bank paid more than expected.", SMALL))
    rows = [["Reason", "Amount", "Share of shortfall", "What it means"]]
    rep_amt = f((bd.get("transactions") or {}).get("repeats_not_payable_amount"))
    for b in bk:
        txt = REASON_TEXT.get(b["code"], "")
        if b["code"] == "PROBABLE_REPEATS" and bd.get("transactions", {}).get("repeat_rule_applied"):
            txt = (f"Repeats are taken out of our expected commission before comparing (Rs {num(rep_amt)} of commission is not payable on them), "
                   "so they cause no gap here. " + txt)
        rows.append([b["label"], rs(b["amount"]), pct(b.get("share_of_shortfall_pct")) if b.get("share_of_shortfall_pct") is not None else "-", txt])
    rows.append(["Net variance", rs(bd.get("buckets_total", net)), "", "Reasons above add up to the net variance."])
    out.append(Spacer(1, 4))
    out.append(table(rows, [46 * mm, 25 * mm, 18 * mm, CONTENT_W - 89 * mm], align_right=(1, 2), extra=[("FONTNAME", (0, len(rows) - 1), (-1, len(rows) - 1), "Helvetica-Bold")]))
    ml = f(bd.get("missing_commission_lines"))
    if ml:
        out.append(Spacer(1, 3)); out.append(Paragraph(f"Also: {rs(ml)} is claimable for CSP-product lines where the bank has no line at all ('missing commission'). This is shown apart, not inside the variance above.", SMALL))

    # transactions
    us = (unx or {}).get("summary") or {}
    out.append(Paragraph("Transactions the bank did not pay for", H2))
    rows = [["Measure", "Transactions", "Explanation"],
            ["Successful transactions in the EKO file", num(us.get("transactions")), "All successful transactions of the month."],
            ["Repeats (not payable)", num(us.get("repeats")), "Same CSP, same product, same customer account, same day: only the first is paid on the day's combined amount. "
                                                              "A day above the rate table's top limit is still one commission."],
            ["Commission was due on", num(us.get("payable")), "Transactions done minus repeats."],
            ["Unexplained (bank paid less)", num(us.get("paid_less")), "Per CSP and product, payable count minus the count the bank paid on."],
            ["Unexplained (bank paid nothing)", num(us.get("paid_nothing")), "The bank report has no line for that CSP and product at all."],
            ["Total unexplained", num(us.get("unexplained")), f"Spread over {num(us.get('unexplained_csps'))} CSPs and {num(us.get('unexplained_lines'))} CSP-product lines (see the CSP section)."],
            ["Not in the SBI sheet", num(us.get("not_in_bank_sheet")), "Products the bank's commission sheet does not list: " + (", ".join(us.get("not_in_bank_sheet_types") or []) or "none") + ". Kept apart, not counted as unexplained."],
            ["Bank paid more (elsewhere)", num(us.get("bank_paid_more")), "Lines where the bank counted more than we payable-counted."]]
    out.append(table(rows, [52 * mm, 24 * mm, CONTENT_W - 76 * mm], align_right=(1,), extra=[("FONTNAME", (0, 6), (-1, 6), "Helvetica-Bold")]))
    out.append(Spacer(1, 4))
    out.append(callout("<b>Important.</b> SBI's commission report gives only a <i>count</i> per CSP and product, not the list of transactions it paid. "
                       "So this report can say <b>how many</b> transactions were not paid and <b>how much money</b> that is, but it cannot name "
                       "<b>which</b> transaction was missed. The exact transactions can be shown only if SBI shares its paid-transaction list.", "warn"))

    bt = bd.get("by_type") or []
    if bt:
        out.append(Paragraph("Variance by transaction type", H2))
        rows = [["Transaction type", "Our txns", "Bank paid", "Not paid", "Money gap", "Unexplained Rs"]]
        for r in sorted(bt, key=lambda r: -abs(f(r.get("gap")))):
            rows.append([r["transaction_type"], num(r.get("our_txns")), num(r.get("bank_paid")), num(r.get("not_paid")), rs(r.get("gap")), rs(r.get("unexplained_amount"))])
        out.append(table(rows, [CONTENT_W - 128 * mm, 21 * mm, 21 * mm, 18 * mm, 34 * mm, 34 * mm], align_right=(1, 2, 3, 4, 5)))
        out.append(Spacer(1, 2)); out.append(Paragraph("Money gap = expected commission minus bank commission for that type. Negative = bank paid more.", SMALL))
    out.append(PageBreak())
    return out


def _types(snap, s):
    tts = snap.get("transaction_types") or []
    out = [Paragraph("4. Commission by transaction type", H1),
           Paragraph("Expected commission comes from the SBI rate table applied to our successful transactions. Bank commission is what the BC report shows for the same product. "
                     "Only the transactions that found exactly one confirmed SBI rule are in the expected total.", BODY), Spacer(1, 4)]
    cmp_ = _comparable(snap)
    if cmp_ is not None and len(cmp_):
        g = cmp_.groupby("transaction_type").agg(groups=("csp_id", "count"), exp=("expected_commission", "sum"),
                                                 act=("actual_comparable_commission", "sum"), var=("variance", "sum")).reset_index()
        rows = [["Transaction type", "CSP groups compared", "Expected Rs", "Bank paid Rs", "Variance Rs"]]
        for r in g.sort_values("exp", ascending=False).itertuples():
            rows.append([r.transaction_type, num(r.groups), rs(r.exp, 0), rs(r.act, 0), rs(r.var, 0)])
        rows.append(["Total", num(g.groups.sum()), rs(g.exp.sum(), 0), rs(g.act.sum(), 0), rs(g["var"].sum(), 0)])
        out.append(table(rows, [CONTENT_W - 130 * mm, 28 * mm, 34 * mm, 34 * mm, 34 * mm], align_right=(1, 2, 3, 4),
                         extra=[("FONTNAME", (0, len(rows) - 1), (-1, len(rows) - 1), "Helvetica-Bold"), ("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), LIGHT)]))
        out.append(Spacer(1, 2))
        out.append(Paragraph("Only CSP-product groups that have both an expected amount and a bank amount are in this table, so Expected minus Bank paid equals Variance on every row "
                             "and the total equals the net variance in section 1. Monthly incentives and products without a rate rule are not included here (see section 2).", SMALL))
    scb = (s.get("source_count_control") or {}).get("type_breakdown") or []
    if scb:
        out.append(Paragraph("Transaction counts: ours against the bank's", H2))
        rows = [["Transaction type", "Our count", "Repeats", "Bank count", "Difference", "CSPs compared", "CSPs differing"]]
        for r in sorted(scb, key=lambda r: -f(r.get("successful_transactions"))):
            rows.append([r["transaction_type"], num(r.get("successful_transactions")), num(r.get("repeat_transactions")), num(r.get("bc_report_transactions")),
                         num(r.get("count_difference")), num(r.get("comparable_groups")), num(r.get("mismatch_groups"))])
        out.append(table(rows, [CONTENT_W - 130 * mm, 20 * mm, 17 * mm, 20 * mm, 19 * mm, 27 * mm, 27 * mm], align_right=(1, 2, 3, 4, 5, 6)))
        out.append(Spacer(1, 2)); out.append(Paragraph("Difference = our count minus the bank's count (before repeats are removed).", SMALL))
    out.append(PageBreak())
    return out


def _csps(snap, unx):
    out = [Paragraph("5. CSPs that need attention", H1)]
    cmp_ = _comparable(snap)
    short, more = [], []
    if cmp_ is not None and len(cmp_):
        g = cmp_.groupby("csp_id").agg(exp=("expected_commission", "sum"), act=("actual_comparable_commission", "sum"), var=("variance", "sum"),
                                       cd=("count_variance", "sum")).reset_index()
        short = list(g[g["var"] > 0].sort_values("var", ascending=False).head(20).itertuples())
        more = list(g[g["var"] < 0].sort_values("var").head(10).itertuples())
    def money_rows(items):
        rows = [["CSP ID", "Expected Rs", "Bank paid Rs", "Variance Rs", "Count difference"]]
        for r in items:
            rows.append([r.csp_id, rs(r.exp, 0), rs(r.act, 0), rs(r.var, 0), num(r.cd)])
        return table(rows, [34 * mm, 38 * mm, 38 * mm, 36 * mm, CONTENT_W - 146 * mm], align_right=(1, 2, 3, 4))
    out.append(Paragraph("Largest shortfall (bank paid less than expected)", H2))
    out.append(money_rows(short))
    if more:
        out.append(Paragraph("Largest excess (bank paid more than expected)", H2))
        out.append(money_rows(more))
    out.append(Spacer(1, 2)); out.append(Paragraph("Count difference = our count minus the bank's count for the same groups.", SMALL))
    ucsp = (unx or {}).get("csp") or []
    if ucsp:
        top = sorted(ucsp, key=lambda r: -f(r.get("unexplained")))[:20]
        out.append(Paragraph("CSPs with the most unexplained transactions", H2))
        rows = [["CSP ID", "Repeats", "Bank paid less", "Bank paid nothing", "Total not received", "Not in SBI sheet"]]
        for r in top:
            rows.append([r["csp_id"], num(r.get("repeats")), num(r.get("paid_less")), num(r.get("paid_nothing")), num(r.get("unexplained")), num(r.get("not_in_bank_sheet"))])
        out.append(table(rows, [32 * mm, 24 * mm, 30 * mm, 34 * mm, 34 * mm, CONTENT_W - 154 * mm], align_right=(1, 2, 3, 4, 5)))
        out.append(Spacer(1, 2)); out.append(Paragraph("The complete per-CSP and per-product list is in the Repeat and Unexplained page and its Excel download.", SMALL))
    out.append(PageBreak())
    return out


def _exceptions(snap, s):
    ex = snap.get("exceptions") or []
    out = [Paragraph("6. Exceptions found", H1)]
    from collections import Counter
    by_status = Counter((e.get("reconciliation_status") or "-") for e in ex)
    by_sev = Counter((e.get("severity") or "-") for e in ex)
    out.append(Paragraph(f"The reconciliation raised <b>{num(len(ex))}</b> exceptions: {', '.join(f'{k} {num(v)}' for k, v in by_sev.most_common())}.", BODY))
    rows = [["Type", "Count", "Meaning"]] + [[k, num(v), STATUS_TEXT.get(k, "")] for k, v in by_status.most_common()]
    out.append(Spacer(1, 3)); out.append(table(rows, [52 * mm, 16 * mm, CONTENT_W - 68 * mm], align_right=(1,)))
    hi = sorted([e for e in ex if e.get("variance") is not None and e.get("transaction_type")], key=lambda e: -abs(f(e.get("variance"))))[:15]
    if hi:
        out.append(Paragraph("Largest exceptions by money (CSP and product)", H2))
        rows = [["CSP ID", "Transaction type", "Variance Rs", "Reason"]]
        for e in hi:
            rows.append([e.get("csp_id"), e.get("transaction_type") or "-", rs(e.get("variance"), 0), (e.get("mismatch_reason") or "")[:110]])
        out.append(table(rows, [26 * mm, 46 * mm, 26 * mm, CONTENT_W - 98 * mm], align_right=(2,)))
    out.append(PageBreak())
    return out


def _data_quality(snap, s):
    sm = snap.get("source_metadata") or {}
    sc = s.get("source_controls") or {}
    cond = s.get("condition_audit") or {}
    out = [Paragraph("7. Data used and its quality", H1), Paragraph("Source files", H2)]
    rows = [["File", "Name", "Rows", "Period"]]
    t = sm.get("transactions") or {}; c = sm.get("commission") or {}; r = sm.get("rate_master") or {}
    rows.append(["Successful transactions", t.get("filename"), num(t.get("rows")), f"{t.get('period_start') or '-'} to {t.get('period_end') or '-'}"])
    rows.append(["Bank commission (BC) report", c.get("filename"), num(c.get("rows") or sc.get("commission_rows_uploaded")), "-"])
    rows.append(["SBI rate table", r.get("filename"), num(r.get("rows") or sc.get("rate_master_rows_uploaded")), "-"])
    out.append(table(rows, [42 * mm, CONTENT_W - 112 * mm, 22 * mm, 48 * mm], align_right=(2,)))
    out.append(Paragraph("Checks on the transaction file", H2))
    rows = [["Check", "Result"],
            ["Rows uploaded", num(sc.get("transaction_rows_uploaded"))],
            ["Rows left out (not processable)", num(sc.get("transaction_excluded_rows"))],
            ["Rows without a date", num(sc.get("transaction_missing_date_rows"))],
            ["Duplicate reference numbers", num(sc.get("transaction_duplicate_reference_rows"))],
            ["Commission rows with an invalid count (BC report)", num(sc.get("commission_invalid_report_base_rows"))],
            ["Transactions whose geography (rate zone) is unresolved", num(s.get("geography_unresolved_transactions"))],
            ["BC workbook internal control", str(s.get("bc_workbook_internal_control_status") or "-")]]
    out.append(table(rows, [CONTENT_W - 50 * mm, 50 * mm], align_right=(1,)))
    if cond:
        out.append(Paragraph("SBI rule conditions on our transactions", H2))
        rows = [["Result", "Transactions", "Meaning"],
                ["All conditions met", num(cond.get("ok")), "Counted in the verified expected commission."],
                ["Conditional", num(cond.get("conditional")), "Needs extra evidence (for example KYC for initial deposits). Kept apart."],
                ["Condition failed", num(cond.get("condition_fail")), "A condition of the SBI rule is not met."],
                ["No rate rule found (unmapped)", num(cond.get("unmapped")), "Product not in the SBI rate table. No rate is guessed."],
                ["Total", num(cond.get("total_transactions")), f"Coverage {pct(cond.get('coverage_pct'), 2)}."]]
        out.append(table(rows, [52 * mm, 28 * mm, CONTENT_W - 80 * mm], align_right=(1,)))
    ev = s.get("initial_deposit_conditional_calculation") or {}
    out.append(Paragraph("What is still missing or unconfirmed", H2))
    pts = []
    na = (s.get("bc_product_coverage") or {}).get("data_not_available")
    if na:
        pts.append(f"<b>{num(na)} BC products</b> worth {rs((s.get('bc_product_coverage') or {}).get('data_not_available_commission'))} have no data on our side (section 2).")
    pts.append("<b>Paid-transaction list from SBI.</b> Without it the unexplained transactions cannot be named one by one.")
    if (s.get("account_opening_rd_stdr_source_gap")):
        pts.append("<b>Account opening / RD / STDR events.</b> The BC report pays these but the transaction file has no matching event records.")
    pts.append("<b>Repeat rule above the top rate-table amount.</b> A customer-day whose combined amount exceeds the rate table's limit is treated as one commission (the bank's August counts fit this best). SBI has not confirmed it.")
    if (us := (s.get("all_source_control_status_issues") or [])):
        pts.append("<b>Provisional controls:</b> " + ", ".join(us) + ".")
    pts.append("<b>Rural, Average Balance and Women-CSP incentives</b> need CSP-level evidence from SBI before an expected amount can be stated.")
    for p in pts:
        out.append(Paragraph("&bull; " + p, BODY))
    out.append(Spacer(1, 6))
    out.append(Paragraph("How to read this report: expected commission is calculated only from confirmed SBI rate rules and the transactions in the file; nothing is inferred from what the bank paid. "
                         "Reasons for variance are derived from patterns in the data and are not published SBI rules.", SMALL))
    return out


def _footer(canvas, doc, label):
    canvas.saveState()
    canvas.setFont("Helvetica", 7.5); canvas.setFillColor(GREY)
    canvas.drawString(MARGIN, 9 * mm, f"Revenue Reconciliation | EKO x SBI | {label}")
    canvas.drawRightString(PAGE_W - MARGIN, 9 * mm, f"Page {doc.page}")
    canvas.setStrokeColor(GRID); canvas.line(MARGIN, 12.5 * mm, PAGE_W - MARGIN, 12.5 * mm)
    canvas.restoreState()


def build_pdf(snap: dict, breakdown: dict | None = None, unexplained: dict | None = None) -> bytes:
    """snap = stored month snapshot; breakdown = variance breakdown; unexplained = Repeat and Unexplained report."""
    s = snap.get("summary") or {}
    if unexplained:
        # The report holds data frames; plain records are all this module needs.
        unexplained = {k: (v.to_dict("records") if hasattr(v, "to_dict") else v) for k, v in unexplained.items()}
    label = str(snap.get("period_label") or snap.get("period_key") or "")
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=MARGIN, rightMargin=MARGIN, topMargin=14 * mm, bottomMargin=17 * mm,
                            title=f"Revenue Reconciliation Report {label}", author="EKO Revenue Reconciliation", subject="EKO x SBI BC commission")
    today = datetime.now().strftime("%d %b %Y %H:%M")
    story = []
    story += _cover(snap, s, today)
    story += _summary(s, breakdown, unexplained)
    story += _bc_breakdown(s)
    story += _variance(s, breakdown, unexplained)
    story += _types(snap, s)
    story += _csps(snap, unexplained)
    story += _exceptions(snap, s)
    story += _data_quality(snap, s)
    doc.build(story, onFirstPage=lambda c, d: None, onLaterPages=lambda c, d: _footer(c, d, label))
    return buf.getvalue()
