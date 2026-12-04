#!/usr/bin/env python3
"""Generate Yamaha's monthly energy report from the live monthly API.

Place this script beside Yamaha_Monthly_Energy_Report_Optimized.html,
logo-full.png and yamaha.jpeg. Set REPORT_API_TOKEN before running.
"""
from __future__ import annotations

import argparse
import base64
import calendar
import json
import os
import re
import sys
import traceback
from datetime import date, datetime
from html import escape as esc
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_PATH = BASE_DIR / "Yamaha_Monthly_Energy_Report_Optimized.html"
API_URL = os.getenv("REPORT_API_URL", "https://ym.elementsenergies.com/api/reports/monthly")
API_TOKEN = "b7ca530ac7f0d3d46adc275239a10a74425b59af28bc98b468063e14b452da29"
OUTPUT_DIR = Path.home() / "scripts" / "reports"

# Match the daily report's dark-green theme and its established category colours.
NAVY = "#0E5C54"
NAVY_DARK = "#0a4540"
EQUIPMENT_COLORS = {
    "compressor": "#2563EB",
    "airconditioning": "#6FC4B6",
    "productionpower": "#DC2626",
    "molding": "#12786D",
    "paintshop": "#7C6FE0",
    "dustcollector": "#98A6AD",
    "lighting": "#F7C57C",
    "others": "#D97706",
}
ZONE_COLORS = {
    "General Admin": "#DE5261",
    "Information System": "#C9465A",
    "AG KILN Dry": "#22B5C8",
    "AG WP Process": "#45BFD1",
    "AG WW Assy": "#6AC9DA",
    "AG Painting": "#1A9BAE",
    "AG Assy": "#2EC0C0",
    "Painting Printing": "#DB4A9F",
    "PK Assy": "#3B82F6",
    "PA WW Process": "#DC9330",
    "PA Painting": "#C27C20",
    "PA Assy": "#E8A54C",
    "Material W/H": "#8E5BD4",
    "Production Prepare": "#A47ED8",
    "Production Improve": "#7441C7",
    "Process Inspection": "#9D6ED6",
    "Logistics & Shipping": "#2F8F6B",
}
# Tariff period colours intentionally remain distinct and consistent in every chart.
TARIFF_COLORS = {"Peak": "#DC2626", "Normal": "#D97706", "Off-Peak": "#16A34A"}


def number(value, default=0.0):
    try:
        if value is None:
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def first(mapping, *keys, default=None):
    for key in keys:
        if isinstance(mapping, dict) and key in mapping and mapping[key] is not None:
            return mapping[key]
    return default


def pretty_month(month_str: str):
    dt = datetime.strptime(month_str, "%Y-%m")
    return dt.strftime("%b"), dt.strftime("%B"), dt.year


def day_num(value, fallback=1):
    try:
        return int(str(value)[-2:])
    except (TypeError, ValueError):
        return fallback


