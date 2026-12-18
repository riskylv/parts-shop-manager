"""Business numbers, sales insights, the owner's PDF report and the accountant's Excel export."""
import io, math, datetime as dt
from collections import defaultdict
from core import PARTS_SQL, PARTS_BULK, decorate, fnum, get_settings

LINES = " FROM sale_lines l JOIN sales s ON s.id=l.sale_id JOIN parts p ON p.id=l.part_id WHERE s.voided=0 "
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def month_start(d):
    return d.replace(day=1)


def add_months(d, n):
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    return dt.date(y, m + 1, 1)


def returns_totals(c, start, end):
    """Refunds given in a period. Goods put back on the shelf give their cost back too; faulty goods do not."""
    t = c.execute("SELECT COALESCE(SUM(l.qty*l.price),0) refunds, COALESCE(SUM(l.qty*l.price*l.vat/(1+l.vat)),0) vat,"
                  " COALESCE(SUM(CASE WHEN l.restock=1 THEN l.qty*l.cost ELSE 0 END),0) cost_back,"
                  " COALESCE(SUM(CASE WHEN l.restock=0 THEN l.qty*l.cost ELSE 0 END),0) faulty_cost,"
                  " COUNT(DISTINCT r.id) n, COALESCE(SUM(l.qty),0) units"
                  " FROM return_lines l JOIN returns r ON r.id=l.return_id WHERE r.ts>=? AND r.ts<?", (start, end)).fetchone()
    return dict(t)


def kpis(c, start, end):
    """Sales are what customers paid (VAT included). Profit is worked out before VAT, after refunds."""
    r = c.execute("SELECT COALESCE(SUM(l.qty*l.price),0) sales, COALESCE(SUM(l.qty*l.cost),0) cogs,"
                  " COALESCE(SUM(l.qty*l.price*l.vat/(1+l.vat)),0) vat,"
                  " COALESCE(SUM(CASE WHEN l.full_price>l.price THEN l.qty*(l.full_price-l.price) ELSE 0 END),0) discounts,"
                  " COUNT(DISTINCT s.id) n_sales, COALESCE(SUM(l.qty),0) units,"
                  " COALESCE(SUM(CASE WHEN l.flag<>'OK' THEN 1 ELSE 0 END),0) below" + LINES + "AND s.ts>=? AND s.ts<?",
                  (start, end)).fetchone()
    k = dict(r)
    rt = returns_totals(c, start, end)
    k["refunds"], k["n_returns"], k["faulty_cost"] = rt["refunds"], rt["n"], rt["faulty_cost"]
    k["gross_sales"] = k["sales"]
    k["sales"] -= rt["refunds"]
    k["vat"] -= rt["vat"]
    k["cogs"] -= rt["cost_back"]
    k["sales_ex"] = k["sales"] - k["vat"]
    k["expenses"] = c.execute("SELECT COALESCE(SUM(amount/(1+vat)),0) FROM expenses WHERE date>=? AND date<?", (start, end)).fetchone()[0]
    k["gross"] = k["sales_ex"] - k["cogs"]
    k["margin"] = k["gross"] / k["sales_ex"] if k["sales_ex"] > 0 else 0
    k["net"] = k["gross"] - k["expenses"]
    return k


def health(k, st, days_frac=1.0):
    """Plain-language verdict for a month. days_frac scales the targets when the month is still running."""
    pt, stg = fnum(st["profit_target"]) * days_frac, fnum(st["sales_target"]) * days_frac
    if k["sales"] == 0:
        return "none", "No sales recorded yet"
    if k["net"] < 0:
        return "bad", "Running at a loss"
    if k["net"] >= pt and k["sales"] >= stg:
        return "good", "Healthy – on target"
    if k["net"] >= pt:
        return "good", "Healthy – profit on target"
    return "warn", "Profitable, but below target"


def month_series(c, today, n=12):
    out = []
    first = add_months(month_start(today), -(n - 1))
    for i in range(n):
        s = add_months(first, i)
        e = add_months(s, 1)
        k = kpis(c, s.isoformat(), e.isoformat())
        k["label"] = f"{MONTHS[s.month - 1]} {str(s.year)[2:]}"
        k["start"] = s.isoformat()
        out.append(k)
    return out


def top_sellers(c, start, end, limit=10):
    return [dict(r) for r in c.execute(
        "SELECT p.part_number, p.name, p.brand, SUM(l.qty) qty, SUM(l.qty*l.price) value, SUM(l.qty*(l.price/(1+l.vat)-l.cost)) profit" + LINES +
        "AND s.ts>=? AND s.ts<? GROUP BY p.id ORDER BY qty DESC, value DESC LIMIT ?", (start, end, limit))]


def by_user(c, start, end):
    return [dict(r) for r in c.execute(
        "SELECT u.name, COUNT(DISTINCT s.id) n_sales, SUM(l.qty*l.price) value,"
        " SUM(CASE WHEN l.full_price>l.price THEN l.qty*(l.full_price-l.price) ELSE 0 END) discounts,"
        " SUM(CASE WHEN l.flag<>'OK' THEN 1 ELSE 0 END) below"
        " FROM sale_lines l JOIN sales s ON s.id=l.sale_id JOIN users u ON u.id=s.user_id"
        " WHERE s.voided=0 AND s.ts>=? AND s.ts<? GROUP BY u.id ORDER BY value DESC", (start, end))]


def by_payment(c, start, end):
    """Money taken per payment method, with refunds paid out the same way taken off (this is what should be in the till)."""
    rows = {x["payment"]: dict(x, refunds=0.0) for x in c.execute(
        "SELECT s.payment, COUNT(DISTINCT s.id) n_sales, SUM(l.qty*l.price) value FROM sale_lines l JOIN sales s ON s.id=l.sale_id"
        " WHERE s.voided=0 AND s.ts>=? AND s.ts<? GROUP BY s.payment", (start, end))}
    for x in c.execute("SELECT r.refund_method m, SUM(l.qty*l.price) v FROM return_lines l JOIN returns r ON r.id=l.return_id"
                       " WHERE r.ts>=? AND r.ts<? GROUP BY r.refund_method", (start, end)):
        row = rows.setdefault(x["m"], dict(payment=x["m"], n_sales=0, value=0.0, refunds=0.0))
        row["refunds"] = x["v"]
        row["value"] -= x["v"]
    return sorted(rows.values(), key=lambda x: -x["value"])


def expenses_by_cat(c, start, end):
    return [dict(r) for r in c.execute(
        "SELECT category, SUM(amount) amount FROM expenses WHERE date>=? AND date<? GROUP BY category ORDER BY amount DESC", (start, end))]


def below_lines(c, start, end, limit=200):
    return [dict(r) for r in c.execute(
        "SELECT s.id sale_id, s.ts, u.name seller, p.part_number, p.name, p.brand, l.qty, l.price, l.full_price, l.cost, l.flag, s.reason,"
        " a.name approver FROM sale_lines l JOIN sales s ON s.id=l.sale_id JOIN parts p ON p.id=l.part_id JOIN users u ON u.id=s.user_id"
        " LEFT JOIN users a ON a.id=s.approved_by WHERE s.voided=0 AND l.flag<>'OK' AND s.ts>=? AND s.ts<? ORDER BY s.ts DESC LIMIT ?",
        (start, end, limit))]


def all_parts(c, st):
    return [decorate(x, st) for x in c.execute(PARTS_BULK + " WHERE p.active=1 ORDER BY p.part_number, p.brand")]


