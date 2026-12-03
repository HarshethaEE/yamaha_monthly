"""
generate_report_yamaha_alerts_monthly.py
Yamaha Monthly Alert Summary Report (1 page, A4), built like the other Yamaha report scripts:
Python writes the page from the API response; the stylesheet comes from Yamaha_Monthly_Alert_Summary_Template.html.

Data: GET https://ym.elementsenergies.com/api/reports/monthly-alerts?month=YYYY-MM
(bearer token: REPORT_API_TOKEN, else the token in generate_report_yamaha.py).
Counts, severities, limits and wording come from the response. Open / resolved status is not tracked by the
system, so those show "Not tracked". The event log shows the most important events (critical first, then
warning, newest first); DG/solar start-stop (info) events are counted but not listed.

Usage:
    python generate_report_yamaha_alerts_monthly.py 2026-10                       # October 2026, from the API
    python generate_report_yamaha_alerts_monthly.py 2026-10 --json alerts.json    # saved API response
    python generate_report_yamaha_alerts_monthly.py 2026-10 --no-pdf              # HTML only
The month (YYYY-MM) is required. The current month works too (month to date).

Needs Yamaha_Monthly_Alert_Summary_Template.html, generate_report_yamaha.py, logo-full.png and yamaha.jpeg beside it.
"""
import os, sys, json, calendar, argparse
from datetime import datetime
from pathlib import Path
from html import escape as esc

from generate_report_yamaha import OUT_DIR, API_TOKEN, img

TEMPLATE = Path(__file__).with_name("Yamaha_Monthly_Alert_Summary_Template.html")
API_URL = os.getenv("REPORT_ALERTS_API_URL", "https://ym.elementsenergies.com/api/reports/monthly-alerts")
LOG_ROWS = 5          # rows in the event log (the page is a fixed single A4 sheet)
RECURRING_ROWS = 3    # recurring conditions listed in the review section
DASH = "—"
SEV_RANK = {"critical": 0, "warning": 1, "info": 2}
TYPE_LABEL = {"contracted_demand": "Peak demand", "low_power_factor_11kv": "Low PF (11kV incomer)",
              "low_power_factor_equipment": "Low power factor", "low_power_factor_compressor": "Low power factor",
              "high_thd_voltage": "Voltage THD", "high_thd_current": "Current THD",
              "dg_started": "DG start", "dg_stopped": "DG stop", "solar_started": "Solar start", "solar_stopped": "Solar stop"}


# ── data ──────────────────────────────────────────────────────────────────────
def fetch(month):
    import requests
    tok = os.environ.get("REPORT_API_TOKEN", "").strip() or API_TOKEN
    try:   # an uncached month can take up to a minute; repeats are served from the cache
        r = requests.get(API_URL, params={"month": month}, headers={"Authorization": f"Bearer {tok}", "Accept": "application/json"}, timeout=180)
    except requests.RequestException as exc:
        sys.exit(f"Could not reach the monthly alerts API: {type(exc).__name__}: {exc}")
    if not r.ok:
        sys.exit(f"Monthly alerts API {r.status_code} {r.reason}: {r.text[:500]}")
    try:
        return r.json()
    except ValueError:
        sys.exit(f"Monthly alerts API returned non-JSON ({r.headers.get('Content-Type')}): {r.text[:500]}")


# ── HTML pieces ───────────────────────────────────────────────────────────────
def count_cells(row, mx):
    t, c = row.get("total"), row.get("critical")
    if t is None:
        return f'<td class="dash">{DASH}</td><td class="dash">{DASH}</td>'
    return (f'<td class="num{"" if t else " zero"}" style="--p:{t / mx * 100 if mx else 0:.0f}%">{t}</td>'
            f'<td class="num{" warn" if c else " zero"}">{c}</td>')


def zone_table(rows, mx, caption):
    body = ""
    for r in rows:
        code = f'<td class="cc">{esc(r["code"])}</td>' if r.get("code") else '<td class="cc">—</td>'
        body += f'<tr>{code}<th scope="row" class="zone-name">{esc(r["name"])}</th>{count_cells(r, mx)}</tr>'
    return (f'<table class="zone-table"><caption class="sr">{caption}</caption><thead><tr><th scope="col">Cost Centre</th>'
            f'<th scope="col">Zone / Cost Centre</th><th scope="col">Total Alerts</th><th scope="col">Critical</th></tr></thead>'
            f'<tbody>{body}</tbody></table>')