def make_report_data(api):
    month_id = str(first(api, "month", default=date.today().strftime("%Y-%m")))
    month_short, month_long, year = pretty_month(month_id)
    prev_id = str(first(api, "previousMonth", default=""))
    try:
        prev_short, prev_long, prev_year = pretty_month(prev_id)
    except ValueError:
        prev_short, prev_long, prev_year = "Previous", "previous month", year

    summary = api.get("summary") or {}
    days = int(first(api, "daysInMonth", default=__import__("calendar").monthrange(year, int(month_id[-2:]))[1]))
    daily_rows = api.get("dailyConsumption") or []
    daily_by_day = {day_num(first(x, "date")): number(first(x, "totalKwh", "kwh", "consumptionKwh", "value")) for x in daily_rows}
    daily_values = [daily_by_day.get(i, 0.0) for i in range(1, days + 1)]
    # Trailing all-zero days are treated as unreported in the chart, not as confirmed zero-use days.
    last_reported_day = max((i for i, v in enumerate(daily_values, 1) if v > 0), default=0)
    if last_reported_day:
        daily_values = [v if i <= last_reported_day else None for i, v in enumerate(daily_values, 1)]

    tariff_rows = api.get("tariffPeriods") or []
    tariff = []
    for row in tariff_rows:
        name = str(first(row, "name", "period", "title", default="")).strip()
        if name.lower() == "total":
            continue
        normalized = "Off-Peak" if "off" in name.lower() else ("Peak" if "peak" in name.lower() else "Normal")
        tariff.append({
            "name": normalized,
            "time": str(first(row, "time", "timeRange", "hours", default="")),
            "kwh": number(first(row, "kwh", "totalKwh", "energyKwh")),
            "cost": number(first(row, "cost", "costInr", "amount")),
            "color": TARIFF_COLORS[normalized],
        })
    # Keep a stable order for the chart, table, and explanatory text.
    tariff.sort(key=lambda x: {"Off-Peak": 0, "Normal": 1, "Peak": 2}.get(x["name"], 3))

    source_rows = api.get("sources") or []
    sources = []
    for row in source_rows:
        name = str(first(row, "name", "source", default=""))
        sources.append({
            "name": name,
            "desc": {"Grid": "Imported from utility", "DG": "Diesel generator", "Solar": "Rooftop solar PV"}.get(name, name),
            "cur": number(first(row, "kwh", "totalKwh", "currentKwh"), None),
            "prev": number(first(row, "previousKwh", "prevKwh"), None),
            "share": number(first(row, "share", "sharePct"), None),
            "color": {"Grid": NAVY, "DG": "#e8a23a", "Solar": "#2f8f6b"}.get(name, NAVY),
        })
    solar = next((s for s in sources if s["name"].lower() == "solar"), {})
    renewable = summary.get("renewable") or {}
    solar_share = first(renewable, "share", default=solar.get("share"))
    if solar and solar_share is not None:
        solar["share"] = number(solar_share)

    demand_obj = api.get("peakDemand") or {}
    demand_rows = demand_obj.get("daily") or []
    demand_by_day = {day_num(first(x, "date")): number(first(x, "peakKVA", "peakKva", "kva", "value")) for x in demand_rows}
    demand = [demand_by_day.get(i, 0.0) for i in range(1, max(demand_by_day.keys(), default=0) + 1)]
    # Do not count missing/future zero readings when calculating demand stats.
    valid_demand = [v for v in demand if v > 0]
    highest = demand_obj.get("highest") or {}
    peak_date = str(first(highest, "date", default=""))
    peak_day = day_num(peak_date, 1)

    shifts_obj = api.get("shifts") or {}
    shift_daily_rows = shifts_obj.get("daily") or []
    shift_map = {day_num(first(x, "date")): x for x in shift_daily_rows}
    shift_names = [("Shift A", "shiftA", "#d9502f", "red", "08:00 AM – 05:00 PM"),
                   ("Shift B", "shiftB", "#e8a23a", "amber", "05:00 PM – 12:40 AM"),
                   ("Shift C", "shiftC", "#2f8f6b", "green", "12:40 AM – 08:00 AM")]
    shift_totals = shifts_obj.get("totals") or []
    shift_total_lookup = {str(first(x, "name", "shift", default="")).lower().replace(" ", "").replace("shift", ""): x for x in shift_totals}
    shifts, shift_daily = [], []
    for name, key, color, cls, times in shift_names:
        vals = [number(first(shift_map.get(i, {}), key, key.lower(), default=0)) for i in range(1, days + 1)]
        shift_daily.append(vals)
        target = shift_total_lookup.get(name.lower().replace(" ", "").replace("shift", ""), {})
        if not target:
            target = next((x for x in shift_totals if str(first(x, "name", "shift", default="")).lower() == name.lower()), {})
        total = number(first(target, "kwh", "totalKwh", default=sum(vals)))
        shifts.append({"name": name, "time": times, "kwh": total, "color": color, "cls": cls,
                       "share": number(first(target, "share", "sharePct"), None),
                       "dailyAverageKwh": number(first(target, "dailyAverageKwh"), total / max(days, 1))})

    equipment_obj = api.get("equipment") or {}
    equipment_rows = equipment_obj.get("items", []) if isinstance(equipment_obj, dict) else equipment_obj
    categories = []
    for row in equipment_rows or []:
        name = str(first(row, "name", "equipment", "category", "title", default="Other"))
        categories.append({"name": name.replace("_", " "), "apiName": name, "kwh": number(first(row, "kwh", "totalKwh", "consumptionKwh")),
                           "color": EQUIPMENT_COLORS.get(re.sub(r"[^a-z]", "", name.lower()), "#8fb1d6")})

    zones_obj = api.get("zones") or {}
    zone_rows = zones_obj.get("items", []) if isinstance(zones_obj, dict) else zones_obj
    cost_centres = []
    for row in zone_rows or []:
        name = str(first(row, "name", "zone", "costCentre", "title", default="Unknown"))
        cur = number(first(row, "kwh", "totalKwh", "consumptionKwh"))
        prev = number(first(row, "previousKwh", "prevKwh"))
        pct = number(first(row, "changePct", "changePercent"), ((cur-prev)/prev*100 if prev else 0))
        cost_centres.append({"name": name, "cur": cur, "prev": prev, "p": pct,
                             "color": ZONE_COLORS.get(name, "#2f8f6b")})

    best_renewable = api.get("bestRenewableDay") or {}
    best_date = str(first(best_renewable, "date", default=""))
    if best_date:
        try:
            best_date = datetime.strptime(best_date, "%Y-%m-%d").strftime("%d %b").lstrip("0")
        except ValueError:
            pass

    recommendations = api.get("recommendations") or []
    insights = api.get("insights") or {}
    trend_insights = insights.get("trend", [])
    tariff_insights = insights.get("tariff", [])
    demand_insights = insights.get("demand", [])
    equipment_insights = insights.get("equipment", [])
    zone_insights = insights.get("zones", [])

    # Existing template JS expects these fields; additional API fields are retained for rendering.
    return {
        "client": "Yamaha Music India Pvt Ltd", "site": "Chennai, Tamil Nadu",
        "generated": (lambda raw: datetime.strptime(str(raw), "%Y-%m-%d").strftime("%d %b %Y") if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(raw)) else str(raw))(first(api, "generatedOn", default=date.today().strftime("%Y-%m-%d"))),
        "period": f"01 – {days:02d} {month_short} {year}",
        "month": month_short, "monthLong": month_long, "year": year,
        "prevMonth": prev_short, "prevMonthLong": prev_long, "prevYear": prev_year, "days": days,
        "total": number(first(summary, "totalKwh", default=sum(v for v in daily_values if v is not None))),
        "prevTotal": number(first(summary, "previousTotalKwh", default=0)),
        "prevDailyAverage": number(first(summary, "previousDailyAverageKwh", default=0)),
        "dailyShape": daily_values,
        "dailyActual": daily_values,
        "summary": summary,
        "tariff": tariff,
        "sources": sources,
        "bestRenewableDay": {"date": best_date or "N/A", "kwh": number(first(best_renewable, "kwh", "solarKwh")), "pct": number(first(best_renewable, "sharePct", "pct", "share"))},
        "renewableTarget": 25,
        "demand": demand,
        "demandValidCount": len(valid_demand),
        "demandAverageApi": number(first(demand_obj, "average", default=(sum(valid_demand)/len(valid_demand) if valid_demand else 0))),
        "demandHighest": {"day": peak_day, "kva": number(first(highest, "peakKVA", "peakKva", default=max(valid_demand or [0])))},
        "demandLowest": {"day": (demand.index(min(valid_demand))+1 if valid_demand else 1), "kva": min(valid_demand or [0])},
        "shifts": shifts, "shiftDaily": shift_daily,
        "categories": categories, "equipmentTotal": number(first(equipment_obj, "totalKwh", default=sum(c["kwh"] for c in categories))) if isinstance(equipment_obj, dict) else sum(c["kwh"] for c in categories),
        "costCentres": cost_centres,
        "zonesTotal": number(first(zones_obj, "totalKwh", default=sum(c["cur"] for c in cost_centres))) if isinstance(zones_obj, dict) else sum(c["cur"] for c in cost_centres),
        "recommendations": recommendations,
        "insights": {"trend": trend_insights, "tariff": tariff_insights, "demand": demand_insights, "equipment": equipment_insights, "zones": zone_insights},
    }


