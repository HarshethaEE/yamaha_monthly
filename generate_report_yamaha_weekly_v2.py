"""
generate_report_yamaha_weekly_v2.py
Yamaha Weekly Energy Report — the weekly version of the daily report (same design, same helpers).

Data comes from GET https://ym.elementsenergies.com/api/reports/weekly?start=YYYY-MM-DD&tariff=HT_1
(bearer token: REPORT_API_TOKEN, else the token in generate_report_yamaha.py). adapt() converts the API
response into the internal shape build() renders (the same shape sample() produces).

Usage:
    python generate_report_yamaha_weekly_v2.py 2026-09-14                   # week starting Mon 14 Sep, from the API
    python generate_report_yamaha_weekly_v2.py 2026-09-14 --json week.json  # saved API response (or sample()-shaped payload)
    python generate_report_yamaha_weekly_v2.py 2026-09-14 --sample          # built-in filler data, no API call
    python generate_report_yamaha_weekly_v2.py 2026-09-14 --no-pdf          # HTML only (no Playwright needed)
The date (YYYY-MM-DD, first shift-day of the week; send a Monday) is required.

Needs generate_report_yamaha.py, Yamaha_Daily_Energy_Report.html, logo-full.png and yamaha.jpeg beside it.
A week is 7 shift-days: Monday 08:00 IST -> next Monday 08:00 IST.
"""
import os, sys, json, argparse
from datetime import datetime, timedelta
from pathlib import Path
from html import escape as esc

from generate_report_yamaha import (TEMPLATE, OUT_DIR, BAND, MANUAL, API_TOKEN, f0, f1, clean, img, nice, svg_y_grid,
                                    donut, zones_chart, irow, tariff_cls, chg, eq_color, eq_in_text, zone_color)

API_URL = os.getenv("REPORT_WEEKLY_API_URL", "https://ym.elementsenergies.com/api/reports/weekly")
DASH = "–"
n1 = lambda v: DASH if v is None else f1(v)                 # null = no data: show a dash, never 0
pc_ = lambda v: DASH if v is None else f"{v:.1f}%"
chg_ = lambda pct, kwh: chg(pct, kwh) if pct is not None and kwh is not None else f'<td class="num">{DASH}</td>'

DAY_KEYS = (("Off-Peak", "offPeak"), ("Normal", "normal"), ("Peak", "peak"))
day_lbl = lambda iso: datetime.fromisoformat(iso).strftime("%a")
date_lbl = lambda iso: f'{datetime.fromisoformat(iso).day} {datetime.fromisoformat(iso):%b}'


