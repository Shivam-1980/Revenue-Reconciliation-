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
from reportlab.platypus import (CondPageBreak, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle)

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

CHART_LABEL = {
    "UNEXPLAINED": "Bank paid fewer (reason unknown)", "AEPS_INCENTIVE": "AEPS incentive on lower count",
    "RATE_OR_SLAB": "Rate / slab difference", "BANK_PAID_MORE_ACCOUNT_OPENING": "Bank paid more: account opening",
    "BANK_PAID_MORE_REPEATS": "Bank paid more: repeats", "BANK_PAID_MORE_OTHER": "Bank paid more: other",
    "PROBABLE_REPEATS": "Repeat transactions",
}

STATUS_TEXT = {
    "BC_ONLY_ACTIVITY": "Commission line in the BC report with no matching transaction type (incentives, balance-based or monthly items).",
    "SOURCE_COUNT_DIFFERENCE": "Our transaction count and the bank's count for the CSP and product differ.",
    "Shortfall": "Bank paid less money than the SBI rate table gives for the counted transactions.",
    "Excess": "Bank paid more money than the SBI rate table gives.",
    "UNMAPPED": "Transaction type could not be matched to an SBI rate rule.",
    "CONDITION_FAIL": "A condition of the SBI rule (for example a minimum amount) is not met.",
}


BUCKET_SHORT = {
    "UNEXPLAINED": "Bank paid for fewer transactions than we count (reason not in the files)",
    "AEPS_INCENTIVE": "AEPS Rs 1 incentive follows the lower paid count",
    "RATE_OR_SLAB": "Same count, amount per transaction differs (slab or rate)",
    "BANK_PAID_MORE_ACCOUNT_OPENING": "Bank paid more account-opening commission than visible deposits",
    "BANK_PAID_MORE_REPEATS": "Bank paid commission on some repeat transactions",
    "BANK_PAID_MORE_OTHER": "Bank paid for more transactions than we count (other)",
    "PROBABLE_REPEATS": "Repeat transactions",
}

STATUS_TEXT = {
    "BC_ONLY_ACTIVITY": "BC commission line with no matching transaction type",
    "SOURCE_COUNT_DIFFERENCE": "Our count and the bank's count differ",
    "Shortfall": "Bank paid less than the SBI rate table gives",
    "Excess": "Bank paid more than the SBI rate table gives",
    "UNMAPPED": "Transaction type has no SBI rate rule",
    "CONDITION_FAIL": "A condition of the SBI rule is not met",
}


def _day(v):
    """2026-09-01 -> 01 Sep 2026 (falls back to the text as stored)."""
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").strftime("%d %b %Y")
    except (TypeError, ValueError):
        return str(v) if v else "-"


def _vs(var):
    """Plain words for the sign of a variance (expected minus paid)."""
    return "paid less than expected" if var > 0 else ("paid more than expected" if var < 0 else "matches expected")


def _header(snap, s, today):
    fn = snap.get("source_filenames") or {}
    meta = (snap.get("source_metadata") or {}).get("transactions") or {}
    label = snap.get("period_label") or snap.get("period_key") or "-"
    sub = ParagraphStyle("sub", parent=BODY, fontSize=9.5, textColor=GREY)
    out = [Paragraph("Revenue Reconciliation Report", TITLE),
           Paragraph(escape(f"EKO x SBI Business Correspondent commission  |  Month: {label}  |  "
                            f"Transactions {_day(meta.get('period_start'))} to {_day(meta.get('period_end'))}"), sub),
           Spacer(1, 2),
           Paragraph(escape(f"Files: {fn.get('transactions') or '-'}  |  {fn.get('commission') or '-'}  |  {fn.get('rate_master') or '-'}.   "
                            f"Reconciled {str(snap.get('saved_at') or '-')[:16].replace('T', ' ')} UTC.   Report created {today}."), SMALL),
           Spacer(1, 6)]
    return out