def data_uri(path: Path):
    if not path.exists():
        return ""
    ext = path.suffix.lower()
    mime = "image/png" if ext == ".png" else "image/jpeg" if ext in (".jpg", ".jpeg") else "image/svg+xml"
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def daily_style_header(data: dict, logo_uri: str, yamaha_uri: str) -> str:
    """The daily report's header, used on every page: both logos side by side on the left, title centred,
    details block on the right (its lines left-aligned)."""
    img = lambda uri, alt: f'<img src="{uri}" alt="{alt}" style="height:52px;width:auto;display:block;">' if uri else ""
    return (
        f'<div class="hdr"><div class="hdr-left">{img(logo_uri, "Elements Energy")}'
        f'<div class="logo-client">{img(yamaha_uri, "Yamaha")}</div></div>'
        f'<div class="hdr-title"><h1>Monthly Energy Report</h1><p>{esc(data["monthLong"])} {esc(str(data["year"]))} · '
        f'Insights for a Smarter, More Efficient Tomorrow</p></div>'
        f'<div class="hdr-right"><div class="co">{esc(data["client"])}</div><div>{esc(data["site"])}</div><div>{esc(data["period"])}</div>'
        f'<div>Report Generated on {esc(data["generated"])}</div><div>Generated by: Elements Energy</div></div></div>'
    )


def find_masthead_span(html: str):
    """Locate the smallest element (div/header/section/...) containing both the logo block and the 'Issued' row.

    Works without knowing the wrapper's tag or class name. Returns (start, end) or None.
    """
    issued = html.find('<dt>Issued</dt>')
    if issued < 0:
        raise RuntimeError('Template has no <dt>Issued</dt> row.')
    # The template also holds a logo block inside <template id="runhead-tpl"> earlier in the file,
    # so take the logo block closest *before* the Issued row.
    marker = html.rfind('class="logo-elements"', 0, issued)
    if marker < 0:
        raise RuntimeError('Template has no class="logo-elements" block before the Issued row.')
    lo, hi = min(marker, issued), max(marker, issued)
    open_re = re.compile(r'<(div|header|section|article|aside|nav|table)\b[^>]*>', re.I)
    for m in reversed(list(open_re.finditer(html, 0, lo))):   # nearest enclosing element first
        name = m.group(1).lower()
        same = re.compile(rf'<(/?){name}\b[^>]*>', re.I)
        depth, end = 0, None
        for t in same.finditer(html, m.start()):
            depth += -1 if t.group(1) else 1
            if depth == 0:
                end = t.end()
                break
        if end is not None and end > hi:
            return m.start(), end
    return None


