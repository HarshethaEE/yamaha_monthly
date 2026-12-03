"""
generate_report_yamaha_harmonics_weekly.py
Yamaha Weekly Harmonics and Power Monitoring Report (2 pages, A4), built like the other Yamaha report scripts:
Python writes the page from the API response; the stylesheet comes from Weekly_Harmonics_and_Power_Monitoring_Report_v4.html.

Data: GET https://ym.elementsenergies.com/api/reports/weekly-harmonics?start=YYYY-MM-DD
(bearer token: REPORT_API_TOKEN, else the token in generate_report_yamaha.py).
Limits, statuses and text are all read from the response - nothing is hardcoded from the sample.

Usage:
    python generate_report_yamaha_harmonics_weekly.py 2026-11-16                    # week starting 16 Nov, from the API
    python generate_report_yamaha_harmonics_weekly.py 2026-11-16 --json week.json   # saved API response
    python generate_report_yamaha_harmonics_weekly.py 2026-11-16 --no-pdf           # HTML only
The date (YYYY-MM-DD, first shift-day of the week; send a Monday) is required.

Needs Weekly_Harmonics_and_Power_Monitoring_Report_v4.html, generate_report_yamaha.py, logo-full.png and yamaha.jpeg beside it.
"""
import os, re, sys, json, argparse
from datetime import datetime
from pathlib import Path
from html import escape as esc

from generate_report_yamaha import OUT_DIR, API_TOKEN, img

TEMPLATE = Path(__file__).with_name("Weekly_Harmonics_and_Power_Monitoring_Report_v4.html")
API_URL = os.getenv("REPORT_HARMONICS_API_URL", "https://ym.elementsenergies.com/api/reports/weekly-harmonics")
DASH = "—"
TITLE = "Weekly Harmonics and Power Monitoring Report"


# ── formatting ────────────────────────────────────────────────────────────────
def thd(v):   # THD shown to 1 dp, like the sample
    return DASH if v is None else f"{v:.1f}"

def pf(v):
    return DASH if v is None else f"{v:.2f}"

def whole(v):
    return DASH if v is None else f"{v:,.0f}"

def signed(v, fmt="{:.1f}"):
    if v is None:
        return DASH
    return ("+" if v >= 0 else "−") + fmt.format(abs(v))

def day(iso, f="%d %b %Y"):
    return datetime.fromisoformat(iso).strftime(f)