def event_rows(events):
    ranked = sorted((e for e in events if e["severity"] in ("critical", "warning")),
                    key=lambda e: (SEV_RANK[e["severity"]], -int(e["date"].replace("-", "")), e.get("time") or ""))
    pick, seen = [], set()   # latest alert of each condition (type + device), so one recurring condition can't fill the log
    for e in ranked:
        if (e["type"], e["device"]) not in seen:
            seen.add((e["type"], e["device"])); pick.append(e)
        if len(pick) == LOG_ROWS:
            break
    if not pick:
        return '<tr><td colspan="8" style="text-align:center;font-weight:700;color:#00853a">No critical or warning alerts this month</td></tr>', 0
    td = lambda v: f'<td title="{esc(v)}">{esc(v)}</td>'
    rows = ""
    for e in pick:
        when = datetime.fromisoformat(e["date"]).strftime("%d %b") + (f' {e["time"]}' if e.get("time") else "")
        where = " / ".join(x for x in (e["device"].replace("_", " "), e.get("equipmentCategory") or "", e.get("costCentre") or "") if x)
        unit = e.get("unit") or ""
        fmtv = lambda v: f'{v:,.1f}' if unit in ("kVA", "%") else f'{v:.2f}'
        obs = DASH if e.get("value") is None else f'{fmtv(e["value"])} {unit} / {fmtv(e["limit"])} {unit}'.replace("  ", " ").strip()
        sev = e["severity"]
        rows += (f'<tr>{td(when)}{td(where)}{td(e["parameter"])}{td(e["description"])}{td(obs)}'
                 f'<td><span class="chip {"critical" if sev == "critical" else "high"}">{sev.title()}</span></td>'
                 f'{td(f"on {e["repeatDays"]} day" + ("s" if e["repeatDays"] != 1 else ""))}{td(e.get("assignee") or "Unassigned")}</tr>')
    return rows, len(pick)