def _findings(s, bd, unx):
    """The few points a reader must take away, each built from the month's own figures."""
    us = (unx or {}).get("summary") or {}
    exp_c = f(s.get("expected_commission_comparable")); act_c = f(s.get("actual_comparable_commission"))
    var = f(s.get("comparable_variance"))
    pts = []
    if exp_c:
        pts.append(f"<b>Money.</b> On the part of the commission we can recompute, the SBI rate table gives <b>{rs(exp_c)}</b> and the bank paid <b>{rs(act_c)}</b>: "
                   f"net variance <b>{rs(var)}</b> ({_vs(var)}, {abs(var) / exp_c * 100:.1f}% of expected).")
    bk = [b for b in ((bd or {}).get("buckets") or []) if f(b.get("amount"))]
    sf = f((bd or {}).get("shortfall"))
    if bk and sf:
        top = max(bk, key=lambda b: f(b["amount"]))
        if f(top["amount"]) > 0:
            pts.append(f"<b>Main reason.</b> {escape(BUCKET_SHORT.get(top['code'], top['label']))}: <b>{rs(top['amount'])}</b>, "
                       f"{f(top['amount']) / sf * 100:.0f}% of the shortfall of {rs(sf)}.")
    pay = f(us.get("payable"))
    if pay:
        un = f(us.get("unexplained"))
        pts.append(f"<b>Transactions.</b> {num(us.get('transactions'))} successful, {num(us.get('repeats'))} repeats not payable, so commission was due on <b>{num(pay)}</b>. "
                   f"The bank did not pay for <b>{num(un)}</b> of them ({un / pay * 100:.1f}%), across {num(us.get('unexplained_csps'))} CSPs. "
                   f"Which exact transactions is known only from SBI's paid-transaction list.")
    cov = s.get("bc_product_coverage") or {}
    prods = cov.get("products") or []
    if prods:
        tot = sum(f(p.get("bc_commission")) for p in prods) or 1
        na = f(cov.get("data_not_available_commission"))
        if na:
            pts.append(f"<b>Not reconciled.</b> {rs(na)} ({na / tot * 100:.1f}%) of the BC commission is for {num(cov.get('data_not_available'))} products "
                       f"for which no transaction file or SBI monthly sheet is available, so it is reported but not verified.")
    apy = s.get("apy_control_summary") or {}
    if apy:
        diff = f(apy.get("difference_bank_minus_expected"))
        pts.append(f"<b>APY (paid quarterly).</b> {escape(str(s.get('apy_control_quarter') or ''))}: the enrolment sheet shows <b>{num(apy.get('achieved_total'))}</b> enrolments "
                   f"({rs(f(apy.get('expected_commission_total')))} at Rs 60), the bank paid for <b>{num(apy.get('bc_count_total'))}</b> ({rs(f(apy.get('bc_commission_total')))}) "
                   f"and took back {rs(abs(f(apy.get('recovery_total'))))}. Bank paid {rs(abs(diff))} {'less' if diff < 0 else 'more'} than the sheet implies; "
                   f"{num(apy.get('short_paid') or 0)} CSPs short, {num(apy.get('not_paid') or 0)} not paid. The sheet is our own count, so this is a question for SBI.")
    if s.get("all_source_control_groups"):
        why = "; ".join(s.get("settlement_block_reasons") or [])
        pts.append(f"<b>Controls.</b> {pct(s.get('all_source_control_rate'), 2)} of controls matched ({num(s.get('all_source_control_matched_groups'))} of "
                   f"{num(s.get('all_source_control_groups'))}). Settlement ready: <b>{'Yes' if s.get('settlement_ready') else 'No'}</b>"
                   + (f" ({escape(why)})." if why else "."))
    return pts