# ── data ──────────────────────────────────────────────────────────────────────
def fetch(start):
    import requests
    tok = os.environ.get("REPORT_API_TOKEN", "").strip() or API_TOKEN
    try:   # an uncached week takes a few seconds; repeats are served from the cache
        r = requests.get(API_URL, params={"start": start}, headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"}, timeout=120)
    except requests.RequestException as exc:
        sys.exit(f"Could not reach the weekly harmonics API: {type(exc).__name__}: {exc}")
    if not r.ok:
        sys.exit(f"Weekly harmonics API {r.status_code} {r.reason}: {r.text[:500]}")
    try:
        return r.json()
    except ValueError:
        sys.exit(f"Weekly harmonics API returned non-JSON ({r.headers.get('Content-Type')}): {r.text[:500]}")


# ── status helpers ────────────────────────────────────────────────────────────
COMPLIANCE = {"compliant": ("ok", "✓ Compliant"), "non_compliant": ("hi", "! Non-compliant")}
DEMAND = {"above_threshold": ("hi", "! Above threshold"), "watch": ("wa", "▲ Watch"), "ok": ("ok", "✓ OK")}

def status_cell(status):
    cls, txt = COMPLIANCE.get(status) or DEMAND.get(status) or ("", "No data")
    return f'<td class="{cls}">{txt}</td>' if cls else f'<td style="color:#8795a2">{txt}</td>'

def kpi(label, value, sub, s_cls, s_txt, s_small=""):
    small = f"<small>{s_small}</small>" if s_small else ""
    style = "" if s_cls else ' style="background:#f1f4f7;color:#8795a2"'
    return (f'<article class="kpi"><div class="in"><div class="l">{label}</div><div class="v">{value}</div><div class="p">{sub}</div></div>'
            f'<div class="s {s_cls}"{style}>{s_txt}{small}</div></article>')


# ── charts ────────────────────────────────────────────────────────────────────
def trend_svg(trend, lim_v, lim_i):
    days = [datetime.fromisoformat(t["date"]).strftime("%d-%b") for t in trend]
    vals = [t["currentThd"] for t in trend if t["currentThd"] is not None] + [t["voltageThd"] for t in trend if t["voltageThd"] is not None]
    top = max(vals + [lim_i, lim_v]) * 1.2
    step = 2 if top <= 12 else 4 if top <= 24 else 5 if top <= 30 else 10
    top = step * -(-top // step)
    x0, x1, y0, y1 = 62, 617, 16, 222
    Y = lambda v: y1 - (v / top) * (y1 - y0)
    X = lambda i: x0 + (x1 - x0) * (i + .5) / len(trend)
    s = '<g font-family="Arial" font-size="12" fill="#111">'
    v = 0
    while v <= top + 1e-9:
        s += f'<line x1="{x0}" x2="{x1}" y1="{Y(v):.1f}" y2="{Y(v):.1f}" stroke="#e3e9ef"/><text x="53" y="{Y(v)+4:.1f}" text-anchor="end">{v:.1f}</text>'
        v += step
    s += '<text x="16" y="120" transform="rotate(-90 16 120)" text-anchor="middle" font-weight="700">THD (%)</text></g>'
    s += f'<rect x="{x0}" y="{Y(top):.1f}" width="{x1-x0}" height="{Y(lim_i)-Y(top):.1f}" fill="#fff0ee" opacity=".7"/>'
    for lim in (lim_v, lim_i):
        s += (f'<line x1="{x0}" x2="{x1}" y1="{Y(lim):.1f}" y2="{Y(lim):.1f}" stroke="#f02d2d" stroke-width="2" stroke-dasharray="8 5"/>'
              f'<text x="{x1-4}" y="{Y(lim)-5:.1f}" text-anchor="end" font-size="11" font-weight="700" fill="#d92121" font-family="Arial">{lim:g}% limit</text>')

    def line(key, col):   # a day with no readings leaves a gap
        out, run = "", []
        pts = [(X(i), Y(t[key]), t[key]) if t[key] is not None else None for i, t in enumerate(trend)]
        for p in pts + [None]:
            if p is None:
                if len(run) > 1:
                    out += f'<polyline fill="none" stroke="{col}" stroke-width="3.5" stroke-linejoin="round" points="{" ".join(f"{x:.1f},{y:.1f}" for x, y, _ in run)}"/>'
                run = []
            else:
                run.append(p)
        for p in pts:
            if p:
                x, y, v = p
                out += (f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5" fill="#fff" stroke="{col}" stroke-width="3.5"/>'
                        f'<text x="{x:.1f}" y="{y-9:.1f}" text-anchor="middle" font-size="10.5" font-weight="700" fill="#111" font-family="Arial">{v:.1f}</text>')
        return out
    s += line("voltageThd", "#075bd7") + line("currentThd", "#ff8200")
    s += '<g font-family="Arial" font-size="12" font-weight="700" text-anchor="middle" fill="#111">' + "".join(
        f'<text x="{X(i):.1f}" y="244">{d}</text>' for i, d in enumerate(days)) + "</g>"
    s += (f'<g font-family="Arial" font-size="12" font-weight="700" fill="#18222d">'
          f'<line x1="95" x2="118" y1="274" y2="274" stroke="#075bd7" stroke-width="4"/><text x="124" y="278">Voltage THD</text>'
          f'<line x1="240" x2="263" y1="274" y2="274" stroke="#ff8200" stroke-width="4"/><text x="269" y="278">Current THD</text>'
          f'<line x1="390" x2="413" y1="274" y2="274" stroke="#f02d2d" stroke-width="2" stroke-dasharray="7 4"/><text x="419" y="278">Limits ({lim_v:g}% / {lim_i:g}%)</text></g>')
    return f'<svg viewBox="0 0 650 290" role="img" aria-label="Daily voltage and current THD with limits">{s}</svg>'


def phase_bars(ci):
    vals = [ci[p] for p in "ABC" if ci[p] is not None]
    scale = max(vals + [ci["limit"]]) * 1.25
    out = ""
    for p in "ABC":
        v = ci[p]
        if v is None:
            out += f'<div style="display:grid;grid-template-columns:14mm 1fr;align-items:center;font-size:7.6pt;font-weight:700"><span>Phase {p}</span><span style="color:#8795a2">No data</span></div>'
            continue
        over = v > ci["limit"]
        out += (f'<div style="display:grid;grid-template-columns:14mm 1fr;align-items:center;font-size:7.6pt;font-weight:700"><span>Phase {p}</span>'
                f'<div class="bar"><i class="{"over" if over else ""}" style="width:{v/scale*100:.1f}%"></i><b style="color:{"#d92121" if over else "#111"}">{v:.1f}%</b>'
                f'<em style="left:{ci["limit"]/scale*100:.1f}%"></em></div></div>')
    return out


# ── build ─────────────────────────────────────────────────────────────────────
def build(d):
    L, H = d["limits"], d["highlights"]
    vt, ct, pfh, pk = H["voltageThd"], H["currentThd"], H["powerFactor"], H["peakDemand"]
    period = f'{day(d["start"])} – {day(d["endDate"])} ({d["days"]} days)'
    short_period = f'{day(d["start"], "%d %b")} – {day(d["endDate"])}'

    header = f'''<header class="hd">
    <div class="logo">{img("logo-full.png", 60)}</div>
    <div class="logo">{img("yamaha.jpeg", 60)}</div>
    <div class="heading"><h1>Weekly Harmonics and<br>Power Monitoring Report</h1><div class="tag">Insights for a Smarter, More Efficient Tomorrow</div></div>
    <div class="meta"><div class="c">Yamaha Music India Pvt Ltd</div><div>Reporting Period: {period}</div><div>Report Generated: {day(d["generatedOn"])}</div><div>Prepared by: Elements Energy</div></div>
  </header>'''

    action = d.get("status") == "action_required"
    banner = (f'<div class="banner"{"" if action else ' style="background:var(--gbg);border-color:#a8d5b0;grid-template-columns:1fr"'}>'
              + ('<div class="badge">ACTION<br>REQUIRED</div>' if action else "")
              + f'<p><b>Executive summary:</b> {esc(d.get("executiveSummary") or "")}</p></div>')

    # 1. key highlights
    phases = ct.get("phasesAboveLimit") or []
    ph_txt = "All 3 phases" if len(phases) == 3 else ("Phase " + ", ".join(phases)) if phases else "No phase above limit"
    days_txt = f'{ct.get("daysAboveLimit", 0)} of {ct.get("daysWithData", 0)} days'
    ct_sub = (f'Limit ≤ {ct["limit"]:g}% · Exceeds by {ct["exceedBy"]:.1f} pts' if ct.get("exceedBy") is not None
              else f'Limit ≤ {ct["limit"]:g}%' + (f' · Headroom {ct["limit"]-ct["value"]:.1f} pts' if ct["value"] is not None else ""))
    vt_cls = {"compliant": ("g", "✓ Within Limit"), "non_compliant": ("r", "! Above Limit")}.get(vt["status"], ("", "No data"))
    ct_cls = {"compliant": ("g", "✓ Within Limit"), "non_compliant": ("r", "! Above Limit")}.get(ct["status"], ("", "No data"))
    pf_cls = {"compliant": ("g", "✓ Acceptable"), "non_compliant": ("r", "! Below Limit")}.get(pfh["status"], ("", "No data"))
    pk_cls = {"above_threshold": ("r", "Above threshold"), "watch": ("a", "Watch trend"), "ok": ("g", "OK")}.get(pk["status"], ("", "No data"))
    pk_arrow = (f'{"▲" if pk["changePct"] >= 0 else "▼"} {abs(pk["changePct"]):.1f}% vs previous week' if pk.get("changePct") is not None else "No previous-week data")
    pf_val = DASH if pfh["value"] is None else f'{pf(pfh["value"])} {pfh.get("character") or ""}'.strip()
    kpis = (kpi("Voltage THD", f'{thd(vt["value"])} %', f'Limit ≤ {vt["limit"]:g}%' + (f' · Headroom {vt["headroom"]:.1f} pts' if vt.get("headroom") is not None else ""), *vt_cls)
            + kpi("Current THD", f'{thd(ct["value"])} %', ct_sub, *ct_cls, f"{ph_txt} · {days_txt}" if ct["status"] else "")
            + kpi("Power Factor", pf_val, f'Limit ≥ {pfh["limit"]:.2f}' + (f' · Prev. week {pf(pfh["previous"])}' if pfh.get("previous") is not None else ""), *pf_cls,
                  f'Margin {pf(pfh["margin"])}' if pfh.get("margin") is not None else "")
            + kpi("Peak Demand", f'{whole(pk["kva"])} kVA', f'Prev. week {whole(pk["previousKva"])} kVA' if pk.get("previousKva") is not None else f'Contracted {whole(pk["contractedKva"])} kVA',
                  pk_cls[0], pk_arrow, pk_cls[1]))

    # 2. compliance scorecard
    crow = ""
    for i, r in enumerate(d["compliance"]["rows"]):
        m = r.get("margin")
        if "kVA" == r.get("unit"):
            measured, margin = f'{whole(r["measured"])} kVA', (DASH if m is None else f'{signed(m, "{:,.0f}")} kVA vs prev. week')
        elif r.get("unit") == "%":
            measured, margin = f'{thd(r["measured"])} %', (DASH if m is None else f'{signed(m)} pts')
        else:   # power factor
            measured, margin = (DASH if r["measured"] is None else f'{pf(r["measured"])} {r.get("unit") or ""}'.strip()), signed(m, "{:.2f}")
        crow += f'<tr><td>{esc(r["parameter"])}</td><td>{measured}</td><td>{esc(r["limitText"])}</td><td>{margin}</td>{status_cell(r["status"])}</tr>'
    comp = d["compliance"]

    # 3. phase-wise
    def prow(name, p):
        cells = "".join(f'<td class="{"hi" if p[x] is not None and p[x] > p["limit"] else ""}">{thd(p[x])}</td>' for x in "ABC")
        st = {"compliant": '<td class="ok">✓ OK</td>', "non_compliant": '<td class="hi">! High</td>'}.get(p["status"], '<td style="color:#8795a2">No data</td>')
        return f'<tr><td>{name}</td>{cells}<td><b>{thd(p["average"])}</b></td><td>≤ {p["limit"]:g}</td><td>{thd(p["spread"])}</td>{st}</tr>'
    pv, pc = d["phaseWise"]["voltageThd"], d["phaseWise"]["currentThd"]
    ranked = sorted(((x, pc[x]) for x in "ABC" if pc[x] is not None), key=lambda t: -t[1])
    reading = ""
    if ranked:
        word = lambda v: f'{v - pc["limit"]:+.1f} pts {"over" if v > pc["limit"] else "vs"} the limit'
        first, rest = ranked[0], ranked[1:]
        reading = (f'Reading: Phase {first[0]} carries the highest current distortion ({first[1]:.1f}%, {word(first[1])})'
                   + (", followed by " + " and ".join(f'Phase {x} ({v:.1f}%, {v - pc["limit"]:+.1f})' for x, v in rest) if rest else "") + ". ")
        vvals = [(x, pv[x]) for x in "ABC" if pv[x] is not None]
        if vvals:
            reading += (f'Voltage THD ranges {min(v for _, v in vvals):.1f}–{max(v for _, v in vvals):.1f}% across the phases, '
                        f'{"within" if pv["status"] == "compliant" else "against"} its {pv["limit"]:g}% limit.')

    # 4. trend
    tr, ts = d["dailyTrend"], d["trendSummary"]
    have = [t for t in tr if t["currentThd"] is not None]
    over, n = ts.get("daysAboveCurrentLimit", 0), ts.get("daysWithData", 0)
    persist = "Persistent, not transient" if n and over == n else "Within limit all week" if n and over == 0 else f"{over} of {n} days" if n else "No data"
    tnote = ""
    if have:
        hi = max(have, key=lambda t: t["currentThd"]); lo = min(have, key=lambda t: t["currentThd"])
        vv = [t["voltageThd"] for t in tr if t["voltageThd"] is not None]
        tnote = (f'Current THD was above the {L["currentThdPct"]:g}% limit on {"every day" if over == n else f"{over} of {n} days"}; the highest daily value was '
                 f'<b>{hi["currentThd"]:.1f}%</b> on {day(hi["date"], "%d-%b")} and the lowest <b>{lo["currentThd"]:.1f}%</b> on {day(lo["date"], "%d-%b")}.'
                 + (f' Voltage THD stayed between <b>{min(vv):.1f}%</b> and <b>{max(vv):.1f}%</b>, '
                    f'{"well below" if max(vv) < L["voltageThdPct"] else "against"} its {L["voltageThdPct"]:g}% limit.' if vv else ""))
        missing = len(tr) - len(have)
        if missing:
            tnote += f" {missing} day{'s' if missing > 1 else ''} had no readings (gap in the chart)."

    page1 = f'''<section class="page" aria-label="Report page 1">
  {header}
  <section class="sec">{banner}</section>
  <section class="sec"><h2>1. Key Highlights (Weekly Average)</h2><div class="kpis">{kpis}</div></section>
  <section class="sec"><h2>2. Compliance Scorecard</h2>
    <div class="box" style="padding:0;overflow:hidden"><table>
      <thead><tr><th scope="col">Parameter</th><th scope="col">Measured</th><th scope="col">Limit</th><th scope="col">Margin</th><th scope="col">Result</th></tr></thead>
      <tbody>{crow}</tbody></table></div>
    <div class="note"><b>Overall: {comp["met"]} of {comp["total"]} compliance parameters met.</b> Peak demand is tracked as a trend against the {whole(L["demandWatchKva"])} kVA watch level ({whole(L["contractedDemandKva"])} kVA contracted); its margin is the change against the previous week.</div></section>
  <section class="sec"><h2>3. Harmonic Analysis – Phase-wise (Weekly Average)</h2>
    <div class="box" style="padding:0;overflow:hidden"><table>
      <thead><tr><th scope="col" style="width:21%">Parameter</th><th scope="col" style="width:9%">Phase A</th><th scope="col" style="width:9%">Phase B</th><th scope="col" style="width:9%">Phase C</th><th scope="col" style="width:9%">Average</th><th scope="col" style="width:8%">Limit</th><th scope="col" style="width:10%">Max–Min</th><th scope="col" style="width:13%">Status</th></tr></thead>
      <tbody>{prow("Voltage THD (%)", pv)}{prow("Current THD (%)", pc)}</tbody></table></div>
    <div class="box" style="margin-top:2mm"><div style="font-size:7.6pt;font-weight:800;margin-bottom:1mm">Current THD by phase vs {pc["limit"]:g}% limit (dashed line)</div>{phase_bars(pc)}</div>
    {f'<div class="note">{reading}</div>' if reading else ""}</section>
  <div class="footer"><div>{TITLE}</div><div class="rule"></div><div>Page 1 of 2</div></div>
</section>'''

    # 5. power monitoring
    c = d["consumption"]
    def block(label, val, change, good, prev_txt, prev, cur, colour):
        hi_ = max(prev or 0, cur or 0) or 1
        bars = (f'<div class="cmp"><div>Prev<span style="width:{(prev or 0)/hi_*100:.1f}%;background:#9db8d3"></span></div>'
                f'<div>This<span style="width:{(cur or 0)/hi_*100:.1f}%;background:{colour}"></span></div></div>') if prev is not None and cur is not None else ""
        return (f'<div><div class="l">{label}</div><div class="v">{val}</div>'
                f'<div class="d {"g" if good else "r"}">{change}</div><div class="p">{prev_txt}</div>{bars}</div>')
    cons = block("Total Consumption", f'{whole(c["kwh"])} kWh',
                 DASH if c.get("changePct") is None else f'{"▲" if c["changePct"] >= 0 else "▼"} {abs(c["changePct"]):.1f}% ({signed(c["changeKwh"], "{:,.0f}")} kWh)',
                 (c.get("changePct") or 0) <= 0, f'vs previous week ({whole(c.get("previousKwh"))} kWh)', c.get("previousKwh"), c["kwh"], "#0755c8")
    peak = block("Peak Demand", f'{whole(pk["kva"])} kVA',
                 DASH if pk.get("changePct") is None else f'{"▲" if pk["changePct"] >= 0 else "▼"} {abs(pk["changePct"]):.1f}% ({signed(pk["changeKva"], "{:,.0f}")} kVA)',
                 (pk.get("changePct") or 0) <= 0, f'vs previous week ({whole(pk.get("previousKva"))} kVA) · {pk["utilizationPct"]:.0f}% of {whole(pk["contractedKva"])} kVA contracted'
                 if pk.get("utilizationPct") is not None else f'vs previous week ({whole(pk.get("previousKva"))} kVA)', pk.get("previousKva"), pk["kva"],
                 "#d92121" if (pk.get("changePct") or 0) > 0 else "#0755c8")
    prev_pf = f'{pf(pfh["previous"])} {pfh.get("previousCharacter") or ""}'.strip() if pfh.get("previous") is not None else DASH
    pfb = block("Power Factor", pf_val, DASH if pfh.get("change") is None else f'{"▲" if pfh["change"] >= 0 else "▼"} {abs(pfh["change"]):.2f}',
                (pfh.get("change") or 0) >= 0, f'vs previous week ({prev_pf})', pfh.get("previous"), pfh.get("value"), "var(--green)")

    icons = {"ok": ("g", "✓"), "watch": ("a", "▲"), "warning": ("r", "!")}
    ins = "".join(f'<div class="row"><span class="ic {icons.get(i["status"], ("a", "•"))[0]}">{icons.get(i["status"], ("a", "•"))[1]}</span>'
                  f'<div class="t">{esc(i["title"])}<span>{esc(i["text"])}</span></div></div>' for i in d.get("insights") or [])
    pri = {"HIGH": "h", "MED": "m", "LOW": "l"}
    recs = d.get("recommendations") or []
    rrows = ("".join(f'<tr><td>{r["rank"]}</td><td class="f">{esc(r["action"])}</td><td><span class="pri {pri.get(r["priority"], "l")}">{esc(r["priority"])}</span></td>'
                     f'<td class="f">{esc(r["expectedOutcome"])}</td></tr>' for r in recs)
             or '<tr><td colspan="4" style="text-align:center;color:var(--green);font-weight:800">No actions needed this week</td></tr>')

    page2 = f'''<section class="page" aria-label="Report page 2">
  <div class="mini-hd"><span>Yamaha Music India Pvt Ltd · {TITLE}</span><span>{short_period}</span></div>
  <section class="sec"><h2>4. THD Trend (Daily Average)</h2>
    <div class="box trend"><div>{trend_svg(tr, L["voltageThdPct"], L["currentThdPct"])}</div>
      <aside class="cards">
        <div class="card {"r" if ct["status"] == "non_compliant" else "g"}"><div class="c">Avg. Current THD</div><div class="b">{thd(ts.get("averageCurrentThd"))} %</div><div class="m">Limit ≤ {L["currentThdPct"]:g}%</div></div>
        <div class="card {"r" if vt["status"] == "non_compliant" else "g"}"><div class="c">Avg. Voltage THD</div><div class="b">{thd(ts.get("averageVoltageThd"))} %</div><div class="m">Limit ≤ {L["voltageThdPct"]:g}%</div></div>
        <div class="card {"a" if over else "g"}"><div class="c">Days above current limit</div><div class="b">{over} / {n}</div><div class="m">{persist}</div></div>
      </aside></div>
    {f'<div class="note">{tnote}</div>' if tnote else ""}</section>
  <section class="sec"><h2>5. Power Monitoring Insights</h2><div class="box pw">{cons}{peak}{pfb}</div>
    <div class="note">Previous-week values are measured directly for {day(d["previousWindow"]["start"][:10], "%d %b")} – {day(d["start"], "%d %b")}. Power factor basis: {esc(pfh.get("basis") or "")}.</div></section>
  <section class="sec"><h2>6. Key Insights</h2><div class="box ins">{ins or '<div class="row"><div></div><div class="t">No insights this week.</div></div>'}</div></section>
  <section class="sec"><h2>7. Recommendations &amp; Action Plan</h2>
    <div class="box" style="padding:0;overflow:hidden"><table>
      <thead><tr><th scope="col" style="width:6%">#</th><th scope="col" class="l" style="width:54%">Recommended action</th><th scope="col" style="width:12%">Priority</th><th scope="col" class="l" style="width:28%">Expected outcome</th></tr></thead>
      <tbody>{rrows}</tbody></table></div></section>
  <div class="footer"><div>{TITLE}</div><div class="rule"></div><div>Page 2 of 2</div></div>
</section>'''

    t = TEMPLATE.read_text(encoding="utf-8")
    css = t[t.index("<style>"): t.index("</style>") + 8]
    # The template's phone layout (max-width:850px) also fires in the PDF, because an A4 page is only ~794px wide:
    # it pushes the header details under the logos and stacks the cards. Drop it so the PDF matches the design.
    css = re.sub(r"@media\(max-width:850px\)\{.*?\}\}\n?", "", css, count=1, flags=re.S)
    css += "<style>.logo img{height:auto!important;max-height:16mm;width:auto!important}</style>"
    return (f'<!DOCTYPE html><html lang="en-IN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">'
            f'<title>{TITLE} - Yamaha Music India</title>{css}</head><body><main>{page1}{page2}</main></body></html>')


def main():
    ap = argparse.ArgumentParser(description="Build Yamaha's weekly harmonics and power monitoring report (HTML + PDF).")
    ap.add_argument("start", help="first shift-day of the week, YYYY-MM-DD (send a Monday)")
    ap.add_argument("--json", help="saved weekly-harmonics API response")
    ap.add_argument("--no-pdf", action="store_true", help="write the HTML only")
    a = ap.parse_args()
    try:
        datetime.strptime(a.start, "%Y-%m-%d")
    except ValueError:
        sys.exit(f"Date must be YYYY-MM-DD, got {a.start!r}")
    d = json.loads(Path(a.json).read_text(encoding="utf-8-sig")) if a.json else fetch(a.start)
    html = build(d)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f'Yamaha_Weekly_Harmonics_Report_{d["start"]}.html'
    out.write_text(html, encoding="utf-8")
    print(f"HTML: {out}")
    if a.no_pdf:
        return
    pdf = out.with_suffix(".pdf")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(); pg = b.new_page()
        pg.set_content(html, wait_until="load"); pg.emulate_media(media="print")
        pg.pdf(path=str(pdf), print_background=True, prefer_css_page_size=True)
        b.close()
    print(f"PDF: {pdf}")


if __name__ == "__main__":
    main()