# ── build ─────────────────────────────────────────────────────────────────────
def build(d):
    y, m = map(int, d["month"].split("-"))
    last = calendar.monthrange(y, m)[1]
    complete = d.get("complete", True)
    covered = d.get("daysCovered", last)
    period = (f"01–{last:02d} {calendar.month_name[m]} {y}" if complete
              else f"01–{covered:02d} {calendar.month_name[m]} {y} (month to date)")
    gen = datetime.fromisoformat(d["generatedOn"]).strftime("%d %B %Y")
    S = d["snapshot"]

    kpis = "".join(f'<div class="kpi"><div class="label">{lbl}</div><div class="value"{st}>{v}</div><div class="foot">{foot}</div></div>'
                   for lbl, v, foot, st in [
                       ("Total Alerts Generated", f'{S["total"]:,}', f'{S["info"]} info (DG / solar start-stop)', ""),
                       ("Critical / Warning Alerts", f'{S["criticalOrWarning"]:,}', f'{S["critical"]} critical · {S["warning"]} warning', ""),
                       ("Open / Pending Alerts", "Not tracked" if S.get("open") is None else S["open"], "STATUS NOT TRACKED",
                        ' style="font-size:12pt;color:#8795a2"' if S.get("open") is None else ""),
                       ("Assigned Alerts", f'{S.get("assigned", 0):,}', "HAVE AN OWNER", "")])

    types = "".join(f'<li><span class="num">{esc(t["code"])}</span><span>{esc(t["name"])}</span>'
                    f'<b class="tcount{" nm" if not t["monitored"] else ""}">{"Not monitored" if not t["monitored"] or t["count"] is None else t["count"]}</b></li>'
                    for t in d["byType"])
    sev_cls = {"critical": "critical", "warning": "high", "info": "info"}
    sev = "".join(f'<div class="sev {sev_cls.get(s["severity"], "low")}"><b>{s["severity"].upper()}</b>{esc(s["definition"])}</div>'
                  for s in d["severityLevels"])

    eq = d["byEquipment"]
    eq_items = eq["items"] + [{"category": "Facility level",
                               "alertsTracked": "Incomers, transformers, solar, DG: " + ", ".join(eq["facilityLevel"].get("devices") or []), **eq["facilityLevel"], "_fac": True}]
    mx = max([1] + [r["total"] or 0 for r in eq["items"]])
    eq_rows = "".join(f'<tr{" class=fac" if r.get("_fac") else ""}><th scope="row">{esc(r["category"])}</th><td>{esc(r["alertsTracked"])}</td>{count_cells(r, max(mx, r["total"] if r.get("_fac") else 0))}</tr>'
                      for r in eq_items)

    cc = d["byCostCentre"]
    cc_items = cc["items"] + [{"code": "", "name": "Not in a cost centre", **cc["notInACostCentre"]}]
    cmx = max([1] + [r["total"] or 0 for r in cc["items"]])
    half = (len(cc_items) + 1) // 2
    zones = zone_table(cc_items[:half], cmx, "Cost centres, part 1") + zone_table(cc_items[half:], max(cmx, cc_items[-1]["total"] or 0), "Cost centres, part 2")

    log, shown = event_rows(d["events"])
    cw = S["criticalOrWarning"]
    note = (f'Log shows the latest alert of the {shown} most important conditions out of {cw} critical / warning alerts (critical first, then newest). '
            f'{S["info"]} DG / solar start-stop events are counted above but not listed. '
            'Day-level limits fire once per day per condition (“on N days”). Open / resolved status is not tracked; owner is the current assignee.')

    rec = d.get("recurring") or []
    rec_txt = ("".join(f'<div class="rline"><span>{esc(r["device"].replace("_", " "))} – {TYPE_LABEL.get(r["type"], r["type"])}</span><b>{r["days"]} days</b></div>'
                       for r in rec[:RECURRING_ROWS]) if rec else "No condition recurred this month.")
    crit = [e for e in d["events"] if e["severity"] == "critical"]
    unassigned = sum(1 for e in d["events"] if e["severity"] in ("critical", "warning") and not e.get("assignee"))
    not_mon = [t["name"] for t in d["byType"] if not t["monitored"]]
    review = (f'<div class="review-card"><h3>Recurring Alerts</h3>{rec_txt}</div>'
              f'<div class="review-card"><h3>Critical Response</h3>{len(crit)} critical alert{"s" if len(crit) != 1 else ""} this month. '
              f'{unassigned} critical / warning alerts have no owner – assign each recurring condition and confirm corrective action.</div>'
              f'<div class="review-card"><h3>Threshold &amp; Baseline Review</h3>Validate alert limits, operating schedules and consumption baselines with the site team.</div>'
              f'<div class="review-card"><h3>Monitoring Coverage</h3>{len(not_mon)} of {len(d["byType"])} alert types are not monitored yet'
              + (f' ({esc(", ".join(n.split(" /")[0].split(" from")[0] for n in not_mon))}).' if not_mon else ".") + '</div>')

    t = TEMPLATE.read_text(encoding="utf-8")
    css = t[t.index("<style>"): t.index("</style>") + 8]
    css += ("<style>.logo img{height:auto!important;width:auto!important;max-height:15mm}"
            ".alert-types li{grid-template-columns:5mm 1fr auto}.tcount{font-size:8pt;color:var(--navy);padding-left:1.5mm}.tcount.nm{font-size:6pt;color:#8795a2;font-weight:700}"
            ".sev.info{background:#eaf3fb;border-color:#b9d3ea;border-left-color:#3983b8}.sev.info b{color:#06477f}"
            ".severity{grid-template-columns:1fr}.chip.high{background:#e58a00}"
            ".kpi .value{font-size:17pt;color:var(--navy-deep)}.kpi .foot{font-size:6.2pt}"
            "tr.fac th,tr.fac td{background:#f3f6fa;font-style:italic}"
            ".rline{display:flex;justify-content:space-between;gap:2mm;border-top:.2mm solid #dbe5ee;padding:.4mm 0}.rline b{color:var(--navy);white-space:nowrap}"
            ".has-data .event-fields{display:none}.log-table td{color:var(--text)}</style>")

    body = f'''<main class="sheet has-data">
<header class="header">
<div class="logo">{img("logo-full.png", 56)}</div>
<div class="logo">{img("yamaha.jpeg", 56)}</div>
<div class="heading"><h1>Monthly Alert Summary Report</h1><div class="tagline">ENERGY MANAGEMENT SYSTEM (EMS)</div></div>
<dl class="meta"><dt>CLIENT</dt><dd>Yamaha Music India</dd><dt>REPORTING PERIOD</dt><dd>{period}</dd><dt>REPORT GENERATED</dt><dd>{gen}</dd></dl>
</header>

<section aria-labelledby="s1"><h2 class="stitle" id="s1">1. Monthly Alert Snapshot</h2><div class="kpis">{kpis}</div></section>

<section aria-labelledby="s2"><h2 class="stitle" id="s2">2. Alert Types &amp; Severity Classification</h2><div class="body overview">
<ol class="alert-types">{types}</ol><div class="severity">{sev}</div></div></section>

<section aria-labelledby="s3"><h2 class="stitle" id="s3">3. Equipment-wise Alert Monitoring Coverage<small>({len(eq["items"])} equipment categories + facility level)</small></h2><div class="body tbl-wrap">
<table class="equipment-table"><caption class="sr">Alerts tracked and monthly counts by equipment category</caption><thead><tr><th scope="col">Equipment Category</th><th scope="col">Relevant EMS Alerts to Track</th><th scope="col">Total Alerts</th><th scope="col">Critical</th></tr></thead>
<tbody>{eq_rows}</tbody></table></div></section>

<section aria-labelledby="s4"><h2 class="stitle" id="s4">4. Zone / Cost Centre-wise Alert Register<small>({len(cc["items"])} cost centres + not in a cost centre)</small></h2><div class="zone-grid">{zones}</div></section>

<section aria-labelledby="s5"><h2 class="stitle" id="s5">5. Alert Event Details</h2><div class="body event">
<div class="tbl-wrap"><table class="log-table"><caption class="sr">Alert event log</caption><thead><tr><th scope="col" style="width:9%">Date / Time</th><th scope="col" style="width:17%">Equipment / Zone</th><th scope="col" style="width:10%">Parameter</th><th scope="col" style="width:26%">Alert Description</th><th scope="col" style="width:13%">Observed / Limit</th><th scope="col" style="width:8%">Severity</th><th scope="col" style="width:8%">Frequency</th><th scope="col" style="width:9%">Owner</th></tr></thead>
<tbody>{log}</tbody></table></div>
<div class="event-note">{note}</div>
</div></section>

<section aria-labelledby="s6"><h2 class="stitle" id="s6">6. Monthly Review &amp; Required Follow-up</h2><div class="review-grid">{review}</div></section>

<footer class="footer"><span>Yamaha Music India | Monthly EMS Alert Summary</span><span class="rule"></span><span>Page 1 of 1</span></footer>
</main>'''
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Monthly Alert Summary Report - Yamaha Music India</title>{css}</head><body>{body}</body></html>')


def main():
    ap = argparse.ArgumentParser(description="Build Yamaha's monthly EMS alert summary (HTML + PDF).")
    ap.add_argument("month", help="reporting month, YYYY-MM")
    ap.add_argument("--json", help="saved monthly-alerts API response")
    ap.add_argument("--no-pdf", action="store_true", help="write the HTML only")
    a = ap.parse_args()
    try:
        datetime.strptime(a.month, "%Y-%m")
    except ValueError:
        sys.exit(f"Month must be YYYY-MM, got {a.month!r}")
    d = json.loads(Path(a.json).read_text(encoding="utf-8-sig")) if a.json else fetch(a.month)
    if not d.get("complete", True):
        print(f'Note: {a.month} is still in progress - the report covers the month to date ({d.get("daysCovered")} days).')
    html = build(d)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f'Yamaha_Monthly_Alert_Summary_{d["month"]}.html'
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