# ── sample data (filler until the weekly API exists) ──────────────────────────
def sample():
    start = datetime.fromisoformat("2026-09-14T08:00:00+05:30")
    dates = [(start + timedelta(days=i)).date().isoformat() for i in range(7)]
    bands = [(3900, 7600, 5800), (4100, 8200, 6400), (4000, 8000, 6300), (3950, 7900, 6150),
             (4050, 8100, 6350), (3300, 6200, 4700), (1600, 2500, 1900)]          # Off-Peak, Normal, Peak per day
    prev = [16800, 17900, 18100, 17600, 17800, 15000, 6900]
    rate = {"Off-Peak": 7.1, "Normal": 7.5, "Peak": 9.4}                           # ₹/kWh
    times = {"Off-Peak": "22:00 – 05:00", "Normal": "05:00–06:00, 10:00–18:00", "Peak": "06:00–10:00, 18:00–22:00"}

    daily = [{"date": d, "offPeak": o, "normal": n, "peak": p, "totalKwh": o + n + p} for d, (o, n, p) in zip(dates, bands)]
    total = sum(d["totalKwh"] for d in daily); ptotal = sum(prev)

    kwh = {b: sum(d[k] for d in daily) for b, k in DAY_KEYS}
    cost = {b: kwh[b] * rate[b] for b in kwh}; tcost = sum(cost.values())
    tariff = [{"name": b, "timeRange": times[b], "kwh": kwh[b], "share": kwh[b] / total * 100,
               "cost": cost[b], "costShare": cost[b] / tcost * 100} for b, _ in DAY_KEYS]
    tariff.append({"name": "Total", "timeRange": "7 Days", "kwh": total, "share": 100, "cost": tcost, "costShare": 100})

    shifts = []
    for nm, tm, a, b in [("A", "08:00 AM – 05:00 PM", .48, .47), ("B", "05:00 PM – 12:40 AM", .34, .35), ("C", "12:40 AM – 08:00 AM", .18, .18)]:
        t, p = total * a, ptotal * b
        shifts.append({"name": nm, "timing": tm, "thisKwh": t, "previousKwh": p, "changeKwh": t - p,
                       "changePct": (t - p) / p * 100, "shareThis": a * 100, "sharePrevious": b * 100})
    shifts.append({"name": "Total", "timing": "7 Days", "thisKwh": total, "previousKwh": ptotal, "changeKwh": total - ptotal,
                   "changePct": (total - ptotal) / ptotal * 100, "shareThis": 100, "sharePrevious": 100})

    peaks = [(1250.4, "11:00"), (1395.7, "18:00"), (1365.0, "15:00"), (1348.6, "11:00"), (1325.3, "15:00"), (1199.0, "16:00"), (520.2, "10:00")]
    pdaily = [{"date": d, "peakKVA": v, "peakHour": h} for d, (v, h) in zip(dates, peaks)]
    hi = max(pdaily, key=lambda e: e["peakKVA"])

    eq_raw = [("Compressor", 25100), ("Airconditioning", 23700), ("Molding", 22800), ("Production_Power", 22100),
              ("Paintshop", 13900), ("Dust_Collector", 4900), ("Lighting", 4500), ("Others", 1200)]
    eq_tot = sum(v for _, v in eq_raw)
    eq = {"totalKwh": eq_tot, "items": [{"name": n, "kwh": v, "share": v / eq_tot * 100} for n, v in eq_raw]}

    zn_raw = [("Production Improve", 46200), ("General Admin", 32900), ("Painting Printing", 13500), ("AG Painting", 11200),
              ("AG WW Assy", 4300), ("AG WP Process", 3600), ("PK Assy", 1340), ("AG Assy", 1080), ("Process Inspection", 1040),
              ("Logistics & Shipping", 870), ("Material W/H", 430), ("Information System", 410), ("PA Painting", 360),
              ("PA WW Process", 220), ("AG KILN Dry", 135), ("Production Prepare", 92), ("PA Assy", 64)]
    zn_tot = sum(v for _, v in zn_raw)
    zn = {"totalKwh": zn_tot, "items": [{"name": n, "kwh": v, "share": v / zn_tot * 100} for n, v in zn_raw]}

    solar = 2650.0
    top_day = max(daily, key=lambda d: d["totalKwh"]); low_day = min(daily, key=lambda d: d["totalKwh"])
    pct = (total - ptotal) / ptotal * 100
    t = {x["name"]: x for x in tariff}
    wk = pdaily[:5]
    ordinal = ["largest", "second-highest", "third-highest", "4th-highest", "5th-highest", "6th-highest"]

    return {
        "window": {"start": start.isoformat(), "end": (start + timedelta(days=7)).isoformat()},
        "generatedOn": "2026-09-21",
        "summary": {"totalKwh": total, "totalKvah": total * 1.016, "dailyAverageKwh": total / 7, "dailyAverageKvah": total * 1.016 / 7,
                    "highConsumptionZone": zn["items"][0], "renewable": {"solarKwh": solar, "share": solar / total * 100}},
        "daily": daily,
        "tariffPeriods": tariff,
        "previousWeekComparison": {"totalKwh": total, "previousTotalKwh": ptotal, "changeKwh": total - ptotal, "changePct": pct,
                                   "daily": {"this": [{"date": d["date"], "kwh": d["totalKwh"]} for d in daily],
                                             "previous": [{"date": d, "kwh": v} for d, v in zip(dates, prev)]},
                                   "shifts": shifts},
        "peakDemand": {"daily": pdaily, "highest": {"date": hi["date"], "hour": hi["peakHour"], "peakKVA": hi["peakKVA"]},
                       "average": sum(e["peakKVA"] for e in pdaily) / 7},
        "equipment": eq,
        "zones": zn,
        "insights": {
            "tariff": [
                {"rank": 1, "title": "Normal is the largest block", "detail": f'{f1(t["Normal"]["kwh"])} kWh ({t["Normal"]["share"]:.1f}%) of energy and {t["Normal"]["costShare"]:.1f}% of total cost.'},
                {"rank": 2, "title": f'Peak usage is {f1(t["Peak"]["kwh"])} kWh ({t["Peak"]["share"]:.1f}%)', "detail": f'but it contributes {t["Peak"]["costShare"]:.1f}% of the total cost.'},
                {"rank": 3, "title": f'Off-Peak is {f1(t["Off-Peak"]["kwh"])} kWh ({t["Off-Peak"]["share"]:.1f}%)', "detail": f'and only {t["Off-Peak"]["costShare"]:.1f}% of cost — a lower cost contribution than its energy share.'},
            ],
            "overall": [
                {"eyebrow": "HIGHER CONSUMPTION" if pct >= 0 else "LOWER CONSUMPTION", "head": f"{f1(total)} kWh",
                 "detail": f'Total consumption is {abs(pct):.1f}% {"higher" if pct >= 0 else "lower"} than the previous week, a change of {total - ptotal:+,.1f} kWh.'},
                {"eyebrow": "BUSIEST DAY", "head": f'{day_lbl(top_day["date"])}, {date_lbl(top_day["date"])}',
                 "detail": f'{f1(top_day["totalKwh"])} kWh — the highest single day. {day_lbl(low_day["date"])} was the lowest at {f1(low_day["totalKwh"])} kWh.'},
            ],
            "demand": [
                {"rank": 1, "eyebrow": "HIGHEST DEMAND", "title": f'{f1(hi["peakKVA"])} kVA on {day_lbl(hi["date"])} at {hi["peakHour"]}',
                 "detail": "The highest hourly demand of the week, the point of greatest simultaneous load."},
                {"rank": 2, "eyebrow": "WEEKDAY PLATEAU", "title": f'{f0(min(e["peakKVA"] for e in wk))} – {f0(max(e["peakKVA"] for e in wk))} kVA, Mon–Fri',
                 "detail": "Weekday peaks stay within a narrow band, showing a consistent production load through the week."},
                {"rank": 3, "eyebrow": "WEEKEND DROP", "title": f'{day_lbl(low_day["date"])} peak {f1(pdaily[-1]["peakKVA"])} kVA',
                 "detail": "Demand falls sharply over the weekend as production lines wind down, leaving mainly base load."},
            ],
            "equipment": [{"rank": k + 1, "title": f'{i["name"]} is the {ordinal[k]} consumer' if k == 0 else i["name"],
                           "detail": f'{f1(i["kwh"])} kWh – {i["share"]:.1f}% of total, the {ordinal[k]} of any equipment this week.'}
                          for k, i in enumerate(eq["items"][:5])],
            "zones": [{"rank": k + 1, "title": i["name"],
                       "detail": f'{f1(i["kwh"])} kWh – {i["share"]:.1f}% of total, the {ordinal[k]} zone this week.'}
                      for k, i in enumerate(zn["items"][:6])],
        },
    }