def patch_template(html: str, data: dict) -> str:
    # Replace the static demo data with the API-derived data, safely JSON-encoded.
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html, count = re.subn(r"const D = \{.*?\n\};", f"const D = {payload};", html, count=1, flags=re.S)
    if count != 1:
        raise RuntimeError("Could not locate the REPORT DATA object (const D = {...}) in the HTML template.")

    # Replace the top masthead (logos + meta) with the daily report's header design.
    logo = data_uri(BASE_DIR / "logo-full.png")
    yamaha = data_uri(BASE_DIR / "yamaha.jpeg")
    span = find_masthead_span(html)
    if span is None:
        raise RuntimeError("Could not locate the masthead (logo-elements + Issued row) in the HTML template.")
    header = daily_style_header(data, logo, yamaha)
    html = html[:span[0]] + header + html[span[1]:]

    # Pages 2 and 3 get exactly the same header. The hidden .pg keeps the template's page-number script working;
    # page numbers are shown in each page's footer.
    html, n_head = re.subn(r'<template id="runhead-tpl">.*?</template>',
                           lambda m: f'<template id="runhead-tpl"><div>{header}<div class="pg" hidden></div></div></template>',
                           html, count=1, flags=re.S)
    if n_head != 1:
        raise RuntimeError("Could not locate the page 2/3 header template (runhead-tpl) in the HTML template.")

    # Footer: replace the Elements Energy tagline/contact with the website.
    html, n_foot = re.subn(r'<div class="footer-bar">.*?elements\.energy</div>\s*</div>',
                           '<div class="footer-bar"><div class="fb-title">https://ym.elementsenergies.com</div>'
                           '<div class="fb-sub">support@elementsenergies.com</div></div>', html, count=1, flags=re.S)
    if n_foot != 1:
        raise RuntimeError("Could not locate the footer bar in the HTML template.")

    # Demand graph wrapper and a top-right legend.
    html = html.replace('<div id="chart-demand"></div>', '''<div class="demand-chart-wrap">
      <div class="demand-legend"><span><i class="line"></i> Daily maximum</span><span><i class="line avg-line"></i> Average</span><span><i class="dot" style="background:var(--peak)"></i> Maximum</span><span><i class="dot" style="background:var(--normal)"></i> Minimum</span></div>
      <div id="chart-demand"></div></div>''')

    # Styling changes are additive so the HTML layout remains otherwise intact.
    style_add = r'''
    :root{--navy:#0E5C54;--navy-dark:#0a4540;}
    .title-block{display:none !important}
    /* header: the daily report's design on every page (details lines left-aligned) */
    .hdr{display:flex;align-items:flex-start;justify-content:space-between;border-bottom:3px solid var(--navy);padding-bottom:14px;margin-bottom:20px;gap:16px;}
    .hdr-left{display:flex;align-items:center;gap:14px;}
    .hdr .logo-client{display:flex;flex-direction:column;align-items:flex-start;border-left:1px solid var(--border);padding-left:14px;}
    .hdr-title{text-align:center;flex:1;}
    .hdr-title h1{margin:0;font-size:26px;color:var(--navy);font-weight:800;letter-spacing:.01em;}
    .hdr-title p{margin:2px 0 0;font-size:12.5px;color:var(--muted);}
    .hdr-right{text-align:left;font-size:12px;color:#33465c;min-width:230px;}
    .hdr-right .co{font-weight:700;color:var(--navy);font-size:13px;}
    .hdr-right div{margin-top:2px;}
    /* page 1: the KPI band's own top rule sits right under the header, so drop the header's line there */
    .page:first-of-type .hdr{border-bottom:none;padding-bottom:0;}
    .shift-stack rect{shape-rendering:crispEdges}
    .grid-tariff{align-items:stretch}.tariff-insight-panel{display:flex;flex-direction:column;height:100%}
    .tariff-insight-panel #tariff-insights{display:flex;flex-direction:column;justify-content:space-between;flex:1}
    .grid-2{align-items:stretch}.category-insight-panel{display:flex;flex-direction:column;height:100%}
    .category-insight-panel #category-insights{display:flex;flex-direction:column;justify-content:space-between;flex:1}
    .demand-chart-wrap{position:relative;padding-top:27px}.demand-legend{position:absolute;right:0;top:0;display:flex;gap:13px;align-items:center;justify-content:flex-end;flex-wrap:wrap;font-size:10.5px;color:#33465c}
    .demand-legend span{display:inline-flex;align-items:center;gap:5px}.demand-legend .line{border-top:2px solid var(--offpeak);width:16px}.demand-legend .avg-line{border-top:2px dashed var(--navy)}
    .ins .n{flex-shrink:0}.footer-bar{background:var(--navy)}
    '''
    html = html.replace('</style>', style_add + '\n</style>', 1)
    # Turn each insights column's wrapper <div> into a flex column so it stretches to the
    # height of the left-hand column (regex: the old exact-string match never matched the indentation).
    html, n1 = re.subn(r'<div>(\s*)<div class="sub-h">What the split tells us</div>',
                       r'<div class="tariff-insight-panel">\1<div class="sub-h">What the split tells us</div>', html, count=1)
    html, n2 = re.subn(r'<div>(\s*)<div class="sub-h">Category insights</div>',
                       r'<div class="category-insight-panel">\1<div class="sub-h">Category insights</div>', html, count=1)
    if n1 != 1 or n2 != 1:
        raise RuntimeError("Could not wrap the tariff/category insight columns in the HTML template.")

    # Preserve API daily readings (do not rescale or invent values).
    html = html.replace("const C={navy:'#1b3a5c'", "const C={navy:'#0E5C54'")
    html = html.replace('const daily=scaleTo(D.dailyShape,D.total);', 'const daily=D.dailyActual || D.dailyShape;')
    html = re.sub(r'height="\$\{\(h-1\)\.toFixed\(1\)\}"', 'height="${h.toFixed(1)}"', html, count=1)
    html = html.replace('    <div class="kv"><span>Shift A to Shift C ratio</span><b>${f1(D.shifts[0].kwh/D.shifts[2].kwh)} : 1</b></div>\n', '')
    html = re.sub(r'\s*if\(up\) s\+=`<rect x="0" y="\$\{y-4\}" width="\$\{W\}" height="\$\{rowH\}" fill="#fdece5" opacity="0\.6"/>`;\n', '\n', html, count=1)
    html = html.replace('const dailyAvg=D.total/D.days, prevAvg=D.prevTotal/D.days;', 'const dailyAvg=numberSafe(D.total/D.days), prevAvg=D.prevDailyAverage || D.prevTotal/D.days;')
    html = html.replace('const demMax=Math.max(...D.demand), demMin=Math.min(...D.demand), demAvg=sum(D.demand)/D.days;',
                        'const demandValid=D.demand.filter(v=>v>0); const demMax=Math.max(...demandValid,0), demMin=Math.min(...(demandValid.length?demandValid:[0])), demAvg=D.demandAverageApi || (demandValid.length?sum(demandValid)/demandValid.length:0);')
    html = html.replace('const demMaxDay=D.demand.indexOf(demMax)+1, demMinDay=D.demand.indexOf(demMin)+1;',
                        'const demMaxDay=(D.demandHighest&&D.demandHighest.day)||D.demand.indexOf(demMax)+1, demMinDay=(D.demandLowest&&D.demandLowest.day)||D.demand.indexOf(demMin)+1;')
    html = html.replace('const cats=[...D.categories].sort((a,b)=>b.kwh-a.kwh), catTotal=sum(cats.map(c=>c.kwh));',
                        'const cats=[...D.categories].sort((a,b)=>b.kwh-a.kwh), catTotal=D.equipmentTotal || sum(cats.map(c=>c.kwh));')
    html = html.replace('const cc=D.costCentres.map(([name,cur,prev])=>({name,cur,prev,p:pc(cur-prev,prev)})).sort((a,b)=>b.cur-a.cur);',
                        'const cc=D.costCentres.map(c=>Array.isArray(c)?({name:c[0],cur:c[1],prev:c[2],p:pc(c[1]-c[2],c[2]),color:"#2f8f6b"}):c).sort((a,b)=>b.cur-a.cur);')
    html = html.replace('const shiftTotal=sum(D.shifts.map(s=>s.kwh));', 'const shiftTotal=sum(D.shifts.map(s=>s.kwh));')
    html = html.replace('const solar=D.sources.find(s=>s.name===\'Solar\');', 'const solar=D.sources.find(s=>s.name===\'Solar\') || {share:null};')
    # Helper for safe average arithmetic used by the replacement above.
    html = html.replace('const sum=a=>a.reduce((x,y)=>x+y,0);', 'const sum=a=>a.reduce((x,y)=>x+y,0); const numberSafe=n=>Number.isFinite(n)?n:0;')
    html = html.replace('const set=(id,h)=>document.getElementById(id).innerHTML=h;', r'''const set=(id,h)=>document.getElementById(id).innerHTML=h;
const escHtml=v=>String(v??'').replace(/[&<>\"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',"'":'&#39;'}[c]));
const renderInsightRows=(items, fallback=[]) => (items&&items.length?items:fallback).map((i,n)=>`<div class="ins"><div class="n" style="background:${i.color||(cats.find(c=>String(i.title||'').toLowerCase().replace(/[^a-z]/g,'').includes(String(c.name||'').toLowerCase().replace(/[^a-z]/g,'')))||{}).color||C.navy}">${String(i.rank??n+1).padStart(2,'0')}</div><div><b>${escHtml(i.title||i.tag||'Insight').replace(/_/g,' ')}</b><span>${escHtml(i.detail||i.evidence||'').replace(/_/g,' ')}</span></div></div>`).join('');
const renderInsightCards=(items, tags=[]) => (items||[]).map((i,n)=>`<div class="topped ${['red','blue','green','amber'][n%4]}"><div class="lab">${escHtml(i.tag||(tags[n]?String(n+1).padStart(2,'0')+' · '+tags[n]:`Insight ${n+1}`))}</div><div class="head">${escHtml(i.title||'')}</div><p>${escHtml(i.detail||i.evidence||'')}</p></div>`).join('');''')

    # Category bars and their insight circles use the category's exact assigned colour.
    html = html.replace('const col=i=>i<2?C.navy:i<4?C.normal:\'#8fb1d6\';', 'const col=i=>cats[i].color || C.off;')
    html = html.replace('<div class="ins"><div class="n">01</div><div><b>${cats[0].name}', '<div class="ins"><div class="n" style="background:${cats[0].color}">01</div><div><b>${cats[0].name}')
    html = html.replace('<div class="ins r"><div class="n">02</div><div><b>Two categories', '<div class="ins r"><div class="n" style="background:${cats[1].color}">02</div><div><b>Two categories')
    html = html.replace('<div class="ins b"><div class="n">03</div><div><b>Top four', '<div class="ins b"><div class="n" style="background:${cats[2].color}">03</div><div><b>Top four')
    html = html.replace('<div class="ins g"><div class="n">04</div><div><b>${last.name}', '<div class="ins g"><div class="n" style="background:${last.color}">04</div><div><b>${last.name}')

    # Cost centre bars take their assigned zone colour; prior-period bars remain grey.
    # Cost centre chart: increased = red, decreased = blue (bar, % label and legend all agree).
    html = html.replace('fill="${up?C.peak:C.navy}"/>`;', 'fill="${up?C.peak:C.normal}"/>`;')
    html = html.replace('weight:700,fill:up?C.peak:C.off}', 'weight:700,fill:up?C.peak:C.normal}')
    html = html.replace('<span><i class="sq" style="background:var(--navy)"></i><span data-f="monthLabel"></span></span>',
                        '<span><i class="sq" style="background:var(--normal)"></i>Decreased vs previous month</span>')

    # Use the real daily shift data rather than synthesizing scaled shapes.
    # Regex (whitespace-tolerant): the old exact-string match silently failed on indentation,
    # leaving D.shiftShape undefined -> JS TypeError -> every section after the shift chart was blank.
    html, n_shift = re.subn(
        r"const flat=D\.shiftShape\.map\(.*?\);\s*const series=D\.shifts\.map\(.*?\);",
        lambda m: "const series=D.shiftDaily && D.shiftDaily.length ? D.shiftDaily : D.shifts.map(s=>scaleTo(D.dailyShape,s.kwh));",
        html, count=1, flags=re.S)
    if n_shift != 1:
        raise RuntimeError("Could not patch the shift-series block in the HTML template.")
    # Lowest day must ignore unreported (null) days, otherwise indexOf(0) returns -1 and the note shows NaN.
    html, n_lo = re.subn(
        r"hiDay=daily\.indexOf\(Math\.max\(\.\.\.daily\)\)\+1,\s*loDay=daily\.indexOf\(Math\.min\(\.\.\.daily\)\)\+1;",
        "reported=daily.filter(v=>v!==null), hiDay=daily.indexOf(Math.max(...reported))+1, loDay=daily.indexOf(Math.min(...reported))+1;",
        html, count=1)
    if n_lo != 1:
        raise RuntimeError("Could not patch the highest/lowest-day line in the HTML template.")

    # Update month labels that were hard-coded in the original sample template.
    html = html.replace('T(x0+(x1-x0)/2,H-2,`AUG`', 'T(x0+(x1-x0)/2,H-2,`${D.month.toUpperCase()}`')
    html = html.replace('T(x0+(x1-x0)/2,H-2,`Aug`', 'T(x0+(x1-x0)/2,H-2,`${D.month}`')

    # Render insight and recommendation copy supplied by the API instead of demo text.
    def replace_js_set(source, set_name, expression):
        pattern = rf"set\('{re.escape(set_name)}',`.*?`\);"
        return re.sub(pattern, lambda m: f"set('{set_name}',{expression});", source, count=1, flags=re.S)

    # Numbered circles take the same colours as the tariff legend: Off-Peak green, Normal amber, Peak red.
    html = replace_js_set(html, 'tariff-insights',
        "renderInsightRows((D.insights.tariff||[]).map(i=>{const t=String(i.title||'').toLowerCase();"
        # word the Normal insight the same way as the Peak / Off-Peak ones
        "if(t.startsWith('normal')&&normT){i={...i,title:`Normal usage is ${f1(normT.kwh)} kWh (${f1(pc(normT.kwh,tKwh))}%)`,"
        "detail:`and it contributes ${f1(pc(normT.cost,tCost))}% of the total cost.`};}"
        "return {...i,color:t.includes('off-peak')||t.includes('off peak')?'#16A34A':t.includes('peak')?'#DC2626':t.includes('normal')?'#D97706':C.navy};}))")
    html = replace_js_set(html, 'demand-insights', "renderInsightCards(D.insights.demand,['Highest demand','Demand build-up','Post-peak profile'])")
    html = replace_js_set(html, 'category-insights', 'renderInsightRows(D.insights.equipment)')
    html = replace_js_set(html, 'cost-insights',
        "renderInsightCards([...(D.insights.zones||[]),...((D.insights.zones||[]).length<4?ccExtra:[])].slice(0,4),"
        "['Against the trend','Concentration','Broad reduction','Largest relative drop'])")
    # The API returns 3 recommendations; the template design has 4. Add the renewables one from the
    # report's own solar figures when the API doesn't supply it.
    recommendation_js = ("const recs=[...(D.recommendations||[])];"
        "if(recs.length<4&&!recs.some(r=>String(r.tag||'').toLowerCase().includes('renew'))&&solar&&solar.share!=null){"
        "recs.push({rank:recs.length+1,tag:'Renewables',title:`Close the gap to ${D.renewableTarget}% solar`,"
        "evidence:`${f1(solar.share)}% this month, best day ${D.bestRenewableDay.pct}% on ${D.bestRenewableDay.date}`,"
        "detail:'Assess additional rooftop capacity and shift flexible daytime loads into solar generation hours to raise self-consumption.'});}"
        "set('recommendations',recs.map((r,i)=>`<div class=\"rec\"><div class=\"rn ${['red','blue','amber','green'][i%4]}\">${String(r.rank??i+1).padStart(2,'0')}</div><div><div class=\"tag\">${escHtml(r.tag||'Recommendation')}</div><h3>${escHtml(r.title||'')}</h3><div class=\"evidence\">${escHtml(r.evidence||'')}</div><p>${escHtml(r.detail||'')}</p></div></div>`).join(''));")
    html = re.sub(r"set\('recommendations',`.*?`\);", lambda m: recommendation_js, html, count=1, flags=re.S)

    # Keep the report template's original visual structure and headings.
    return html