def _page1(s, bd, unx):
    bc_gross = f(s.get("bc_report_total_commission") or s.get("bc_reported_gross_commission"))
    pen = f(s.get("penalty_amount"))
    net = f(s.get("bc_net_payable") or s.get("final_commission"))
    exp_c = f(s.get("expected_commission_comparable")); act_c = f(s.get("actual_comparable_commission"))
    var = f(s.get("comparable_variance"))
    us = (unx or {}).get("summary") or {}
    out = [Paragraph("1. Summary", H1)]
    out.append(kpi_grid([
        ("BC commission reported by SBI (gross)", rs(bc_gross), None),
        ("Penalty deducted", rs(pen), "warn" if pen else None),
        ("Net commission payable", rs(net), "good"),
        ("Expected (checkable part)", rs(exp_c), None),
        ("Bank paid (same part)", rs(act_c), None),
        ("Net variance (expected - paid)", rs(var), "bad" if var > 0 else "good"),
    ]))
    out.append(Spacer(1, 6))
    out.append(CondPageBreak(45 * mm)); out.append(Paragraph("Key findings", H2))
    for p in _findings(s, bd, unx):
        out.append(Paragraph("&bull; " + p, BODY)); out.append(Spacer(1, 2))
    # transactions bridge
    if us:
        out.append(CondPageBreak(45 * mm)); out.append(Paragraph("From transactions done to transactions not paid", H2))
        rows = [["Step", "Transactions", "Note"],
                ["Successful transactions (EKO file)", num(us.get("transactions")), ""],
                ["less Repeats (not payable)", num(us.get("repeats")), "Same CSP, product, customer account and day: first one paid."],
                ["Commission due on", num(us.get("payable")), ""],
                ["Bank paid less (count short)", num(us.get("paid_less")), "Per CSP and product."],
                ["Bank paid nothing", num(us.get("paid_nothing")), "No bank line for that CSP and product."],
                ["Not received (total)", num(us.get("unexplained")), f"{num(us.get('unexplained_lines'))} CSP-product lines, {num(us.get('unexplained_csps'))} CSPs."]]
        extra = [("FONTNAME", (0, 3), (-1, 3), "Helvetica-Bold"), ("FONTNAME", (0, 6), (-1, 6), "Helvetica-Bold"),
                 ("BACKGROUND", (0, 6), (-1, 6), colors.HexColor("#fbe9e7"))]
        out.append(table(rows, [62 * mm, 26 * mm, CONTENT_W - 88 * mm], align_right=(1,), extra=extra))
        side = []
        if f(us.get("bank_paid_more")):
            side.append(f"Bank counted {num(us.get('bank_paid_more'))} more than payable on other lines (shown apart).")
        if f(us.get("not_in_bank_sheet")):
            side.append(f"{num(us.get('not_in_bank_sheet'))} transactions are of types the SBI sheet does not list ({', '.join(us.get('not_in_bank_sheet_types') or [])}); kept apart.")
        for t in side:
            out.append(Paragraph("&bull; " + escape(t), SMALL))
    out += _coverage(s)
    return out


def _coverage(s):
    out = []
    cov = s.get("bc_product_coverage") or {}
    prods = cov.get("products") or []
    if prods:
        out.append(Paragraph("How much of the BC commission was reconciled", H2))
        sums = {"RECONCILED": 0.0, "MONTHLY_CONTROL": 0.0, "DATA_NOT_AVAILABLE": 0.0}
        cnt = {k: 0 for k in sums}
        for p in prods:
            k = p.get("status") if p.get("status") in sums else "RECONCILED"
            sums[k] += f(p.get("bc_commission")); cnt[k] += 1
        total = sum(sums.values()) or 1
        done = sums["RECONCILED"] + sums["MONTHLY_CONTROL"]
        n_done = cnt["RECONCILED"] + cnt["MONTHLY_CONTROL"]
        out.append(stacked_bar([("Reconciled", done, GREEN), ("Not reconciled: our data not available", sums["DATA_NOT_AVAILABLE"], RED)]))
        sh = lambda v: pct(v / total * 100)
        rows = [["Group", "Products", "BC commission", "Share"],
                ["Reconciled", num(n_done), rs(done), sh(done)],
                ["   from the transaction file", num(cnt["RECONCILED"]), rs(sums["RECONCILED"]), sh(sums["RECONCILED"])],
                ["   from SBI's monthly sheets (incentives, reimbursements, penalty)", num(cnt["MONTHLY_CONTROL"]), rs(sums["MONTHLY_CONTROL"]), sh(sums["MONTHLY_CONTROL"])],
                ["Not reconciled: our data not available", num(cnt["DATA_NOT_AVAILABLE"]), rs(sums["DATA_NOT_AVAILABLE"]), sh(sums["DATA_NOT_AVAILABLE"])],
                ["Total (equals BC gross commission)", num(len(prods)), rs(total), "100%"]]
        out.append(table(rows, [CONTENT_W - 92 * mm, 20 * mm, 44 * mm, 28 * mm], align_right=(1, 2, 3),
                         extra=[("FONTNAME", (0, 1), (-1, 1), "Helvetica-Bold"), ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#e8f6ee")),
                                ("BACKGROUND", (0, 4), (-1, 4), colors.HexColor("#fbe9e7")), ("FONTNAME", (0, 5), (-1, 5), "Helvetica-Bold")]))
    return [KeepTogether(out)] if out else []