# ── live API ──────────────────────────────────────────────────────────────────
def fetch(start):
    import requests
    tok = os.environ.get("REPORT_API_TOKEN", "").strip() or API_TOKEN
    try:   # the first call for a week runs the queries (5-10 s); repeats are cached
        r = requests.get(API_URL, params={"start": start, "tariff": "HT_1"},
                         headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"}, timeout=90)
    except requests.RequestException as exc:
        sys.exit(f"Could not reach the weekly API: {type(exc).__name__}: {exc}")
    if not r.ok:
        sys.exit(f"Weekly API {r.status_code} {r.reason}: {r.text[:500]}")
    try:
        return r.json()
    except ValueError:
        sys.exit(f"Weekly API returned non-JSON ({r.headers.get('Content-Type')}): {r.text[:500]}")


def adapt(api):
    """Weekly API response -> the internal shape build() renders (see sample())."""
    S, pc, pd, ins = api["summary"], api["previousWeekComparison"], api["peakDemand"], api["insights"]
    daily = [{"date": x["date"], "offPeak": x["offPeakKwh"] or 0, "normal": x["normalKwh"] or 0,
              "peak": x["peakKwh"] or 0, "totalKwh": x["kwh"] or 0} for x in api["dailyConsumption"]]
    tariff = [{**t, "timeRange": "7 Days" if t["name"] == "Total" else t["timeRange"]} for t in api["tariffPeriods"]]
    shifts = [{"name": s["name"], "timing": s["timing"], "thisKwh": s["thisWeekKwh"], "previousKwh": s["previousKwh"],
               "changeKwh": s["changeKwh"], "changePct": s["changePct"],
               "shareThis": s["shareThisWeek"], "sharePrevious": s["sharePrevious"]} for s in pc["shifts"]]
    tag = lambda i: {**i, "eyebrow": (i.get("label") or "").upper()}
    cl = lambda i: {**i, "title": clean(i["title"]), "detail": clean(i["detail"])}   # Production_Power -> Production Power
    return {
        "window": api["window"],
        "generatedOn": api["generatedOn"],
        "summary": {"totalKwh": S["totalKwh"], "totalKvah": S.get("totalKvah"),
                    "dailyAverageKwh": S["dailyAverageKwh"], "dailyAverageKvah": S.get("dailyAverageKvah"),
                    "highConsumptionZone": S.get("highEnergyZone"), "renewable": S["renewable"],
                    "totalCost": S.get("totalCost")},
        "daily": daily,
        "tariffPeriods": tariff,
        "previousWeekComparison": {"totalKwh": pc["totalKwh"], "previousTotalKwh": pc.get("previousTotalKwh"),
                                   "changeKwh": pc.get("changeKwh"), "changePct": pc.get("changePct"),
                                   "daily": {"this": [{"date": d["date"], "kwh": d["totalKwh"]} for d in daily],
                                             "previous": [{"date": x["date"], "kwh": x["kwh"] or 0} for x in pc["previousDailyConsumption"]]},
                                   "shifts": shifts},
        "peakDemand": {"daily": pd["daily"], "highest": pd.get("highest"), "average": pd.get("averageDailyPeak")},
        "equipment": api["equipment"],
        "zones": api["zones"],
        "insights": {
            "tariff": ins.get("tariff", []),
            "overall": [{**tag(i), "head": i["title"]} for i in ins.get("overall", [])],
            "demand": [tag(i) for i in ins.get("demand", [])],
            "equipment": [cl(i) for i in ins.get("equipment", [])],
            "zones": ins.get("zones", []),
        },
    }


# ── SVG builders ──────────────────────────────────────────────────────────────
def day_axis(o, n, X, y, sub=None):
    """weekday + date under each slot; optional muted third line"""
    for k, iso in enumerate(n):
        o.append(f'<text x="{X(k):.1f}" y="{y}" font-size="14" font-weight="700" fill="#33465c" text-anchor="middle" font-family="Arial">{day_lbl(iso)}</text>'
                 f'<text x="{X(k):.1f}" y="{y+17}" font-size="12.5" fill="#5c728a" text-anchor="middle" font-family="Arial">{date_lbl(iso)}</text>')
        if sub:
            o.append(f'<text x="{X(k):.1f}" y="{y+33}" font-size="11.5" fill="#5c728a" text-anchor="middle" font-family="Arial">{sub[k]}</text>')


LOW_DAY = 0.5        # a shift-day below 50% of the daily average is flagged "Low day"
LOW_DEMAND = 0.75    # a peak below 75% of the average daily peak is flagged as low demand
RENEWABLE_TARGET = 25


def weekly_chart(days, avg):
    """stacked bars per shift-day, split by tariff band (no gaps between the stacks)"""
    L, R, T, B = 56, 1060, 34, 296
    step, ymax = nice(max(d["totalKwh"] for d in days) or 1)
    slot = (R - L) / len(days); bw = slot * 0.5
    X = lambda k: L + (k + 0.5) * slot
    o = [svg_y_grid(ymax, step, L, R, T, B, 15),
         f'<text x="{L-10}" y="14" font-size="13" font-weight="700" fill="#5c728a" text-anchor="end" font-family="Arial">kWh</text>']
    for k, d in enumerate(days):
        x, y = X(k) - bw / 2, B
        for band, key in DAY_KEYS:
            h = d[key] / ymax * (B - T); y -= h
            o.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{h:.2f}" fill="{BAND[band]}" shape-rendering="crispEdges"/>')
        o.append(f'<text x="{X(k):.1f}" y="{y-8:.1f}" font-size="13.5" font-weight="700" fill="#0E5C54" text-anchor="middle" font-family="Arial">{f0(d["totalKwh"])}</text>')
        if avg and d["totalKwh"] < LOW_DAY * avg:
            o.append(f'<text x="{X(k):.1f}" y="{y-24:.1f}" font-size="12" font-weight="700" fill="#d9502f" text-anchor="middle" font-family="Arial">▼ Low day</text>')
    day_axis(o, [d["date"] for d in days], X, 318)
    return f'<svg viewBox="0 0 1080 345" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto;display:block;">{"".join(o)}</svg>'


def compare_chart(this, prev):
    L, R, T, B = 56, 1060, 20, 290
    step, ymax = nice(max(p["kwh"] for p in this + prev))
    slot = (R - L) / len(this)
    X = lambda k: L + (k + 0.5) * slot
    Y = lambda v: B - v / ymax * (B - T)
    o = [svg_y_grid(ymax, step, L, R, T, B)]
    day_axis(o, [p["date"] for p in this], X, 312)
    poly = lambda S, col, extra: f'<polyline points="{" ".join(f"{X(k):.1f},{Y(p["kwh"]):.1f}" for k, p in enumerate(S))}" fill="none" stroke="{col}" stroke-width="3" {extra}/>'
    o.append(poly(prev, "#0E5C54", 'stroke-dasharray="3,4"')); o.append(poly(this, "#2f8f6b", ""))
    mx = max(p["kwh"] for p in this)
    for k, p in enumerate(this):
        hot = p["kwh"] == mx
        o.append(f'<circle cx="{X(k):.1f}" cy="{Y(p["kwh"]):.1f}" r="{6 if hot else 4.2}" fill="{"#d9502f" if hot else "#2f8f6b"}" stroke="white" stroke-width="1.4"/>')
        if hot and mx:   # value label above the highest day
            ly = Y(p["kwh"]) - 13 if Y(p["kwh"]) - 13 > T + 6 else Y(p["kwh"]) + 24
            o.append(f'<text x="{X(k):.1f}" y="{ly:.1f}" font-size="14" font-weight="700" fill="#d9502f" text-anchor="middle" font-family="Arial" '
                     f'paint-order="stroke" stroke="white" stroke-width="3">{f1(p["kwh"])} kWh</text>')
    return f'<svg viewBox="0 0 1080 340" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto;display:block;">{"".join(o)}</svg>'


def demand_chart(pd):
    """highest hourly kVA of each shift-day, with the hour it happened"""
    L, R, T, B = 56, 1060, 30, 280
    ents = pd["daily"]
    vals = [e["peakKVA"] for e in ents if e["peakKVA"] is not None]
    step, ymax = nice(max(vals, default=0), 4)
    slot = (R - L) / len(ents)
    X = lambda k: L + (k + 0.5) * slot
    Y = lambda v: B - v / ymax * (B - T)
    o = [svg_y_grid(ymax, step, L, R, T, B)]
    sub = [DASH if e["peakKVA"] is None else
           f'at {e["peakHour"]}' + ("" if e.get("peakDate") in (None, e["date"]) else " (next day)") for e in ents]
    day_axis(o, [e["date"] for e in ents], X, 302, sub)
    hk = None
    if vals:   # API "highest.date" is the calendar date (can differ from the shift-day), so match on the value
        top = pd["highest"]["peakKVA"] if pd.get("highest") else max(vals)
        hk = next(k for k, e in enumerate(ents) if e["peakKVA"] == top)
        o.append(f'<line x1="{X(hk):.1f}" y1="{T}" x2="{X(hk):.1f}" y2="{Y(top):.1f}" stroke="#d9502f" stroke-width="1.5" stroke-dasharray="4,4"/>'
                 f'<text x="{X(hk):.1f}" y="{T-10}" font-size="15" font-weight="700" fill="#d9502f" text-anchor="middle" font-family="Arial">{f1(top)} kVA</text>')
    runs, cur = [], []          # consecutive days with data; a null day leaves a gap in the line
    for k, e in enumerate(ents):
        if e["peakKVA"] is None:
            if cur: runs.append(cur)
            cur = []
        else:
            cur.append(k)
    if cur: runs.append(cur)
    avg = pd.get("average")
    if avg:   # dashed average line with its value
        ya = Y(avg)
        o.append(f'<line x1="{L}" y1="{ya:.1f}" x2="{R}" y2="{ya:.1f}" stroke="#0E5C54" stroke-width="1.5" stroke-dasharray="6,5"/>'
                 f'<rect x="{L+2}" y="{ya-20:.1f}" width="122" height="16" fill="#fff" opacity="0.9"/>'
                 f'<text x="{L+6}" y="{ya-7:.1f}" font-size="13" font-weight="700" fill="#0E5C54" font-family="Arial">Avg {f0(avg)} kVA</text>')
    for run in runs:
        P = " ".join(f'{X(k):.1f},{Y(ents[k]["peakKVA"]):.1f}' for k in run)
        o.append(f'<polygon points="{X(run[0]):.1f},{B} {P} {X(run[-1]):.1f},{B}" fill="#2f8f6b" opacity="0.15"/>'
                 f'<polyline points="{P}" fill="none" stroke="#2f8f6b" stroke-width="3"/>')
    lk = min((k for k, e in enumerate(ents) if e["peakKVA"] is not None), key=lambda k: ents[k]["peakKVA"], default=None)
    for k, e in enumerate(ents):
        if e["peakKVA"] is None:
            continue
        hot, low_day = k == hk, bool(avg) and e["peakKVA"] < LOW_DEMAND * avg
        cx, cy = X(k), Y(e["peakKVA"])
        if hot:
            o.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="6" fill="#d9502f" stroke="white" stroke-width="1.4"/>')
        elif k == lk:   # minimum: blue dot, ringed in red when it is also a low-demand day
            if low_day:
                o.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="10" fill="none" stroke="#d9502f" stroke-width="2"/>')
            o.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="6" fill="#2f6fb0" stroke="white" stroke-width="1.4"/>')
        elif low_day:
            o.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="6" fill="#fff" stroke="#d9502f" stroke-width="2.4"/>')
        else:
            o.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4.2" fill="#2f8f6b" stroke="white" stroke-width="1.4"/>')
        if not hot:
            o.append(f'<text x="{cx:.1f}" y="{cy-12:.1f}" font-size="12.5" fill="#33465c" text-anchor="middle" font-family="Arial">{f0(e["peakKVA"])}</text>')
    return f'<svg viewBox="0 0 1080 345" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto;display:block;">{"".join(o)}</svg>'


# ── HTML helpers ──────────────────────────────────────────────────────────────
def header(co, gen, win, by):
    return f'''
  <div class="hdr"><div class="hdr-left">{img("logo-full.png", 52)}
  <div class="logo-client">{img("yamaha.jpeg", 52)}</div></div>
  <div class="hdr-title"><h1>Weekly Energy Report</h1><p>Insights for a Smarter, More Efficient Tomorrow</p></div>
  <div class="hdr-right"><div class="co">{esc(co)}</div><div>{win}</div><div>Report Generated on {gen}</div><div>Generated by: {esc(by)}</div></div></div>'''


# ── build ─────────────────────────────────────────────────────────────────────
def build(d):
    start = datetime.fromisoformat(d["window"]["start"]); end = datetime.fromisoformat(d["window"]["end"])
    gen = datetime.fromisoformat(d["generatedOn"]).strftime("%d %b %Y").lstrip("0")
    e1 = end - timedelta(minutes=1)
    win = f'{start:%I:%M %p} – {start.day} {start:%b} to {e1:%I:%M %p} – {e1.day} {e1:%b %Y}'
    S, pc, pdm, eq, zn, ins = d["summary"], d["previousWeekComparison"], d["peakDemand"], d["equipment"], d["zones"], d["insights"]

    unit = lambda v, u: f'{v}<span class="u">{u}</span>'
    top = S.get("highConsumptionZone"); ren = S["renewable"]
    tot_cost = S.get("totalCost") or next(t["cost"] for t in d["tariffPeriods"] if t["name"] == "Total")
    total, avg_day = S["totalKwh"], S["dailyAverageKwh"]
    zone_card = (f'<div class="value text">{esc(clean(top["name"]))}</div><div class="caption">{f1(top["kwh"])} kWh ({top["share"]:.1f}% of zone total)</div>'
                 if top else f'<div class="value">{DASH}</div>')
    share = ren.get("share")
    if share is None:
        gap = ""
    else:
        g = RENEWABLE_TARGET - share
        gap = f'<div class="gap">{abs(g):.1f} pts {"below" if g > 0 else "above"} {RENEWABLE_TARGET}% target</div>'
    rate = lambda t: t["cost"] / t["kwh"] if t["kwh"] else 0

    cards = f'''<div class="cards-row">
    <div class="card"><div class="label">Total Energy Consumed</div><div class="value">{unit(f1(total), "kWh")}</div>{f'<div class="caption">{f1(S["totalKvah"])} kVAh</div>' if S.get("totalKvah") is not None else ""}</div>
    <div class="card"><div class="label">Daily Average</div><div class="value">{unit(f1(avg_day), "kWh/day")}</div>{f'<div class="caption">{f1(S["dailyAverageKvah"])} kVAh/day</div>' if S.get("dailyAverageKvah") is not None else ""}</div>
    <div class="card"><div class="label">High Energy Consumption Zone</div>{zone_card}</div>
    <div class="card dark"><div class="label">Renewable Energy vs Target</div><div class="value">{unit(f1(ren["solarKwh"]), "kWh")}</div><div class="caption">{pc_(share)} of total consumption</div></div>
    <div class="card"><div class="label">Total Cost</div><div class="value">₹ {f0(tot_cost)}</div><div class="caption">₹{tot_cost / total if total else 0:.2f}/kWh effective rate, all tariff periods</div></div></div>'''

    low_days = [x for x in d["daily"] if avg_day and x["totalKwh"] < LOW_DAY * avg_day]
    low_note = ""
    if low_days:
        names = " and ".join([", ".join(f'{day_lbl(x["date"])} {date_lbl(x["date"])} ({f0(x["totalKwh"])} kWh)' for x in low_days[:-1]),
                              f'{day_lbl(low_days[-1]["date"])} {date_lbl(low_days[-1]["date"])} ({f0(low_days[-1]["totalKwh"])} kWh)'] if len(low_days) > 1 else
                             [f'{day_lbl(low_days[0]["date"])} {date_lbl(low_days[0]["date"])} ({f0(low_days[0]["totalKwh"])} kWh)'])
        low_note = (f'<div class="note"><b>Low day{"s" if len(low_days) > 1 else ""}:</b> {names} – below 50% of the daily average of {f1(avg_day)} kWh. '
                    f'Confirm whether {"these were planned shutdowns, data gaps" if len(low_days) > 1 else "this was a planned shutdown, a data gap"} or abnormal operation.</div>')

    rows = ""
    for t in d["tariffPeriods"]:
        n = t["name"]; tot = n == "Total"
        r = f'{rate(t):.2f}'
        rows += (f'<tr class="{"total" if tot else ""}"><td><i class="dot" style="background:{"var(--navy)" if tot else BAND[n]}"></i>{esc(n.replace("-", " "))}</td>'
                 f'<td>{esc(t["timeRange"])}</td><td class="num">{f1(t["kwh"])}</td><td class="num">{t["share"]:.1f}%</td>'
                 f'<td class="num">{f0(t["cost"])}</td><td class="num">{t["costShare"]:.1f}%</td><td class="num">{r if tot else f"<b>{r}</b>"}</td></tr>')

    # tariff insights, all worded the same way, built from the table above
    tp = {t["name"]: t for t in d["tariffPeriods"] if t["name"] != "Total"}
    top_rate = max((rate(t) for t in tp.values()), default=0)
    tins = []
    for t in sorted(tp.values(), key=lambda t: -t["kwh"]):
        n, s, cs, r = t["name"], t["share"], t["costShare"], rate(t)
        if n == "Off-Peak":
            title = f'Off-Peak is {f1(t["kwh"])} kWh ({s:.1f}%)'
            detail = (f'and only {cs:.1f}% of cost — a lower cost contribution than its {s:.1f}% energy share (₹{r:.2f}/kWh).' if cs < s
                      else f'and {cs:.1f}% of cost (₹{r:.2f}/kWh).')
        else:
            title = f'{n} usage is {f1(t["kwh"])} kWh ({s:.1f}%)'
            detail = (f'{"but" if cs > s else "and"} it contributes {cs:.1f}% of the total cost'
                      + (f' – the highest rate, ₹{r:.2f}/kWh.' if r == top_rate else f', at ₹{r:.2f}/kWh.'))
        tins.append((tariff_cls(title), title, detail))
    tariff_ins = "".join(irow(c, k, tt, dd) for k, (c, tt, dd) in enumerate(tins, 1))

    shift_dots = {"A": "var(--peak)", "B": "#e8a23a", "C": "var(--offpeak)", "Total": "var(--navy)"}
    srows = ""
    for s in pc["shifts"]:
        tot = s["name"] == "Total"
        avg_s = None if s["thisKwh"] is None else s["thisKwh"] / 7
        srows += (f'<tr class="{"total" if tot else ""}"><td><i class="dot" style="background:{shift_dots.get(s["name"], "#999")}"></i>{"Total" if tot else "Shift-" + s["name"]}</td>'
                  f'<td>{esc(s["timing"])}</td><td class="num">{n1(s["thisKwh"])}</td><td class="num"><b>{n1(avg_s)}</b></td><td class="num">{n1(s["previousKwh"])}</td>'
                  f'{chg_(s["changePct"], s["changeKwh"])}<td class="num">{pc_(s["shareThis"]) if tot else f"<b>{pc_(s["shareThis"])}</b>"}</td><td class="num">{pc_(s["sharePrevious"])}</td></tr>')

    tiles = "".join(f'<div class="insight-tile {"t2" if k == 0 else "t1"}"><div class="eyebrow">{esc(o["eyebrow"])}</div><div class="head">{esc(o["head"])}</div><p>{esc(o["detail"])}</p></div>'
                    for k, o in enumerate(ins["overall"]))
    sh = [s for s in pc["shifts"] if s["name"] != "Total" and s["changeKwh"] is not None and s["changePct"] is not None]
    if sh:   # third tile: the shift with the largest kWh change
        big = max(sh, key=lambda s: abs(s["changeKwh"]))
        down = big["changeKwh"] < 0
        word = lambda s: "fell" if s["changeKwh"] < 0 else "rose"
        sgn = lambda v: f'{"−" if v < 0 else "+"}{abs(v):.1f}%'
        rest = " and ".join(f'Shift-{s["name"]} {word(s)} {f1(abs(s["changeKwh"]))} kWh ({sgn(s["changePct"])})' for s in sh if s is not big)
        tiles += (f'<div class="insight-tile t3"><div class="eyebrow">LARGEST ABSOLUTE {"REDUCTION" if down else "INCREASE"}</div>'
                  f'<div class="head">Shift-{big["name"]} {"−" if down else "+"}{f1(abs(big["changeKwh"]))} kWh</div>'
                  f'<p>{"Down" if down else "Up"} {abs(big["changePct"]):.1f}%, the largest kWh {"drop" if down else "rise"} of any shift.{" " + rest + "." if rest else ""}</p></div>')

    if pc["changePct"] is None:   # previous week has no data
        change_html, change_cap = "", "No previous-week data to compare"
    else:
        up = pc["changePct"] >= 0
        change_html = f'<span class="{"change-up" if up else "change-down"}">{"▲" if up else "▼"} {pc["changePct"]:+.1f}%</span>'
        change_cap = f'{pc["changeKwh"]:+,.1f} kWh vs previous week'
    page1 = f'''<div class="page">{header(MANUAL["company"], gen, win, MANUAL["generated_by"])}
  {cards}
  <div class="section"><div class="section-head"><h2>7-DAY ENERGY CONSUMPTION</h2><span class="desc">Daily consumption across the week, split by tariff period</span></div>
    {weekly_chart(d["daily"], avg_day)}
    <div class="legend"><span><i class="dot" style="background:{BAND["Off-Peak"]}"></i>Off-Peak</span><span><i class="dot" style="background:{BAND["Normal"]}"></i>Normal</span><span><i class="dot" style="background:{BAND["Peak"]}"></i>Peak</span></div>{low_note}</div>
  <div class="section two-col" style="align-items:stretch;">
    <div class="box"><h3><span class="icon-badge">⏱</span>ENERGY BY TARIFF PERIOD</h3><table>
      <tr><th>Tariff Period</th><th>Time</th><th class="num">Energy (kWh)</th><th class="num">Share</th><th class="num">Cost (₹)</th><th class="num">Share (%)</th><th class="num">₹/kWh</th></tr>{rows}</table></div>
    <div class="box" style="display:flex;flex-direction:column;"><h3><span class="icon-badge">💡</span>KEY TARIFF INSIGHTS</h3><p class="sub">Insights based on the actual data shown in the table</p>
      <div style="display:flex;flex-direction:column;justify-content:space-between;flex:1;">{tariff_ins}</div></div></div>
  <div class="section"><div class="section-head"><h2>COMPARE TO PREVIOUS WEEK</h2><span class="desc">Daily consumption: this week vs previous week, across shifts</span></div>
    <div class="cards-row" style="grid-template-columns:1fr;margin-bottom:14px;"><div class="card" style="display:flex;align-items:center;justify-content:space-between;">
      <div><div class="label">Total Consumption</div><div class="value">{f1(pc["totalKwh"])} kWh {change_html}</div><div class="caption">{change_cap}</div></div>
      <div class="legend" style="margin:0;"><span><svg width="26" height="8" style="vertical-align:middle;margin-right:6px;"><line x1="0" y1="4" x2="26" y2="4" stroke="#2f8f6b" stroke-width="2.5"/></svg>This Week</span><span><svg width="26" height="8" style="vertical-align:middle;margin-right:6px;"><line x1="0" y1="4" x2="26" y2="4" stroke="#0E5C54" stroke-width="2.5" stroke-dasharray="3,3"/></svg>Previous Week</span><span><i class="dot" style="background:#d9502f"></i>Highest Day</span></div></div></div>
    {compare_chart(pc["daily"]["this"], pc["daily"]["previous"])}
    <table class="shift-tbl" style="margin-top:14px;"><tr><th>Shift</th><th>Timing</th><th class="num">This Week (kWh)</th><th class="num">Daily Avg (kWh)</th><th class="num">Previous Week (kWh)</th><th class="num">Change</th><th class="num">Share This Week</th><th class="num">Share Previous</th></tr>{srows}</table></div>
  <div class="section"><div class="section-head"><h2>KEY INSIGHTS</h2><span class="desc">Insights based on this week’s vs previous week’s performance</span></div>
    <div class="insight-grid3"{"" if sh else ' style="grid-template-columns:1fr 1fr;"'}>{tiles}</div></div>
  <div class="page-num">Page 1 of 2</div></div>'''

    davg = pdm.get("average")
    hi = (pdm.get("highest") or {}).get("peakKVA")
    def ddetail(i):   # say how far the highest peak sits above the weekly average
        if i["rank"] == 1 and davg and hi:
            return f'The highest hourly demand of the week, about {f0(hi - davg)} kVA above the weekly average demand.'
        return i["detail"]
    dtiles = "".join(f'<div class="insight-tile t{(i["rank"]-1)%3+1}"><div class="eyebrow">{i["rank"]:02d} · {esc(i["eyebrow"])}</div>'
                     f'<div class="head">{esc(i["title"])}</div><p>{esc(ddetail(i))}</p></div>' for i in ins["demand"])
    lowd = [e for e in pdm["daily"] if davg and e["peakKVA"] is not None and e["peakKVA"] < LOW_DEMAND * davg]
    dnote = ""
    if lowd:
        lab = lambda e: f'{day_lbl(e["date"])} {date_lbl(e["date"])} ({f1(e["peakKVA"])} kVA)'
        names = lab(lowd[0]) if len(lowd) == 1 else ", ".join(lab(e) for e in lowd[:-1]) + " and " + lab(lowd[-1])
        wk = [e for e in lowd if datetime.fromisoformat(e["date"]).weekday() < 5]
        tail = ("A weekday this low is unusual; confirm whether " + " and ".join(day_lbl(e["date"]) for e in wk) +
                f' {"was a planned shutdown, a data gap" if len(wk) == 1 else "were planned shutdowns, data gaps"} or abnormal operation.'
                if wk else "Confirm whether these were planned shutdowns, data gaps or abnormal operation.")
        dnote = (f'<div class="note"><b>Low-demand day{"s" if len(lowd) > 1 else ""}:</b> {names} – below 75% of the weekly average of {f0(davg)} kVA. {tail}</div>')
    dlegend = ('<div class="legend"><span><i class="dot" style="background:#d9502f"></i>Maximum</span><span><i class="dot" style="background:#2f6fb0"></i>Minimum</span>'
               + (f'<span><i class="dash"></i>Average ({f0(davg)} kVA)</span><span><i class="ring"></i>Low-demand day (below 75% of average)</span>' if davg else "") + '</div>')
    site = S["totalKwh"]
    diff = eq["totalKwh"] - site
    eq_note = (f'<div class="note grey"><b>Measurement boundary:</b> equipment-category meters; shares use the equipment total ({f1(eq["totalKwh"])} kWh), '
               f'which differs from the site total of {f1(site)} kWh ({diff:+,.1f} kWh, {diff / site * 100 if site else 0:+.1f}%).</div>')
    zn_note = (f'<div class="note grey"><b>Measurement boundary:</b> zone shares are calculated against the sum of zone meters, '
               f'which differs from the site total of {f1(site)} kWh.</div>')
    eq_rows = "".join(f'<tr><td>{k+1}</td><td><i class="dot" style="background:{eq_color(i["name"], k)}"></i>{esc(clean(i["name"]))}</td><td class="num">{n1(i["kwh"])}</td><td class="num">{pc_(i["share"])}</td></tr>'
                      for k, i in enumerate(eq["items"]))
    eq_rows += f'<tr class="total"><td></td><td>Total</td><td class="num">{f1(eq["totalKwh"])}</td><td class="num">100%</td></tr>'
    eq_ins = "".join(irow(["o2", "o1", "o4", "o3", "o4", "o2"][k % 6], i["rank"], clean(i["title"]), i["detail"], eq_in_text(i["title"]))
                     for k, i in enumerate(ins["equipment"]))
    zn_items = [{**z, "name": clean(z["name"]), "kwh": z["kwh"] or 0, "share": z["share"] or 0} for z in zn["items"]]
    zn_ins = "".join(irow("", i["rank"], i["title"], i["detail"], zone_color(i["title"], k))   # pale tint of the zone's bar colour
                     for k, i in enumerate(ins["zones"]))

    page2 = f'''<div class="page">{header(MANUAL["company"], gen, win, MANUAL["generated_by"])}
  <div class="section"><div class="section-head" style="border-top:none;padding-top:0;"><h2>WEEKLY PEAK DEMAND PROFILE</h2><span class="desc">Highest hourly demand (kVA) of each shift-day, {start.day} {start:%b} to {e1.day} {e1:%b}</span></div>
    {demand_chart(pdm)}{dlegend}{dnote}</div>
  <div class="section"><div class="section-head"><h2>KEY DEMAND INSIGHTS</h2><span class="desc">Understanding this week’s demand pattern for better energy planning</span></div><div class="insight-grid3">{dtiles}</div></div>
  <div class="section two-col" style="align-items:stretch;">
    <div class="box" style="display:flex;flex-direction:column;"><h3><span class="icon-badge">⚙</span>EQUIPMENT — WEEKLY ENERGY CONSUMPTION</h3>
      <div style="display:flex;gap:18px;align-items:center;"><div style="width:230px;flex:none;">{donut(eq["items"], eq["totalKwh"]).replace("Daily Consumption", "Weekly Consumption")}</div>
      <table><tr><th>#</th><th>Equipment</th><th class="num">Weekly (kWh)</th><th class="num">Share</th></tr>{eq_rows}</table></div>{eq_note}</div>
    <div class="box" style="display:flex;flex-direction:column;"><h3><span class="icon-badge">🔧</span>KEY EQUIPMENT INSIGHTS</h3><p class="sub">Insights based on the actual consumption data</p>
      <div style="display:flex;flex-direction:column;justify-content:space-between;flex:1;">{eq_ins}</div></div></div>
  <div class="section"><div class="box"><h3><span class="icon-badge">🏭</span>ZONES — WEEKLY ENERGY CONSUMPTION (kWh)</h3>{zones_chart(zn_items)}{zn_note}</div></div>
  <div class="section"><div class="box"><h3><span class="icon-badge">🗺</span>KEY ZONE INSIGHTS</h3><p class="sub">Insights based on actual zone data and consumption</p>
    <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">{zn_ins}</div></div></div>
  <div class="footer-bar"><div><div class="fb-title"></div><div class="fb-sub"> https://ym.elementsenergies.com</div></div>
    <div class="fb-sub">email: support@elementsenergies.com &nbsp;·&nbsp;</div></div>
  <div class="page-num">Page 2 of 2</div></div>'''

    # same stylesheet + overrides as the daily report
    t = TEMPLATE.read_text(encoding="utf-8")
    css = t[t.index("<style>"): t.index("</style>") + 8]
    css += ("<style>:root{--navy:#0E5C54;--navy-dark:#0a4540;}"
            ".cards-row{grid-template-columns:repeat(5,1fr);}.card .value{font-size:27px;line-height:1.1;}.card .value.text{font-size:21px;}"
            ".card .value .u{font-size:14px;font-weight:700;color:var(--muted);margin-left:3px;}.card.dark .value .u{color:#c9d8e8;}"
            ".gap{display:inline-block;margin-top:7px;background:rgba(242,177,52,.18);color:#f2b134;font-weight:800;font-size:12px;padding:3px 8px;border-radius:4px;}"
            ".note{font-size:12.5px;color:#48597a;margin-top:12px;padding:9px 12px;background:#f6f8fa;border-left:3px solid var(--peak);line-height:1.45;}"
            ".note b{color:var(--navy);}.note.grey{border-left-color:var(--border);font-size:12px;}"
            ".legend .ring{display:inline-block;width:9px;height:9px;border-radius:50%;border:2px solid #d9502f;background:#fff;}"
            ".legend .dash{display:inline-block;width:20px;border-top:2px dashed var(--navy);}"
            ".shift-tbl th,.shift-tbl td{text-align:left!important;}"
            ".insight-row.t-peak{background:rgba(220,38,38,0.08);} .insight-row.t-peak .insight-num{background:rgba(220,38,38,0.85);}"
            ".insight-row.t-norm{background:rgba(217,119,6,0.08);} .insight-row.t-norm .insight-num{background:rgba(217,119,6,0.85);}"
            ".insight-row.t-off{background:rgba(22,163,74,0.08);} .insight-row.t-off .insight-num{background:rgba(22,163,74,0.85);}</style>")
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><title>Elements Energy – Weekly Energy Report</title>{css}</head>'
            f'<body>{page1}{page2}</body></html>')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("start", help="first shift-day of the week, YYYY-MM-DD (send a Monday)")
    ap.add_argument("--json", help="saved weekly API response (or a payload already in the sample() shape)")
    ap.add_argument("--sample", action="store_true", help="use the built-in filler data instead of the API")
    ap.add_argument("--no-pdf", action="store_true", help="write the HTML only")
    a = ap.parse_args()
    try:
        datetime.strptime(a.start, "%Y-%m-%d")
    except ValueError:
        sys.exit(f"Date must be YYYY-MM-DD, got {a.start!r}")
    if a.sample:
        d = sample()
        print("Using SAMPLE data - numbers and insights are filler.")
    else:
        raw = json.loads(Path(a.json).read_text(encoding="utf-8-sig")) if a.json else fetch(a.start)
        d = adapt(raw) if "dailyConsumption" in raw else raw
        if datetime.fromisoformat(d["window"]["end"]) > datetime.now().astimezone():
            print("Note: this week is still in progress - the report is partial.")
    html = build(d)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = f'Yamaha_Weekly_Energy_Report_{datetime.fromisoformat(d["window"]["start"]):%Y-%m-%d}'
    out = OUT_DIR / f"{stem}.html"
    out.write_text(html, encoding="utf-8")
    print(f"HTML: {out}")
    if a.no_pdf:
        return
    pdf = out.with_suffix(".pdf")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1264, "height": 900})
        pg.set_content(html, wait_until="load"); pg.emulate_media(media="print")
        hs = pg.evaluate("()=>[...document.querySelectorAll('.page')].map(e=>Math.ceil(e.getBoundingClientRect().height)+1)")
        css = "".join(f"@page p{i}{{size:1200px {h}px;margin:0}} .page:nth-of-type({i}){{page:p{i}}}" for i, h in enumerate(hs, 1))
        pg.add_style_tag(content=css)
        pg.pdf(path=str(pdf), print_background=True, prefer_css_page_size=True)
        b.close()
    print(f"PDF: {pdf}")


if __name__ == "__main__":
    main()