def load(month: str, json_path: str | None):
    """Load a saved API response or request the monthly report from the API."""
    if json_path:
        path = Path(json_path)
        if not path.is_file():
            raise FileNotFoundError(f"JSON payload not found: {path}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in {path} at line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc
    else:
        token = os.environ.get("REPORT_API_TOKEN", "").strip() or API_TOKEN
        if not token:
            raise RuntimeError(
                "REPORT_API_TOKEN is not set. In Windows CMD, run:\n"
                '  set REPORT_API_TOKEN=YOUR_BEARER_TOKEN\n'
                "Then run this script again."
            )
        try:
            response = requests.get(
                API_URL,
                params={"month": month},
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                timeout=90,
            )
        except requests.RequestException as exc:
            raise RuntimeError(f"Could not reach the monthly API: {type(exc).__name__}: {exc}") from exc

        if not response.ok:
            body = (response.text or "").strip()
            raise RuntimeError(
                f"Monthly API returned HTTP {response.status_code} {response.reason}. "
                f"Response body: {body[:1000] or '<empty>'}"
            )
        try:
            payload = response.json()
        except requests.exceptions.JSONDecodeError as exc:
            body = (response.text or "").strip()
            raise RuntimeError(
                f"Monthly API returned HTTP {response.status_code}, but its response was not valid JSON. "
                f"Content-Type: {response.headers.get('Content-Type', '<missing>')}; "
                f"body: {body[:1000] or '<empty>'}"
            ) from exc

    if not isinstance(payload, dict):
        raise RuntimeError(
            f"Expected a JSON object from the monthly API/payload, got {type(payload).__name__}: "
            f"{str(payload)[:300]}"
        )
    # Validate that this payload is for the requested month when the API includes a month field.
    actual_month = str(payload.get("month", ""))
    if actual_month and actual_month != month:
        raise RuntimeError(f"Requested month {month}, but payload contains month {actual_month}.")
    return payload


def main():
    parser = argparse.ArgumentParser(
        description="Build the Yamaha Monthly Energy Report PDF from GET /api/reports/monthly."
    )
    parser.add_argument("month", help="Reporting month in YYYY-MM format, e.g. 2026-08")
    parser.add_argument("--json", dest="json_path", help="Use a saved API JSON response (offline mode)")
    parser.add_argument("--keep-html", action="store_true", help="Keep the generated HTML next to the PDF")
    args = parser.parse_args()

    try:
        month_dt = datetime.strptime(args.month, "%Y-%m")
    except ValueError as exc:
        raise ValueError("Month must be YYYY-MM, for example 2026-08") from exc
    if not 1 <= month_dt.month <= 12:
        raise ValueError("Month must be between 01 and 12")

    if not TEMPLATE_PATH.is_file():
        raise FileNotFoundError(
            f"Template not found: {TEMPLATE_PATH}\n"
            "Keep Yamaha_Monthly_Energy_Report_Optimized.html beside this script."
        )

    api = load(args.month, args.json_path)
    data = make_report_data(api)
    template = TEMPLATE_PATH.read_text(encoding="utf-8")
    html = patch_template(template, data)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    month_file = args.month
    html_path = OUTPUT_DIR / f"Yamaha_Monthly_Energy_Report_{month_file}.html"
    pdf_path = OUTPUT_DIR / f"Yamaha_Monthly_Energy_Report_{month_file}.pdf"
    html_path.write_text(html, encoding="utf-8")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is not installed. Run: python -m pip install playwright requests"
        ) from exc

    try:
        from pypdf import PdfWriter, PdfReader
    except ImportError as exc:
        raise RuntimeError(
            "The report preserves the HTML page dimensions by merging individually-sized PDF pages. "
            "Install the required dependency with: python -m pip install pypdf"
        ) from exc

    try:
        with sync_playwright() as p:
            chromium_path = os.getenv("CHROMIUM_PATH", "").strip()
            if not chromium_path and Path("/usr/bin/chromium").is_file():
                chromium_path = "/usr/bin/chromium"
            browser = p.chromium.launch(executable_path=chromium_path or None, args=["--no-sandbox"] if chromium_path else None)
            try:
                # The HTML template is designed as three 1200px-wide web pages, not A4.
                # Render each .page at its actual CSS dimensions so Chromium does not
                # shrink/reflow the grids or split a template page across multiple sheets.
                page = browser.new_page(viewport={"width": 1200, "height": 1800}, device_scale_factor=1)
                page.set_content(html_path.read_text(encoding="utf-8"), wait_until="networkidle")
                page.emulate_media(media="print")
                page.wait_for_function("document.querySelectorAll('.page').length === 3")
                page_count = page.locator(".page").count()
                rendered_parts = []
                for index in range(page_count):
                    page.evaluate("""(selected) => {
                      document.querySelectorAll('.page').forEach((el, i) => {
                        el.style.display = i === selected ? 'block' : 'none';
                        if (i === selected) {
                          el.style.width = '1200px';
                          el.style.maxWidth = '1200px';
                          el.style.margin = '0';
                        }
                      });
                    }""", index)
                    dimensions = page.locator(".page").nth(index).evaluate(
                        "el => ({width: Math.ceil(el.getBoundingClientRect().width), height: Math.ceil(el.getBoundingClientRect().height)})"
                    )
                    part_path = OUTPUT_DIR / f".{month_file}_monthly_page_{index + 1}.pdf"
                    page.pdf(
                        path=str(part_path),
                        width=f"{dimensions['width']}px",
                        height=f"{dimensions['height']}px",
                        print_background=True,
                        prefer_css_page_size=False,
                        display_header_footer=False,
                        margin={"top": "0px", "right": "0px", "bottom": "0px", "left": "0px"},
                        page_ranges="1",
                    )
                    rendered_parts.append(part_path)

                writer = PdfWriter()
                for part_path in rendered_parts:
                    reader = PdfReader(str(part_path))
                    writer.add_page(reader.pages[0])
                with pdf_path.open("wb") as output:
                    writer.write(output)
                for part_path in rendered_parts:
                    try:
                        part_path.unlink()
                    except OSError:
                        pass
            finally:
                browser.close()
    except Exception as exc:
        raise RuntimeError(
            f"PDF rendering failed ({type(exc).__name__}): {exc}\n"
            "If Chromium is missing, run: python -m playwright install chromium\n"
            f"The generated HTML has been retained for inspection: {html_path}"
        ) from exc

    if not args.keep_html:
        try:
            html_path.unlink()
        except OSError:
            pass

    print(f"PDF: {pdf_path}")
    if args.keep_html:
        print(f"HTML: {html_path}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR ({type(exc).__name__}): {exc}", file=sys.stderr)
        traceback.print_exc()
        sys.exit(1)