def _page2(snap, s, bd):
    out = [CondPageBreak(110 * mm), Paragraph("2. Variance: how much and why", H1)]
    if not bd:
        out.append(callout("The variance breakdown is not available for this month.", "warn")); return out
    net, sf, ex = f(bd.get("net_variance")), f(bd.get("shortfall")), f(bd.get("excess"))
    out.append(Paragraph(f"Variance = commission the SBI rate table gives minus commission the bank paid, on groups we can compare. Net <b>{rs(net)}</b> = "
                         f"shortfall <b>{rs(sf)}</b> (bank paid less) minus excess <b>{rs(ex)}</b> (bank paid more).", BODY))
    out.append(Spacer(1, 4))
    out.append(callout("SBI reports only a <i>count</i> per CSP and product, not the list of transactions it paid. Unpaid transactions can be counted and valued here, "
                       "but not named; that needs SBI's paid-transaction list.", "warn"))
    bk = [b for b in (bd.get("buckets") or []) if abs(f(b.get("amount"))) >= 0.005]
    if bk:
        out.append(Spacer(1, 3))
        out.append(bar_chart([(CHART_LABEL.get(b["code"], b["label"]), b["amount"]) for b in bk], signed=True, label_w=170))
        out.append(Paragraph("Right = bank paid less than expected. Green, left = bank paid more.", SMALL))
        rows = [["Reason", "Amount", "Share of shortfall"]]
        for b in bk:
            rows.append([BUCKET_SHORT.get(b["code"], b["label"]), rs(b["amount"]), pct(b.get("share_of_shortfall_pct"), 0) if b.get("share_of_shortfall_pct") is not None else "-"])
        rows.append(["Net variance", rs(bd.get("buckets_total", net)), ""])
        out.append(Spacer(1, 3))
        out.append(table(rows, [CONTENT_W - 62 * mm, 34 * mm, 28 * mm], align_right=(1, 2), extra=[("FONTNAME", (0, len(rows) - 1), (-1, len(rows) - 1), "Helvetica-Bold")]))
    tx = bd.get("transactions") or {}
    if tx.get("repeat_rule_applied") and f(tx.get("repeats_not_payable")):
        out.append(Spacer(1, 2))
        out.append(Paragraph(f"Repeats are taken out of the expected commission before comparing ({num(tx.get('repeats_not_payable'))} repeat transactions, "
                             f"{rs(tx.get('repeats_not_payable_amount'))} not payable), so they cause no gap. The repeat rule is not yet confirmed by SBI.", SMALL))
    ml = f(bd.get("missing_commission_lines"))
    if ml:
        out.append(Paragraph(f"Also {rs(ml)} is claimable on CSP-product lines the bank has no line for; shown apart, not in the variance.", SMALL))
    # by type
    bt = bd.get("by_type") or []
    out.append(CondPageBreak(45 * mm)); out.append(Paragraph("Variance by transaction type", H2))
    if bt:
        srt = sorted(bt, key=lambda r: -abs(f(r.get("gap"))))
        top, rest = srt[:10], srt[10:]
        rows = [["Transaction type", "Our txns", "Bank paid", "Not paid", "Money gap Rs"]]
        for r in top:
            rows.append([r["transaction_type"], num(r.get("our_txns")), num(r.get("bank_paid")), num(r.get("not_paid")), rs(r.get("gap"))])
        if rest:
            rows.append([f"Other {len(rest)} types", num(sum(f(r.get("our_txns")) for r in rest)), num(sum(f(r.get("bank_paid")) for r in rest)),
                         num(sum(f(r.get("not_paid")) for r in rest)), rs(sum(f(r.get("gap")) for r in rest))])
        rows.append(["Total", num(sum(f(r.get("our_txns")) for r in bt)), num(sum(f(r.get("bank_paid")) for r in bt)),
                     num(sum(f(r.get("not_paid")) for r in bt)), rs(sum(f(r.get("gap")) for r in bt))])
        out.append(table(rows, [CONTENT_W - 130 * mm, 24 * mm, 24 * mm, 24 * mm, 58 * mm], align_right=(1, 2, 3, 4),
                         extra=[("FONTNAME", (0, len(rows) - 1), (-1, len(rows) - 1), "Helvetica-Bold"), ("BACKGROUND", (0, len(rows) - 1), (-1, len(rows) - 1), LIGHT)]))
        out.append(Paragraph("Money gap = expected minus bank commission; negative = bank paid more. The total equals the net variance.", SMALL))
    else:
        cmp_ = _comparable(snap)
        if cmp_ is not None and len(cmp_):
            g = cmp_.groupby("transaction_type").agg(exp=("expected_commission", "sum"), act=("actual_comparable_commission", "sum"), var=("variance", "sum")).reset_index()
            rows = [["Transaction type", "Expected Rs", "Bank paid Rs", "Variance Rs"]]
            for r in g.sort_values("exp", ascending=False).head(10).itertuples():
                rows.append([r.transaction_type, rs(r.exp, 0), rs(r.act, 0), rs(r.var, 0)])
            out.append(table(rows, [CONTENT_W - 102 * mm, 34 * mm, 34 * mm, 34 * mm], align_right=(1, 2, 3)))
    return out