def stock_summary(c, st, sample=60):
    """Totals for the whole shop in one pass, plus some of the low / out / recount parts to name on screen."""
    t = c.execute("SELECT COUNT(*) n, COALESCE(SUM(tracked=0),0) uncounted,"
                  " COALESCE(SUM(CASE WHEN tracked=1 AND stock>0 THEN stock*cost ELSE 0 END),0) value_cost,"
                  " COALESCE(SUM(CASE WHEN tracked=1 AND stock>0 THEN stock*price ELSE 0 END),0) value_sell,"
                  " COALESCE(SUM(tracked=1 AND stock=0),0) n_out, COALESCE(SUM(tracked=1 AND stock<0),0) n_recount,"
                  f" COALESCE(SUM(tracked=1 AND stock>0 AND stock<=reorder_level),0) n_low FROM ({PARTS_BULK} WHERE p.active=1)").fetchone()
    s = dict(t, out=[], low=[], recount=[])
    if sample and (s["n_out"] or s["n_low"] or s["n_recount"]):
        for x in c.execute(f"SELECT * FROM ({PARTS_BULK} WHERE p.active=1 AND p.tracked=1) WHERE stock<=reorder_level ORDER BY stock, name LIMIT {int(sample) * 3}"):
            p = decorate(x, st)
            s["recount" if p["stock"] < 0 else "out" if p["stock"] == 0 else "low"].append(p)
    return s


def heatmap(c, today, months=12, limit=15):
    first = add_months(month_start(today), -(months - 1))
    cols = [add_months(first, i) for i in range(months)]
    data = defaultdict(lambda: defaultdict(int))
    for r in c.execute("SELECT p.part_number pn, p.name name, substr(s.ts,1,7) ym, SUM(l.qty) qty" + LINES +
                       "AND s.ts>=? GROUP BY p.part_number, p.name, ym", (first.isoformat(),)):
        data[(r["pn"], r["name"])][r["ym"]] += r["qty"]
    ranked = sorted(data.items(), key=lambda kv: -sum(kv[1].values()))[:limit]
    peak = max([max(v.values()) for _, v in ranked], default=0)
    rows = []
    for (pn, name), v in ranked:
        cells = [v.get(d.strftime("%Y-%m"), 0) for d in cols]
        rows.append({"part_number": pn, "name": name, "cells": cells, "total": sum(cells)})
    return {"cols": [f"{MONTHS[d.month - 1]} {str(d.year)[2:]}" for d in cols], "rows": rows, "peak": peak}


def category_mix(c, start, end):
    return [dict(r) for r in c.execute(
        "SELECT CASE WHEN p.category='' THEN 'Uncategorised' ELSE p.category END category, SUM(l.qty) qty, SUM(l.qty*l.price) value,"
        " SUM(l.qty*(l.price/(1+l.vat)-l.cost)) profit" + LINES + "AND s.ts>=? AND s.ts<? GROUP BY 1 ORDER BY value DESC", (start, end))]


def reorder_recs(c, st, today, limit=200):
    """Order suggestions from how fast each part has been selling over the last 8 weeks."""
    cover = fnum(st["cover_weeks"], 4)
    since = (today - dt.timedelta(days=56)).isoformat()
    sold = {x["part_id"]: x for x in c.execute(
        "SELECT l.part_id, SUM(l.qty) qty FROM sale_lines l JOIN sales s ON s.id=l.sale_id"
        " WHERE s.voided=0 AND s.ts>=? GROUP BY l.part_id", (since,))}
    out = []
    # only parts that sold lately, or that are at or below their reorder level, can need ordering
    rows = c.execute(f"SELECT * FROM ({PARTS_BULK} WHERE p.active=1) WHERE (tracked=1 AND stock<=reorder_level) OR id IN"
                     " (SELECT l.part_id FROM sale_lines l JOIN sales s ON s.id=l.sale_id WHERE s.voided=0 AND s.ts>=?)", (since,)).fetchall()
    first_ever = {}
    ids = [x["id"] for x in rows if x["id"] in sold]
    for i in range(0, len(ids), 800):
        chunk = ids[i:i + 800]
        for x in c.execute(f"SELECT l.part_id, MIN(s.ts) first FROM sale_lines l JOIN sales s ON s.id=l.sale_id WHERE s.voided=0 AND l.part_id IN ({','.join('?' * len(chunk))}) GROUP BY l.part_id", chunk):
            first_ever[x["part_id"]] = x["first"]
    for row in rows:
        p = decorate(row, st)
        s = sold.get(p["id"])
        rate = 0.0
        if s:
            first = dt.date.fromisoformat((first_ever.get(p["id"]) or since)[:10])
            weeks = min(8.0, max(1.0, ((today - first).days + 1) / 7))
            rate = s["qty"] / weeks
        stock = max(p["stock"], 0)
        if not p["tracked"]:
            if rate > 0:
                out.append({**p, "rate": rate, "cover": None, "suggest": None, "urgency": 1,
                            "why": f"Selling about {rate:.1f} a week but stock has never been counted. Count it first."})
            continue
        want = math.ceil(rate * cover) if rate > 0 else p["reorder_level"] * 2
        need = want - stock - p["on_order"]
        weeks_left = stock / rate if rate > 0 else None
        if need <= 0 or (rate == 0 and stock > p["reorder_level"]):
            continue
        if rate > 0:
            left = "none left" if stock == 0 else f"{weeks_left:.1f} weeks of stock left"
            why = f"Selling about {rate:.1f} a week, {left}" + (f", {p['on_order']} already on order" if p["on_order"] else "") + \
                  f". Order {need} to cover {cover:g} weeks."
            urgency = 3 if stock == 0 else 2 if weeks_left < 1 else 1
        else:
            why = f"At or below the reorder level ({p['reorder_level']}) with no recent sales. Top up only if you still want to stock it."
            urgency = 0
        out.append({**p, "rate": rate, "cover": weeks_left, "suggest": need, "urgency": urgency, "why": why})
    out.sort(key=lambda x: (-x["urgency"], -(x["rate"])))
    return out[:limit]


def slow_movers(c, st, today, days=60, limit=100):
    """Counted stock that has not sold lately, biggest money tied up first."""
    since = (today - dt.timedelta(days=days)).isoformat()
    rows = c.execute(f"SELECT * FROM ({PARTS_BULK} WHERE p.active=1 AND p.tracked=1) WHERE stock>0 AND id NOT IN"
                     " (SELECT l.part_id FROM sale_lines l JOIN sales s ON s.id=l.sale_id WHERE s.voided=0 AND s.ts>=?)"
                     f" ORDER BY stock*cost DESC LIMIT {int(limit)}", (since,)).fetchall()
    out = []
    for row in rows:
        p = decorate(row, st)
        last = c.execute("SELECT MAX(s.ts) FROM sale_lines l JOIN sales s ON s.id=l.sale_id WHERE s.voided=0 AND l.part_id=?", (p["id"],)).fetchone()[0]
        out.append({**p, "last_sold": (last or "")[:10], "tied_up": p["stock"] * p["cost"]})
    return out


def trends(c, today):
    a = (today - dt.timedelta(days=28)).isoformat()
    b = (today - dt.timedelta(days=56)).isoformat()
    now = {(r["pn"], r["name"]): r["qty"] for r in c.execute(
        "SELECT p.part_number pn, p.name name, SUM(l.qty) qty" + LINES + "AND s.ts>=? GROUP BY 1,2", (a,))}
    prev = {(r["pn"], r["name"]): r["qty"] for r in c.execute(
        "SELECT p.part_number pn, p.name name, SUM(l.qty) qty" + LINES + "AND s.ts>=? AND s.ts<? GROUP BY 1,2", (b, a))}
    rows = [{"part_number": k[0], "name": k[1], "now": now.get(k, 0), "prev": prev.get(k, 0),
             "change": now.get(k, 0) - prev.get(k, 0)} for k in set(now) | set(prev)]
    rising = sorted([r for r in rows if r["change"] >= 2], key=lambda r: -r["change"])[:8]
    falling = sorted([r for r in rows if r["change"] <= -2], key=lambda r: r["change"])[:8]
    return rising, falling


