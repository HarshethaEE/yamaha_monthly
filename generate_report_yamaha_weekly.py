#!/usr/bin/env python3
"""Generate Yamaha's weekly energy report from the live weekly API.

Place this script beside Yamaha_Weekly_Energy_Report_Template.html,
logo-full.png and yamaha.jpeg. Uses REPORT_API_TOKEN if set, otherwise the
token from generate_report_yamaha_monthly.py.

The template renders everything from the raw API response (see the
weekly-report API integration guide), so this script only fetches the
JSON, injects it and the logos, and prints the two pages to PDF.
"""
from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import re
import sys
import traceback
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_PATH = BASE_DIR / "Yamaha_Weekly_Energy_Report_Template.html"
API_URL = os.getenv("REPORT_WEEKLY_API_URL", "https://ym.elementsenergies.com/api/reports/weekly")
OUTPUT_DIR = Path.home() / "scripts" / "reports"
PAGE_WIDTH, PAGE_HEIGHT = 900, 1200   # must match .page in the template


def data_uri(path: Path):
    if not path.exists():
        return ""
    ext = path.suffix.lower()
    mime = "image/png" if ext == ".png" else "image/jpeg" if ext in (".jpg", ".jpeg") else "image/svg+xml"
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def default_start() -> str:
    """Monday of the last full week (a week closes the following Monday at 08:00 IST)."""
    today = date.today()
    return (today - timedelta(days=today.weekday() + 7)).isoformat()