def _page3(snap, unx):
    out = [CondPageBreak(110 * mm), Paragraph("3. CSPs and exceptions that need attention", H1)]
    cmp_ = _comparable(snap)
    short, more = [], []
    if cmp_ is not None and len(cmp_):
        g = cmp_.groupby("csp_id").agg(exp=("expected_commission", "sum"), act=("actual_comparable_commission", "sum"), var=("variance", "sum")).reset_index()
        short = list(g[g["var"] > 0].sort_values("var", ascending=False).head(10).itertuples())
        more = list(g[g["var"] < 0].sort_values("var").head(5).itertuples())

    def money_rows(items):
        rows = [["CSP ID", "Expected Rs", "Bank paid Rs", "Variance Rs"]]
        for r in items:
            rows.append([r.csp_id, rs(r.exp, 0), rs(r.act, 0), rs(r.var, 0)])
        return table(rows, [CONTENT_W - 132 * mm, 44 * mm, 44 * mm, 44 * mm], align_right=(1, 2, 3))
    out.append(CondPageBreak(45 * mm)); out.append(Paragraph("Top 10 CSPs where the bank paid less than expected", H2))
    out.append(money_rows(short) if short else Paragraph("None.", BODY))
    if more:
        out.append(CondPageBreak(45 * mm)); out.append(Paragraph("Top 5 CSPs where the bank paid more than expected", H2))
        out.append(money_rows(more))
    ucsp = (unx or {}).get("csp") or []
    if ucsp:
        top = sorted(ucsp, key=lambda r: -f(r.get("unexplained")))[:10]
        out.append(CondPageBreak(45 * mm)); out.append(Paragraph("Top 10 CSPs by transactions not received", H2))
        rows = [["CSP ID", "Repeats", "Bank paid less", "Bank paid nothing", "Total not received"]]
        for r in top:
            rows.append([r["csp_id"], num(r.get("repeats")), num(r.get("paid_less")), num(r.get("paid_nothing")), num(r.get("unexplained"))])
        out.append(table(rows, [CONTENT_W - 148 * mm, 28 * mm, 30 * mm, 38 * mm, 52 * mm], align_right=(1, 2, 3, 4)))
        out.append(Paragraph("The complete per-CSP and per-product list is in the Repeat and Unexplained page and its Excel download.", SMALL))
    ex = snap.get("exceptions") or []
    if ex:
        from collections import Counter
        by_status = Counter((e.get("reconciliation_status") or "-") for e in ex)
        out.append(CondPageBreak(45 * mm)); out.append(Paragraph(f"Exceptions ({num(len(ex))} in total)", H2))
        rows = [["Type", "Count", "Meaning"]] + [[k, num(v), STATUS_TEXT.get(k, "")] for k, v in by_status.most_common(6)]
        out.append(table(rows, [46 * mm, 20 * mm, CONTENT_W - 66 * mm], align_right=(1,)))
        hi = sorted([e for e in ex if e.get("variance") is not None and e.get("transaction_type")], key=lambda e: -abs(f(e.get("variance"))))[:8]
        if hi:
            out.append(CondPageBreak(45 * mm)); out.append(Paragraph("Largest exceptions by money", H2))
            rows = [["CSP ID", "Transaction type", "Variance Rs", "Reason"]]
            for e in hi:
                rows.append([e.get("csp_id"), e.get("transaction_type") or "-", rs(e.get("variance"), 0), (e.get("mismatch_reason") or "")[:90]])
            out.append(table(rows, [24 * mm, 44 * mm, 28 * mm, CONTENT_W - 96 * mm], align_right=(2,)))
    return out