def brand_pref(c, today, days=180):
    since = (today - dt.timedelta(days=days)).isoformat()
    data = defaultdict(dict)
    for r in c.execute("SELECT p.part_number pn, p.name name, p.brand brand, SUM(l.qty) qty" + LINES + "AND s.ts>=? GROUP BY 1,2,3", (since,)):
        data[(r["pn"], r["name"])][r["brand"] or "(no brand)"] = r["qty"]
    out = []
    for (pn, name), b in data.items():
        tot = sum(b.values())
        if len(b) < 2 or tot < 4:
            continue
        ranked = sorted(b.items(), key=lambda kv: -kv[1])
        out.append({"part_number": pn, "name": name, "total": tot,
                    "brands": [{"brand": k, "qty": v, "share": v / tot} for k, v in ranked]})
    out.sort(key=lambda r: -r["total"])
    return out[:12]


def seasonality(c, today):
    """Needs most of a year of sales before it says anything."""
    span = c.execute("SELECT COUNT(DISTINCT substr(ts,1,7)) FROM sales WHERE voided=0").fetchone()[0]
    if span < 10:
        return {"ready": False, "months": span}
    # average per calendar month, so a month that appears in two different years is not counted double
    years = defaultdict(int)
    for r in c.execute("SELECT DISTINCT substr(ts,1,7) ym FROM sales WHERE voided=0"):
        years[int(r["ym"][5:7])] += 1
    data = defaultdict(lambda: defaultdict(float))
    for r in c.execute("SELECT p.part_number pn, p.name name, CAST(substr(s.ts,6,2) AS INTEGER) m, SUM(l.qty) qty" + LINES + "GROUP BY 1,2,3"):
        data[(r["pn"], r["name"])][r["m"]] += r["qty"] / max(years.get(r["m"], 1), 1)
    peaks = []
    nxt = add_months(month_start(today), 1).month
    coming = []
    for (pn, name), mm in data.items():
        tot = sum(mm.values())
        if tot < 12:
            continue
        avg = tot / 12
        hot = [m for m in range(1, 13) if mm.get(m, 0) >= 1.4 * avg and mm.get(m, 0) >= 3]
        if hot:
            peaks.append({"part_number": pn, "name": name, "months": ", ".join(MONTHS[m - 1] for m in hot), "total": tot})
        if nxt in hot:
            coming.append({"part_number": pn, "name": name, "qty": round(mm[nxt]), "avg": avg})
    peaks.sort(key=lambda r: -r["total"])
    coming.sort(key=lambda r: -r["qty"])
    return {"ready": True, "months": span, "peaks": peaks[:15], "coming": coming[:10], "next_month": MONTHS[nxt - 1]}


def missed(c, today, days=90):
    since = (today - dt.timedelta(days=days)).isoformat()
    parts = [dict(r) for r in c.execute(
        "SELECT p.id, p.part_number, p.name, p.brand, COUNT(*) n, MAX(m.ts) last FROM misses m JOIN parts p ON p.id=m.part_id"
        " WHERE m.ts>=? GROUP BY p.id ORDER BY n DESC LIMIT 15", (since,))]
    searches = [dict(r) for r in c.execute(
        "SELECT UPPER(query) query, COUNT(*) n, MAX(ts) last FROM misses WHERE part_id IS NULL AND query<>'' AND ts>=?"
        " GROUP BY 1 ORDER BY n DESC LIMIT 15", (since,))]
    return parts, searches


# ----------------------------------------------------------------------------------------------------------------
def R(v):
    return f"R {v:,.2f}"