def patch_template(html: str, api: dict, generated_by: str) -> str:
    # Replace the sample API response with the live one, safely JSON-encoded for a <script> block.
    payload = json.dumps(api, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html, count = re.subn(r"/\*API_START\*/.*?/\*API_END\*/",
                          lambda m: f"/*API_START*/const API = {payload};/*API_END*/", html, count=1, flags=re.S)
    if count != 1:
        raise RuntimeError("Could not locate the /*API_START*/ ... /*API_END*/ block in the HTML template.")

    by = json.dumps(generated_by, ensure_ascii=False).replace("</", "<\\/")
    html, count = re.subn(r"/\*BY_START\*/.*?/\*BY_END\*/",
                          lambda m: f"/*BY_START*/const GENERATED_BY = {by};/*BY_END*/", html, count=1, flags=re.S)
    if count != 1:
        raise RuntimeError("Could not locate the /*BY_START*/ ... /*BY_END*/ block in the HTML template.")

    # The page is rendered with set_content (no base URL), so relative image paths must be inlined.
    for filename in ("logo-full.png", "yamaha.jpeg"):
        uri = data_uri(BASE_DIR / filename)
        if uri:
            html = html.replace(f'src="{filename}"', f'src="{uri}"')
    return html


def load(start: str, json_path: str | None):
    """Load a saved API response or request the weekly report from the API."""
    if json_path:
        path = Path(json_path)
        if not path.is_file():
            raise FileNotFoundError(f"JSON payload not found: {path}")
        try:
            payload = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in {path} at line {exc.lineno}, column {exc.colno}: {exc.msg}") from exc
    else:
        token = os.environ.get("REPORT_API_TOKEN", "").strip()
        if not token:
            # Same bearer token as the monthly report; kept in one place rather than copied here.
            from generate_report_yamaha_monthly import API_TOKEN as token
        try:
            response = requests.get(
                API_URL,
                params={"start": start, "tariff": "HT_1"},
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                timeout=90,   # the first call for a week runs the queries (5-10 s); repeats are cached
            )
        except requests.RequestException as exc:
            raise RuntimeError(f"Could not reach the weekly API: {type(exc).__name__}: {exc}") from exc

        if not response.ok:
            body = (response.text or "").strip()
            raise RuntimeError(
                f"Weekly API returned HTTP {response.status_code} {response.reason}. "
                f"Response body: {body[:1000] or '<empty>'}"
            )
        try:
            payload = response.json()
        except requests.exceptions.JSONDecodeError as exc:
            body = (response.text or "").strip()
            raise RuntimeError(
                f"Weekly API returned HTTP {response.status_code}, but its response was not valid JSON. "
                f"Content-Type: {response.headers.get('Content-Type', '<missing>')}; "
                f"body: {body[:1000] or '<empty>'}"
            ) from exc

    if not isinstance(payload, dict):
        raise RuntimeError(
            f"Expected a JSON object from the weekly API/payload, got {type(payload).__name__}: "
            f"{str(payload)[:300]}"
        )
    missing = [k for k in ("start", "window", "summary", "dailyConsumption", "tariffPeriods") if k not in payload]
    if missing:
        raise RuntimeError(f"Weekly payload is missing required fields: {', '.join(missing)}")
    actual_start = str(payload.get("start", ""))
    if actual_start != start:
        raise RuntimeError(f"Requested week starting {start}, but payload contains start {actual_start}.")
    return payload


def main():
    parser = argparse.ArgumentParser(
        description="Build the Yamaha Weekly Energy Report PDF from GET /api/reports/weekly."
    )
    parser.add_argument("start", nargs="?", default=None,
                        help="First shift-day of the week, YYYY-MM-DD (send a Monday). "
                             "Defaults to the Monday of the last full week.")
    parser.add_argument("--json", dest="json_path", help="Use a saved API JSON response (offline mode)")
    parser.add_argument("--keep-html", action="store_true", help="Keep the generated HTML next to the PDF")
    parser.add_argument("--generated-by", default=getpass.getuser(),
                        help="Name shown as 'Generated by' in the header (default: your login username)")
    args = parser.parse_args()

    start = args.start or default_start()
    try:
        start_dt = datetime.strptime(start, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("Start must be YYYY-MM-DD, for example 2026-09-14") from exc
    if start_dt.weekday() != 0:
        print(f"Note: {start} is a {start_dt:%A}; the report will cover {start_dt:%a} to "
              f"{start_dt + timedelta(days=6):%a}, not Monday to Sunday.")

    if not TEMPLATE_PATH.is_file():
        raise FileNotFoundError(
            f"Template not found: {TEMPLATE_PATH}\n"
            "Keep Yamaha_Weekly_Energy_Report_Template.html beside this script."
        )

    api = load(start, args.json_path)
    html = patch_template(TEMPLATE_PATH.read_text(encoding="utf-8"), api, args.generated_by)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    html_path = OUTPUT_DIR / f"Yamaha_Weekly_Energy_Report_{start}.html"
    pdf_path = OUTPUT_DIR / f"Yamaha_Weekly_Energy_Report_{start}.pdf"
    html_path.write_text(html, encoding="utf-8")

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright is not installed. Run: python -m pip install playwright requests"
        ) from exc

    try:
        with sync_playwright() as p:
            chromium_path = os.getenv("CHROMIUM_PATH", "").strip()
            if not chromium_path and Path("/usr/bin/chromium").is_file():
                chromium_path = "/usr/bin/chromium"
            browser = p.chromium.launch(executable_path=chromium_path or None, args=["--no-sandbox"] if chromium_path else None)
            try:
                page = browser.new_page(viewport={"width": PAGE_WIDTH, "height": PAGE_HEIGHT}, device_scale_factor=1)
                page.set_content(html_path.read_text(encoding="utf-8"), wait_until="networkidle")
                page.emulate_media(media="print")
                # The template sets data-ready once every section has rendered; a JS error leaves it unset.
                page.wait_for_function("document.body.dataset.ready === '1'", timeout=15000)
                # Each .page is exactly one fixed-size sheet (@page in the template), so print in one pass.
                page.pdf(
                    path=str(pdf_path),
                    width=f"{PAGE_WIDTH}px",
                    height=f"{PAGE_HEIGHT}px",
                    print_background=True,
                    prefer_css_page_size=True,
                    margin={"top": "0px", "right": "0px", "bottom": "0px", "left": "0px"},
                )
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