def _page4(snap, s):
    sm = snap.get("source_metadata") or {}
    sc = s.get("source_controls") or {}
    cond = s.get("condition_audit") or {}
    out = [CondPageBreak(110 * mm), Paragraph("4. Data gaps and data quality", H1)]
    prods = (s.get("bc_product_coverage") or {}).get("products") or []
    na = sorted([p for p in prods if p.get("status") == "DATA_NOT_AVAILABLE"], key=lambda p: -f(p.get("bc_commission")))
    if na:
        out.append(CondPageBreak(45 * mm)); out.append(Paragraph("Products paid by SBI that we cannot check (no data on our side)", H2))
        rows = [["Product", "BC count", "BC commission", "CSPs"]]
        for p in na[:10]:
            rows.append([p["product"], num(p.get("bc_count")), rs(p.get("bc_commission")), num(p.get("csp_count"))])
        if len(na) > 10:
            rest = na[10:]
            rows.append([f"Other {len(rest)} products", num(sum(f(p.get("bc_count")) for p in rest)), rs(sum(f(p.get("bc_commission")) for p in rest)), ""])
        out.append(table(rows, [CONTENT_W - 100 * mm, 28 * mm, 42 * mm, 30 * mm], align_right=(1, 2, 3)))
    out.append(CondPageBreak(45 * mm)); out.append(Paragraph("What is still open", H2))
    pts = []
    pts.append("<b>SBI paid-transaction list.</b> Without it the unpaid transactions cannot be named one by one.")
    pts.append("<b>Repeat rule.</b> A customer-day above the rate table's top limit is treated as one commission; SBI has not confirmed it.")
    if s.get("account_opening_rd_stdr_source_gap"):
        pts.append("<b>Account opening / RD / STDR events.</b> The BC report pays these but the transaction file has no matching events.")
    if s.get("all_source_control_status_issues"):
        pts.append("<b>Provisional controls:</b> " + escape(", ".join(s["all_source_control_status_issues"])) + ".")
    for p in pts:
        out.append(Paragraph("&bull; " + p, BODY))
    out.append(CondPageBreak(45 * mm)); out.append(Paragraph("Source files and checks", H2))
    t = sm.get("transactions") or {}; c = sm.get("commission") or {}; r = sm.get("rate_master") or {}
    rows = [["Item", "Value"],
            ["Transaction file", f"{t.get('filename') or '-'}  ({num(t.get('rows'))} rows)"],
            ["BC commission file", f"{c.get('filename') or '-'}  ({num(c.get('rows') or sc.get('commission_rows_uploaded'))} rows)"],
            ["SBI rate table", f"{r.get('filename') or '-'}"],
            ["Transaction rows left out / without date / duplicate reference",
             f"{num(sc.get('transaction_excluded_rows'))} / {num(sc.get('transaction_missing_date_rows'))} / {num(sc.get('transaction_duplicate_reference_rows'))}"],
            ["Transactions with unresolved geography", num(s.get("geography_unresolved_transactions"))],
            ["BC workbook internal control", str(s.get("bc_workbook_internal_control_status") or "-")]]
    if cond:
        rows.append(["Rate rule coverage of transactions", f"{pct(cond.get('coverage_pct'), 2)}  (all conditions met {num(cond.get('ok'))}, "
                                                           f"conditional {num(cond.get('conditional'))}, failed {num(cond.get('condition_fail'))}, no rule {num(cond.get('unmapped'))})"])
    out.append(table(rows, [70 * mm, CONTENT_W - 70 * mm]))
    out.append(Spacer(1, 6))
    out.append(Paragraph("Expected commission is calculated only from confirmed SBI rate rules and the transactions in the file; nothing is inferred from what the bank paid. "
                         "Reasons for variance are derived from patterns in the data and are not published SBI rules. All amounts are in rupees.", SMALL))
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
    story += _header(snap, s, today)
    story += _page1(s, breakdown, unexplained)
    story += _page2(snap, s, breakdown)
    story += _page3(snap, unexplained)
    story += _page4(snap, s)
    doc.build(story, onFirstPage=lambda c, d: _footer(c, d, label), onLaterPages=lambda c, d: _footer(c, d, label))
    return buf.getvalue()