def build_pdf(c, start, end, password, user_name):
    """Owner report as a PDF that needs the password to open (AES-256)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
    from pypdf import PdfReader, PdfWriter

    st = get_settings(c)
    today = dt.date.today()
    k = kpis(c, start, end)
    d0, d1 = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    months = max((d1 - d0).days / 30.4, 0.03)
    _, verdict = health(k, st, months)
    teal = colors.HexColor("#0086B3")
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], textColor=teal, fontSize=20, spaceAfter=2)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], textColor=teal, fontSize=13, spaceBefore=12, spaceAfter=5)
    body = ParagraphStyle("b", parent=ss["Normal"], fontSize=9.5, leading=13)
    small = ParagraphStyle("s", parent=body, fontSize=8, textColor=colors.grey)

    def tbl(data, widths=None, right_from=1):
        t = Table(data, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("FONT", (0, 0), (-1, -1), "Helvetica", 8.5), ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8.5),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F0EDE4")), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D9D9D9")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F7F7F7")]),
            ("ALIGN", (right_from, 0), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
        return t

    from xml.sax.saxutils import escape
    P = lambda t: Paragraph(escape(str(t)), body)      # typed text is shown as text, never read as layout commands
    el = [Paragraph(f"{st['shop_name']} – Owner Report", h1),
          Paragraph(f"Period: {d0.strftime('%d %b %Y')} to {(d1 - dt.timedelta(days=1)).strftime('%d %b %Y')} &nbsp;|&nbsp; "
                    f"Created {dt.datetime.now().strftime('%d %b %Y %H:%M')} by {user_name}", small),
          Paragraph("Business health", h2),
          Paragraph(f"<b>{verdict}</b> (targets scaled to the length of this period)", body), Spacer(1, 4)]
    st_t, pt_t = fnum(st["sales_target"]) * months, fnum(st["profit_target"]) * months
    el.append(tbl([["Measure", "Value", "Target", "Reached"],
                   ["Sales (money in)", R(k["sales"]), R(st_t), f"{k['sales'] / st_t:.0%}" if st_t else "-"],
                   ["Refunds given (already taken off sales)", R(k["refunds"]), "", ""],
                   ["VAT included in sales", R(k["vat"]), "", ""],
                   ["Sales before VAT", R(k["sales_ex"]), "", ""],
                   ["Cost of parts sold", R(k["cogs"]), "", ""],
                   ["Gross profit", R(k["gross"]), "", ""],
                   ["Gross margin", f"{k['margin']:.1%}", f"{fnum(st['target_margin']):.0%}", ""],
                   ["Expenses", R(k["expenses"]), "", ""],
                   ["NET PROFIT", R(k["net"]), R(pt_t), f"{k['net'] / pt_t:.0%}" if pt_t else "-"],
                   ["Discounts given", R(k["discounts"]), "", ""],
                   ["Number of sales", str(k["n_sales"]), "", ""],
                   ["Number of returns", str(k["n_returns"]), "", ""],
                   ["Cost of faulty goods returned", R(k["faulty_cost"]), "", ""],
                   ["Lines sold below the allowed price", str(k["below"]), "", ""]], [70 * mm, 35 * mm, 35 * mm, 25 * mm]))

    el.append(Paragraph("Last 12 months", h2))
    ms = month_series(c, today)
    el.append(tbl([["Month", "Sales", "Gross profit", "Expenses", "Net profit", "Discounts"]] +
                  [[m["label"], R(m["sales"]), R(m["gross"]), R(m["expenses"]), R(m["net"]), R(m["discounts"])] for m in ms],
                  [25 * mm, 30 * mm, 30 * mm, 30 * mm, 30 * mm, 28 * mm]))

    el.append(Paragraph("Best sellers in this period", h2))
    ts = top_sellers(c, start, end, 15)
    el.append(tbl([["Part number", "Part name", "Brand", "Qty", "Sales", "Profit"]] +
                  [[t["part_number"], P(t["name"]), t["brand"], str(t["qty"]), R(t["value"]), R(t["profit"])] for t in ts],
                  [30 * mm, 55 * mm, 25 * mm, 13 * mm, 26 * mm, 26 * mm], 3) if ts else P("No sales in this period."))

    el.append(Paragraph("Sales and discounts by staff member", h2))
    bu = by_user(c, start, end)
    el.append(tbl([["Staff", "Sales", "Value", "Discounts given", "Lines below allowed price"]] +
                  [[u["name"], str(u["n_sales"]), R(u["value"]), R(u["discounts"]), str(u["below"])] for u in bu],
                  [45 * mm, 20 * mm, 35 * mm, 35 * mm, 40 * mm]) if bu else P("No sales in this period."))
    bp = by_payment(c, start, end)
    if bp:
        el.append(Spacer(1, 6))
        el.append(tbl([["Payment method", "Sales", "Value"]] + [[b["payment"], str(b["n_sales"]), R(b["value"])] for b in bp],
                      [45 * mm, 20 * mm, 35 * mm]))

    bl = below_lines(c, start, end, 40)
    el.append(Paragraph("Sales below the allowed price", h2))
    el.append(tbl([["Date", "Staff", "Part", "Qty", "Charged", "Full price", "Flag", "Reason / approved by"]] +
                  [[b["ts"][:10], b["seller"], P(f"{b['part_number']} {b['brand']}"), str(b["qty"]), R(b["price"]), R(b["full_price"]),
                    b["flag"].title(), P((b["reason"] or "") + (f" (approved: {b['approver']})" if b["approver"] else ""))] for b in bl],
                  [19 * mm, 22 * mm, 34 * mm, 9 * mm, 21 * mm, 21 * mm, 22 * mm, 37 * mm], 3) if bl else P("None. Every sale was at or above the allowed price."))

    el.append(Paragraph("Expenses by category", h2))
    ec = expenses_by_cat(c, start, end)
    el.append(tbl([["Category", "Amount"]] + [[e["category"], R(e["amount"])] for e in ec] + [["Total", R(k["expenses"])]],
                  [70 * mm, 35 * mm]) if ec else P("No expenses recorded in this period."))

    el.append(PageBreak())
    ssum = stock_summary(c, st)
    el.append(Paragraph("Stock right now", h2))
    el.append(tbl([["Measure", "Value"],
                   ["Stock value at cost (counted parts)", R(ssum["value_cost"])],
                   ["Stock value at selling price", R(ssum["value_sell"])],
                   ["Parts low on stock", str(ssum["n_low"])], ["Parts out of stock", str(ssum["n_out"])],
                   ["Parts never counted", str(ssum["uncounted"])], ["Parts needing a recount (system below zero)", str(ssum["n_recount"])]],
                  [90 * mm, 40 * mm]))
    recs = [r for r in reorder_recs(c, st, today) if r["suggest"]][:20]
    el.append(Paragraph("Order suggestions", h2))
    el.append(tbl([["Part", "Name", "In stock", "On order", "Order", "Why"]] +
                  [[P(f"{r['part_number']} {r['brand']}"), P(r["name"]), str(r["stock"]), str(r["on_order"]), str(r["suggest"]), P(r["why"])] for r in recs],
                  [34 * mm, 36 * mm, 15 * mm, 15 * mm, 13 * mm, 67 * mm], 2) if recs else P("Nothing needs ordering right now."))
    slow = slow_movers(c, st, today)[:15]
    el.append(Paragraph("Slow stock (no sales in 60 days)", h2))
    el.append(tbl([["Part", "Name", "In stock", "Last sold", "Money tied up"]] +
                  [[P(f"{r['part_number']} {r['brand']}"), P(r["name"]), str(r["stock"]), r["last_sold"] or "never", R(r["tied_up"])] for r in slow],
                  [40 * mm, 60 * mm, 18 * mm, 25 * mm, 32 * mm], 2) if slow else P("No slow stock."))
    if fnum(st.get("demo", 0)):
        el.append(Spacer(1, 10))
        el.append(Paragraph("Note: the app still contains SAMPLE data, so these figures are not real.", small))

    raw = io.BytesIO()
    SimpleDocTemplate(raw, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm, bottomMargin=14 * mm,
                      title=f"{st['shop_name']} owner report", author=st["shop_name"], creator="Shop system by Elvin Varghese").build(el)
    raw.seek(0)
    w = PdfWriter()
    for page in PdfReader(raw).pages:
        w.add_page(page)
    w.encrypt(user_password=password, owner_password=password, algorithm="AES-256")
    out = io.BytesIO()
    w.write(out)
    return out.getvalue()


def build_xlsx(c, start, end):
    """The accountant pack: one workbook with everything needed to do the books and the VAT for a period.
    Totals are live Excel formulas (so the accountant can trace them) with the values stored as well (so they also
    show in phone and email previews)."""
    import xlsxwriter
    from core import vat_info, net_cost, PAYMENTS, APP_VERSION
    st = get_settings(c)
    reg, rate, cost_incl = vat_info(st)
    d0, d1 = dt.date.fromisoformat(start), dt.date.fromisoformat(end) - dt.timedelta(days=1)
    period = f"{d0.strftime('%d %b %Y')} to {d1.strftime('%d %b %Y')}"
    shop = st["shop_name"]
    out = io.BytesIO()
    # strings_to_formulas off: text typed into the app is always written as text, never as a formula
    wb = xlsxwriter.Workbook(out, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False, "strings_to_numbers": False})
    wb.set_properties({"title": f"{shop} accountant pack {period}", "author": shop, "comments": f"Created by the shop system v{APP_VERSION}"})
    NAVY, GREEN, GREY = "#0B2A52", "#1F9D48", "#F1F4F7"
    F = lambda **k: wb.add_format({"font_name": "Arial", "font_size": 10, **k})
    f_title = F(bold=True, font_size=16, font_color=NAVY)
    f_sub = F(font_color="#5D6B82")
    f_head = F(bold=True, font_color="#FFFFFF", bg_color=NAVY, border=1, border_color="#FFFFFF", text_wrap=True, valign="vcenter", align="center")
    f_text, f_wrap = F(), F(text_wrap=True, valign="top")
    f_money, f_int = F(num_format="#,##0.00;[Red]-#,##0.00"), F(num_format="#,##0")
    f_date, f_pct = F(num_format="dd mmm yyyy", align="left"), F(num_format="0.0%")
    f_tot_l = F(bold=True, top=1, bg_color=GREY)
    f_tot_m = F(bold=True, top=1, bg_color=GREY, num_format="#,##0.00;[Red]-#,##0.00")
    f_tot_i = F(bold=True, top=1, bg_color=GREY, num_format="#,##0")
    f_sec = F(bold=True, font_size=11, font_color="#FFFFFF", bg_color=NAVY)
    f_lab, f_lab_b = F(), F(bold=True)
    f_val, f_val_b = F(num_format="#,##0.00;[Red]-#,##0.00"), F(bold=True, num_format="#,##0.00;[Red]-#,##0.00", top=1)
    f_key = F(bold=True, num_format="#,##0.00;[Red]-#,##0.00", top=1, bottom=6, bg_color="#E7F4EC")
    f_note = F(italic=True, font_color="#5D6B82", text_wrap=True, valign="top", indent=1)
    f_flag = F(font_color="#8A5300", bg_color="#FFF1D1", text_wrap=True, valign="top")
    FMT = {"t": f_text, "m": f_money, "i": f_int, "d": f_date, "p": f_pct, "w": f_wrap}
    col = xlsxwriter.utility.xl_col_to_name
    made = {}

    def as_date(v):
        try:
            return dt.datetime.strptime(str(v)[:10], "%Y-%m-%d")
        except (TypeError, ValueError):
            return None

    def sheet(name, heading, blurb, headers, kinds, rows, totals=(), widths=None, tab=NAVY):
        """Writes one listing sheet and returns {column index: cell address of its total}."""
        ws = wb.add_worksheet(name)
        made[name] = ws
        ws.set_tab_color(tab)
        ws.hide_gridlines(2)
        ws.write(0, 0, heading, f_title)
        ws.write(1, 0, f"{shop}   |   {period}   |   {blurb}", f_sub)
        ws.set_row(3, 30)
        for i, h in enumerate(headers):
            ws.write(3, i, h, f_head)
        sums = [0.0] * len(headers)
        longest = [len(h) for h in headers]
        for n, row in enumerate(rows):
            for i, v in enumerate(row):
                k = kinds[i]
                if k == "d":
                    d = as_date(v)
                    if d:
                        ws.write_datetime(4 + n, i, d, f_date)
                    else:
                        ws.write_string(4 + n, i, str(v or ""), f_text)
                elif k in ("m", "i", "p"):
                    num = float(v or 0)
                    ws.write_number(4 + n, i, num, FMT[k])
                    sums[i] += num
                else:
                    text = "" if v is None else str(v)
                    ws.write_string(4 + n, i, text, f_text)
                    longest[i] = max(longest[i], min(len(text), 46))
        last = 3 + len(rows)
        tot_row = last + 1 if rows else 4
        cells = {}
        ws.write(tot_row, 0, "TOTAL" if rows else "Nothing recorded in this period", f_tot_l)
        for i in range(1, len(headers)):
            if i in totals:
                rng = f"{col(i)}5:{col(i)}{last + 1}"
                fm = f_tot_i if kinds[i] == "i" else f_tot_m
                if rows:
                    ws.write_formula(tot_row, i, f"=SUM({rng})", fm, round(sums[i], 2))
                else:
                    ws.write_number(tot_row, i, 0, fm)
                cells[i] = f"'{name}'!${col(i)}${tot_row + 1}"
            else:
                ws.write_blank(tot_row, i, None, f_tot_l)
        for i in range(len(headers)):
            w = (widths or {}).get(i) or {"m": 14, "i": 9, "d": 13, "p": 9}.get(kinds[i]) or max(10, longest[i] + 2)
            ws.set_column(i, i, w)
        if rows:
            ws.autofilter(3, 0, last, len(headers) - 1)
        ws.freeze_panes(4, 1 if len(headers) > 6 else 0)
        ws.set_landscape()
        ws.set_paper(9)
        ws.fit_to_pages(1, 0)
        ws.repeat_rows(3)
        ws.set_footer(f"&L{shop}: {name}, {period}&RPage &P of &N")
        cells["rows"] = len(rows)
        return cells

    # the Summary comes first in the workbook but is filled in last, once the totals it points to exist
    summ = wb.add_worksheet("Summary")
    made["Summary"] = summ

    # ---- month by month
    months, m = [], month_start(d0)
    end_d = dt.date.fromisoformat(end)
    while m < end_d:
        a, b = max(m, d0), min(add_months(m, 1), end_d)
        k = kpis(c, a.isoformat(), b.isoformat())
        bought = c.execute("SELECT COALESCE(SUM((l.qty_received-l.qty_returned)*l.unit_cost),0) FROM order_lines l JOIN orders o ON o.id=l.order_id"
                           " WHERE l.qty_received>0 AND o.received_date>=? AND o.received_date<?", (a.isoformat(), b.isoformat())).fetchone()[0]
        b_ex = bought / (1 + rate) if cost_incl else bought
        months.append((f"{MONTHS[m.month - 1]} {m.year}" + ("" if (a, b) == (m, add_months(m, 1)) else " (part)"), k["gross_sales"], k["refunds"], k["sales"], k["vat"],
                       k["sales_ex"], k["cogs"], k["gross"], k["expenses"], k["net"], b_ex, b_ex * rate if reg else 0))
        m = add_months(m, 1)
    sheet("Monthly", "Month by month", "Profit is worked out before VAT",
          ["Month", "Sales incl. VAT", "Refunds", "Net sales incl. VAT", "VAT on sales", "Sales excl. VAT", "Cost of sales", "Gross profit",
           "Expenses excl. VAT", "Net profit", "Stock bought excl. VAT", "VAT on stock bought"],
          "tmmmmmmmmmmm", months, totals=range(1, 12), widths={0: 18}, tab=GREEN)

    # ---- daily takings (for checking the bank and the till)
    days = defaultdict(lambda: defaultdict(float))
    for x in c.execute("SELECT substr(s.ts,1,10) d, s.payment p, SUM(l.qty*l.price) v FROM sale_lines l JOIN sales s ON s.id=l.sale_id"
                       " WHERE s.voided=0 AND s.ts>=? AND s.ts<? GROUP BY 1,2", (start, end)):
        days[x["d"]]["s:" + x["p"]] += x["v"]
    for x in c.execute("SELECT substr(r.ts,1,10) d, r.refund_method p, SUM(l.qty*l.price) v FROM return_lines l JOIN returns r ON r.id=l.return_id"
                       " WHERE r.ts>=? AND r.ts<? GROUP BY 1,2", (start, end)):
        days[x["d"]]["r:" + x["p"]] += x["v"]
    drows = []
    for d in sorted(days):
        v = days[d]
        sales_ = [v.get("s:" + p, 0) for p in PAYMENTS]
        refs = [v.get("r:" + p, 0) for p in PAYMENTS]
        drows.append([d] + sales_ + [sum(sales_)] + refs + [sum(refs), sales_[0] - refs[0], sum(sales_) - sum(refs)])
    n_pay = len(PAYMENTS)
    t_daily = sheet("Daily takings", "Daily takings", "Compare with the bank statement and the till count",
                    ["Date"] + [f"{p} sales" for p in PAYMENTS] + ["Total sales"] + [f"{p} refunds" for p in PAYMENTS] + ["Total refunds", "Net cash in till", "Net takings"],
                    "d" + "m" * (2 * n_pay + 4), drows, totals=range(1, 2 * n_pay + 5), tab=GREEN)

    # ---- sales
    srows = [(x["ts"], x["ts"][11:16], f"S{x['id']:06d}", x["customer"] or "", x["payment"], x["seller"], x["excl"], x["vat"], x["incl"], x["cost"], x["excl"] - x["cost"], x["below"] or "")
             for x in c.execute("SELECT s.id, s.ts, s.customer, s.payment, u.name seller, SUM(l.qty*l.price) incl, SUM(l.qty*l.price*l.vat/(1+l.vat)) vat,"
                                " SUM(l.qty*l.price/(1+l.vat)) excl, SUM(l.qty*l.cost) cost,"
                                " MAX(CASE WHEN l.flag='BELOW COST' THEN 'Sold below cost' WHEN l.flag='BELOW TARGET' THEN 'Extra discount' END) below"
                                " FROM sales s JOIN sale_lines l ON l.sale_id=s.id JOIN users u ON u.id=s.user_id"
                                " WHERE s.voided=0 AND s.ts>=? AND s.ts<? GROUP BY s.id ORDER BY s.ts, s.id", (start, end))]
    t_sales = sheet("Sales", "Sales (one row per slip)", "Each slip is a tax invoice" if reg else "The shop is not registered for VAT",
                    ["Date", "Time", "Slip / invoice no.", "Customer", "Paid by", "Sold by", "Amount excl. VAT", "VAT", "Amount incl. VAT", "Cost of goods", "Gross profit", "Note"],
                    "dtttttmmmmmt", srows, totals=(6, 7, 8, 9, 10))
    lrows = [(x["ts"], f"S{x['sid']:06d}", x["part_number"], x["name"], x["brand"], x["category"], x["qty"], x["price"], x["qty"] * x["price"] / (1 + x["vat"]),
              x["qty"] * x["price"] * x["vat"] / (1 + x["vat"]), x["qty"] * x["price"], x["cost"], x["qty"] * x["cost"],
              x["qty"] * (x["price"] / (1 + x["vat"]) - x["cost"]), max(x["full_price"] - x["price"], 0) * x["qty"])
             for x in c.execute("SELECT s.id sid, s.ts, p.part_number, p.name, p.brand, p.category, l.qty, l.price, l.full_price, l.cost, l.vat"
                                " FROM sale_lines l JOIN sales s ON s.id=l.sale_id JOIN parts p ON p.id=l.part_id"
                                " WHERE s.voided=0 AND s.ts>=? AND s.ts<? ORDER BY s.ts, l.id", (start, end))]
    sheet("Sales lines", "Sales lines (one row per item sold)", "The detail behind the Sales sheet",
          ["Date", "Slip no.", "Part number", "Part name", "Brand", "Category", "Qty", "Price each incl. VAT", "Total excl. VAT", "VAT", "Total incl. VAT",
           "Cost each", "Cost total", "Gross profit", "Discount given"], "dtttttimmmmmmmm", lrows, totals=(6, 8, 9, 10, 12, 13, 14))

    # ---- credit notes
    crows = [(x["ts"], f"R{x['rid']:06d}", f"S{x['sale_id']:06d}", x["part_number"], x["name"], x["brand"], x["qty"], x["qty"] * x["price"] / (1 + x["vat"]),
              x["qty"] * x["price"] * x["vat"] / (1 + x["vat"]), x["qty"] * x["price"], x["refund_method"], "Yes" if x["restock"] else "No, faulty",
              x["qty"] * x["cost"] if x["restock"] else 0, 0 if x["restock"] else x["qty"] * x["cost"], x["reason"], x["who"])
             for x in c.execute("SELECT r.id rid, r.ts, r.sale_id, r.refund_method, r.reason, u.name who, p.part_number, p.name, p.brand, l.qty, l.price, l.vat, l.cost, l.restock"
                                " FROM return_lines l JOIN returns r ON r.id=l.return_id JOIN parts p ON p.id=l.part_id JOIN users u ON u.id=r.user_id"
                                " WHERE r.ts>=? AND r.ts<? ORDER BY r.ts, l.id", (start, end))]
    t_cred = sheet("Credit notes", "Credit notes (customer returns)", "Refunds given, already taken off the sales totals on the Summary",
                   ["Date", "Credit note no.", "Original slip", "Part number", "Part name", "Brand", "Qty", "Refund excl. VAT", "VAT", "Refund incl. VAT", "Refunded by",
                    "Back in stock", "Cost returned to stock", "Cost of faulty goods", "Reason", "Handled by"], "dtttttimmmttmmtt", crows, totals=(6, 7, 8, 9, 12, 13))

    # ---- purchases
    ex = (lambda v: v / (1 + rate)) if cost_incl else (lambda v: v)
    prows = [(x["received_date"], x["supplier"], x["sup_vat"] or "", x["invoice_no"] or "", f"#{x['id']}", x["order_date"], x["units"], ex(x["v"]), ex(x["v"]) * rate, ex(x["v"]) * (1 + rate))
             for x in c.execute("SELECT o.id, o.received_date, o.order_date, o.invoice_no, sp.name supplier, sp.vat_number sup_vat, SUM(l.qty_received-l.qty_returned) units, SUM((l.qty_received-l.qty_returned)*l.unit_cost) v"
                                " FROM orders o JOIN order_lines l ON l.order_id=o.id JOIN suppliers sp ON sp.id=o.supplier_id"
                                " WHERE l.qty_received>0 AND o.received_date>=? AND o.received_date<? GROUP BY o.id ORDER BY o.received_date, o.id", (start, end))]
    t_pur = sheet("Purchases", "Stock purchases (one row per delivery)", "VAT worked out from the cost prices captured; check against the supplier's invoice",
                  ["Date received", "Supplier", "Supplier VAT no.", "Supplier invoice no.", "Order no.", "Date ordered", "Items", "Amount excl. VAT", "VAT", "Amount incl. VAT"],
                  "dttttdimmm", prows, totals=(6, 7, 8, 9))
    plrows = [(x["received_date"], x["supplier"], x["invoice_no"] or "", f"#{x['id']}", x["part_number"], x["name"], x["brand"], x["qty_received"], ex(x["unit_cost"]),
               x["qty_received"] * ex(x["unit_cost"]), x["qty_received"] * ex(x["unit_cost"]) * rate, x["qty_received"] * ex(x["unit_cost"]) * (1 + rate))
              for x in c.execute("SELECT o.id, o.received_date, o.invoice_no, sp.name supplier, p.part_number, p.name, p.brand, (l.qty_received-l.qty_returned) qty_received, l.qty_returned, l.unit_cost"
                                 " FROM order_lines l JOIN orders o ON o.id=l.order_id JOIN parts p ON p.id=l.part_id JOIN suppliers sp ON sp.id=o.supplier_id"
                                 " WHERE l.qty_received>0 AND o.received_date>=? AND o.received_date<? ORDER BY o.received_date, o.id, l.id", (start, end))]
    sheet("Purchase lines", "Stock purchases (one row per part)", "The detail behind the Purchases sheet",
          ["Date received", "Supplier", "Supplier invoice no.", "Order no.", "Part number", "Part name", "Brand", "Qty", "Cost each excl. VAT", "Total excl. VAT", "VAT", "Total incl. VAT"],
          "dttttttimmmm", plrows, totals=(7, 9, 10, 11))

    # ---- expenses
    erows = [(x["date"], x["category"], x["description"] or "", x["ref"] or "", x["paid_by"] or "", x["amount"] / (1 + x["vat"]), x["amount"] * x["vat"] / (1 + x["vat"]), x["amount"],
              "Yes" if x["vat"] else "No")
             for x in c.execute("SELECT * FROM expenses WHERE date>=? AND date<? ORDER BY date, id", (start, end))]
    t_exp = sheet("Expenses", "Expenses", "VAT is only split out where the owner marked the slip as showing VAT",
                  ["Date", "Category", "Description", "Receipt / reference", "Paid by", "Amount excl. VAT", "VAT", "Amount paid", "VAT shown on slip"],
                  "dttttmmmt", erows, totals=(5, 6, 7))
    cats = sorted({r[1] for r in erows})
    ws = wb.add_worksheet("Expenses by category")
    made["Expenses by category"] = ws
    ws.set_tab_color(NAVY)
    ws.hide_gridlines(2)
    ws.write(0, 0, "Expenses by category", f_title)
    ws.write(1, 0, f"{shop}   |   {period}", f_sub)
    for i, h in enumerate(["Category", "Number of entries", "Amount excl. VAT", "VAT", "Amount paid"]):
        ws.write(3, i, h, f_head)
    ws.set_row(3, 30)
    last_e = 4 + len(erows)
    for n, cat in enumerate(cats):
        mine = [r for r in erows if r[1] == cat]
        ws.write_string(4 + n, 0, cat, f_text)
        ws.write_formula(4 + n, 1, f"=COUNTIF(Expenses!$B$5:$B${last_e},$A{5 + n})", f_int, len(mine))
        for j, src in ((2, "F"), (3, "G"), (4, "H")):
            ws.write_formula(4 + n, j, f"=SUMIF(Expenses!$B$5:$B${last_e},$A{5 + n},Expenses!${src}$5:${src}${last_e})", f_money, round(sum(r[j + 3] for r in mine), 2))
    tr = 4 + len(cats)
    ws.write(tr, 0, "TOTAL" if cats else "Nothing recorded in this period", f_tot_l)
    for j in range(1, 5):
        if cats:
            ws.write_formula(tr, j, f"=SUM({col(j)}5:{col(j)}{tr})", f_tot_i if j == 1 else f_tot_m, len(erows) if j == 1 else round(sum(r[j + 3] for r in erows), 2))
        else:
            ws.write_number(tr, j, 0, f_tot_m)
    ws.set_column(0, 0, 30)
    ws.set_column(1, 4, 16)
    ws.set_paper(9)
    ws.fit_to_pages(1, 0)

    # ---- stock
    stock_rows, recount = [], 0
    for x in c.execute("SELECT p.part_number, p.name, p.brand, p.category, p.cost, SUM(m.qty) qty FROM parts p JOIN stock_moves m ON m.part_id=p.id AND m.ts<?"
                       " WHERE p.tracked=1 GROUP BY p.id HAVING SUM(m.qty)<>0 ORDER BY p.part_number, p.brand", (end,)):
        cn = net_cost(x["cost"], st)
        if x["qty"] < 0:
            recount += 1
        stock_rows.append((x["part_number"], x["name"], x["brand"], x["category"], x["qty"], cn, max(x["qty"], 0) * cn, "" if x["qty"] > 0 else "Below zero: needs a recount"))
    t_stock = sheet("Stock on hand", f"Stock on hand at {d1.strftime('%d %b %Y')}", "Counted parts only, valued at the latest cost price before VAT",
                    ["Part number", "Part name", "Brand", "Category", "Qty on hand", "Cost each", "Value at cost", "Note"], "ttttimmt", stock_rows, totals=(4, 6))
    # the first count of a part is stock the shop already owned before the system started, not a gain or a loss
    arows = [(x["ts"], x["part_number"], x["name"], x["brand"], x["qty"], net_cost(x["cost"], st), x["qty"] * net_cost(x["cost"], st) if x["first"] else 0,
              0 if x["first"] else x["qty"] * net_cost(x["cost"], st), ("First count. " if x["first"] else "") + (x["ref"] or ""), x["who"] or "")
             for x in c.execute("SELECT m.ts, m.qty, m.ref, u.name who, p.part_number, p.name, p.brand, p.cost,"
                                " NOT EXISTS(SELECT 1 FROM stock_moves e WHERE e.part_id=m.part_id AND e.id<m.id) first FROM stock_moves m JOIN parts p ON p.id=m.part_id"
                                " LEFT JOIN users u ON u.id=m.user_id WHERE m.kind='count' AND m.ts>=? AND m.ts<? ORDER BY m.ts, m.id", (start, end))]
    t_adj = sheet("Stock counts", "Stock counts and adjustments", "First counts are stock the shop already had before it was on the system. In the adjustment column a minus means fewer were on the shelf than expected",
                  ["Date", "Part number", "Part name", "Brand", "Change in qty", "Cost each", "First count: value", "Adjustment: value", "Note", "Counted by"], "dtttimmmtt", arows, totals=(4, 6, 7))
    voids = [(x["ts"], f"S{x['id']:06d}", x["seller"], x["incl"] or 0, x["voided_at"], x["voider"] or "", x["void_reason"] or "")
             for x in c.execute("SELECT s.id, s.ts, s.voided_at, s.void_reason, u.name seller, v.name voider, (SELECT SUM(qty*price) FROM sale_lines WHERE sale_id=s.id) incl"
                                " FROM sales s JOIN users u ON u.id=s.user_id LEFT JOIN users v ON v.id=s.voided_by WHERE s.voided=1 AND s.ts>=? AND s.ts<? ORDER BY s.ts", (start, end))]
    t_void = sheet("Cancelled sales", "Cancelled sales", "Not included in any total. Listed so the slip numbers have no unexplained gaps",
                   ["Date", "Slip no.", "Sold by", "Amount incl. VAT", "Cancelled on", "Cancelled by", "Reason"], "dttmdtt", voids, totals=(3,))

    # ---- summary
    ws = summ
    ws.set_tab_color(GREEN)
    ws.hide_gridlines(2)
    ws.set_column(0, 0, 46)
    ws.set_column(1, 1, 18)
    ws.set_column(2, 2, 62)
    ws.write(0, 0, f"{shop}: accountant pack", f_title)
    ws.write(1, 0, f"Period: {period}", F(bold=True, font_size=11))
    ws.write(2, 0, f"Created {dt.datetime.now().strftime('%d %b %Y %H:%M')} by the shop system, version {APP_VERSION}", f_sub)
    info = [("VAT status", f"Registered, rate {rate:.1%}" if reg else "Not registered for VAT"), ("VAT number", st.get("vat_number") or "not entered"),
            ("Address", st.get("shop_address") or "not entered"), ("Cost prices are captured", "including VAT" if cost_incl else "excluding VAT")]
    for i, (a, b) in enumerate(info):
        ws.write(4 + i, 0, a, f_lab)
        ws.write(4 + i, 1, b, f_lab_b)
    r_ = [9]

    def section(title):
        ws.merge_range(r_[0], 0, r_[0], 2, title, f_sec)
        r_[0] += 1

    def line(label, formula, value, note="", fmt=None, bold=False):
        ws.write(r_[0], 0, label, f_lab_b if bold else f_lab)
        ws.write_formula(r_[0], 1, formula, fmt or (f_val_b if bold else f_val), round(value, 2))
        if note:
            ws.write(r_[0], 2, note, f_note)
        r_[0] += 1
        return f"$B${r_[0]}"

    tot = lambda cells, i: cells.get(i)
    sv = lambda rows, i: sum(float(x[i] or 0) for x in rows)
    section("Income statement for the period (before tax)")
    a1 = line("Sales, VAT included", "=" + tot(t_sales, 8), sv(srows, 8), "Sales sheet. Money customers paid.")
    a2 = line("Less: refunds to customers, VAT included", "=-" + tot(t_cred, 9), -sv(crows, 9), "Credit notes sheet")
    a3 = line("Less: VAT in the above", f"=-({tot(t_sales, 7)}-{tot(t_cred, 8)})", -(sv(srows, 7) - sv(crows, 8)), "Output VAT, net of credit notes")
    a4 = line("Sales, VAT excluded", f"={a1}+{a2}+{a3}", sv(srows, 8) - sv(crows, 9) - (sv(srows, 7) - sv(crows, 8)), bold=True)
    cos = sv(srows, 9) - sv(crows, 12)
    a5 = line("Less: cost of the goods sold", f"=-({tot(t_sales, 9)}-{tot(t_cred, 12)})", -cos, "Cost of items sold, less the cost of good items returned to the shelf")
    gp = sv(srows, 6) - sv(crows, 7) - cos
    a6 = line("Gross profit", f"={a4}+{a5}", gp, bold=True)
    ws.write(r_[0], 0, "Gross profit as a share of sales", f_lab)
    ws.write_formula(r_[0], 1, f"=IF({a4}=0,0,{a6}/{a4})", f_pct, gp / (sv(srows, 6) - sv(crows, 7)) if (sv(srows, 6) - sv(crows, 7)) else 0)
    r_[0] += 1
    a7 = line("Less: expenses, VAT excluded where it was marked", "=-" + tot(t_exp, 5), -sv(erows, 5), "Expenses sheet")
    line("Net profit before tax", f"={a6}+{a7}", gp - sv(erows, 5), "From the records in the shop system. Not adjusted for depreciation, loans, drawings or anything paid outside the shop.", fmt=f_key, bold=True)
    r_[0] += 1
    section("VAT working for the period" if reg else "VAT (the shop is not registered, shown for information)")
    out_vat = sv(srows, 7) - sv(crows, 8)
    v1 = line("Output VAT on sales", "=" + tot(t_sales, 7), sv(srows, 7), "Sales sheet")
    v2 = line("Less: VAT on credit notes", "=-" + tot(t_cred, 8), -sv(crows, 8), "Credit notes sheet")
    v3 = line("Output VAT", f"={v1}+{v2}", out_vat, bold=True)
    pv = sv(prows, 8) if reg else 0
    v4 = line("Input VAT on stock purchases", ("=" + tot(t_pur, 8)) if reg else "=0", pv, "Purchases sheet. Worked out from captured cost prices: confirm against supplier invoices.")
    v5 = line("Input VAT on expenses", ("=" + tot(t_exp, 6)) if reg else "=0", sv(erows, 6) if reg else 0, "Only expenses the owner marked as showing VAT")
    v6 = line("Input VAT", f"={v4}+{v5}", pv + (sv(erows, 6) if reg else 0), bold=True)
    line("VAT payable (a minus means refundable)", f"={v3}-{v6}", out_vat - pv - (sv(erows, 6) if reg else 0),
         "A working figure to start from, not a VAT return. The accountant decides what is claimable.", fmt=f_key, bold=True)
    r_[0] += 1
    section("Money received, after refunds")
    for i, p in enumerate(PAYMENTS):
        line(p, f"={tot(t_daily, 1 + i)}-{tot(t_daily, 2 + n_pay + i)}", sv(drows, 1 + i) - sv(drows, 2 + n_pay + i),
             "Should agree with the till counts" if p == "Cash" else "Should agree with the bank statement" if p in ("Card", "EFT") else "Sold on account: check what is still owed")
    line("Total received", "=" + tot(t_daily, 2 * n_pay + 4), sv(drows, 2 * n_pay + 4), "Daily takings sheet", bold=True)
    r_[0] += 1
    section("Stock")
    line("Stock bought in the period, VAT excluded", "=" + tot(t_pur, 7), sv(prows, 7), "Purchases sheet. Goods sent back to suppliers are already taken off.")
    line(f"Stock on hand at {d1.strftime('%d %b %Y')}, at cost", "=" + tot(t_stock, 6), sv(stock_rows, 6), "Stock on hand sheet. Counted parts only, at the latest cost price.", bold=True)
    line("Existing stock found at first counts, at cost", "=" + tot(t_adj, 6), sv(arows, 6), "Stock counts sheet. Stock the shop already owned before it was captured: opening stock, not a purchase or a gain.")
    line("Stock count adjustments, at cost", "=" + tot(t_adj, 7), sv(arows, 7), "Stock counts sheet. A minus is stock that was missing.")
    line("Cost of faulty goods returned by customers", "=" + tot(t_cred, 13), sv(crows, 13), "Credit notes sheet. Not put back in stock.")
    r_[0] += 1
    section("Worth a look")
    uncounted = c.execute("SELECT COUNT(*) FROM parts WHERE active=1 AND tracked=0").fetchone()[0]
    checks = [
        (len(voids), f"{len(voids)} sale(s) were cancelled. See the Cancelled sales sheet for who and why."),
        (sum(1 for x in srows if x[11] == "Sold below cost"), "{n} slip(s) include an item sold below cost. Filter the Note column on the Sales sheet."),
        (sum(1 for x in erows if not x[3]), "{n} expense(s) have no receipt or reference number."),
        (sum(1 for x in prows if not x[3]), "{n} stock delivery(ies) have no supplier invoice number."),
        (sum(1 for x in prows if not x[2]), "{n} stock delivery(ies) are from a supplier with no VAT number captured."),
        (recount, "{n} part(s) show less than zero in stock, so the stock value is understated until they are recounted."),
        (uncounted, "{n} part(s) have never been counted and are left out of the stock value."),
        (0 if st.get("vat_number") or not reg else 1, "The shop's VAT number has not been entered on Settings, so slips do not show it."),
    ]
    shown = [(n, t.replace("{n}", str(n))) for n, t in checks if n]
    if not shown:
        ws.merge_range(r_[0], 0, r_[0], 2, "Nothing unusual was picked up in this period.", f_note)
        r_[0] += 1
    for n, t in shown:
        ws.merge_range(r_[0], 0, r_[0], 2, t, f_flag)
        r_[0] += 1
    r_[0] += 1
    section("What is in this workbook")
    guide = [("Monthly", "The same figures split by month."), ("Daily takings", "Money taken each day by payment method, less refunds. For checking the bank and the till."),
             ("Sales", "One row per slip, with VAT split out."), ("Sales lines", "One row per item sold: the detail behind Sales."),
             ("Credit notes", "Customer returns and refunds."), ("Purchases", "Stock received, one row per delivery, with VAT."),
             ("Purchase lines", "Stock received, one row per part."), ("Expenses", "Running costs as captured, with VAT where marked."),
             ("Expenses by category", "Expenses added up by category."), ("Stock on hand", "What was on the shelf at the end of the period, at cost."),
             ("Stock counts", "Stock-take adjustments made in the period."), ("Cancelled sales", "Sales that were cancelled, so slip numbers have no unexplained gaps.")]
    for name, what in guide:
        ws.write_url(r_[0], 0, f"internal:'{name}'!A1", F(font_color="#0B4A9A", underline=1), string=name)
        ws.merge_range(r_[0], 1, r_[0], 2, what, f_lab)
        r_[0] += 1
    r_[0] += 1
    section("How the figures are worked out")
    basis = ["Selling prices in the shop include VAT. VAT is taken out at the rate that applied when each sale was made.",
             "Cost of goods sold uses each part's cost price at the moment it was sold.",
             "Stock on hand is valued at each part's latest cost price, not at the price paid for each individual delivery.",
             "VAT on stock purchases is calculated from the cost prices captured in the shop system. It is not read from the supplier's invoices.",
             "Every total is an Excel formula, so clicking a figure on this page shows which sheet it comes from.",
             "These are the shop's own records. They are a starting point for the accountant, not audited figures or a tax return."]
    for t in basis:
        ws.merge_range(r_[0], 0, r_[0], 2, t, f_note)
        ws.set_row(r_[0], 28 if len(t) > 110 else 15)
        r_[0] += 1
    ws.set_portrait()
    ws.set_paper(9)
    ws.fit_to_pages(1, 0)
    ws.set_footer(f"&L{shop}: accountant pack, {period}&RPage &P of &N")
    ws.activate()
    wb.close()
    return out.getvalue()
