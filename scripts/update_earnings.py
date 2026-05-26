#!/usr/bin/env python3
"""
Pull the latest earnings press release (8-K Exhibit 99.1) from SEC EDGAR for
each tracked SaaS company and update EARNINGS.md in place.

Usage:
    python scripts/update_earnings.py              # update all companies
    python scripts/update_earnings.py CRM SNOW     # update specific tickers
    python scripts/update_earnings.py --dry-run    # fetch + parse, don't write

SEC requires a contact User-Agent; set EDGAR_UA before running, e.g.:
    export EDGAR_UA="Your Name your.email@example.com"
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
EARNINGS_MD = REPO_ROOT / "EARNINGS.md"
RAW_DIR = REPO_ROOT / "data" / "raw"

COMPANIES: dict[str, dict[str, str]] = {
    "CRM":  {"name": "Salesforce", "cik": "0001108524"},
    "SNOW": {"name": "Snowflake",  "cik": "0001640147"},
    "ASAN": {"name": "Asana",      "cik": "0001477720"},
    "MDB":  {"name": "MongoDB",    "cik": "0001441816"},
}

EDGAR_UA = os.environ.get("EDGAR_UA", "earnings-tracker contact@example.com")
HEADERS = {"User-Agent": EDGAR_UA, "Accept": "application/json"}


def fetch(url: str, accept: str = "application/json") -> bytes:
    req = urllib.request.Request(url, headers={**HEADERS, "Accept": accept})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()
    # SEC asks for <=10 req/sec; we sleep between companies, not here.


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self._skip += 1
        elif tag in {"p", "br", "tr", "li", "div", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style"} and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _TextExtractor()
    p.feed(html)
    text = "".join(p.parts)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", "\n\n", text)
    return text.strip()


@dataclass
class Extracted:
    revenue: str | None = None
    product_revenue: str | None = None
    eps_gaap: str | None = None
    eps_non_gaap: str | None = None
    quote: str | None = None
    filing_url: str = ""
    filing_date: str = ""
    snippets: list[str] = field(default_factory=list)


# Patterns are deliberately loose — earnings releases vary in wording.
RE_TOTAL_REV = re.compile(
    r"(?:total\s+revenue|revenue)\s+(?:was|of|totaled|increased\s+\d+%\s+year-over-year\s+to)?\s*\$?([\d.,]+)\s*(billion|million|B|M)",
    re.IGNORECASE,
)
RE_PROD_REV = re.compile(
    r"product\s+revenue\s+(?:was|of|totaled|grew\s+\d+%\s+year-over-year\s+to)?\s*\$?([\d.,]+)\s*(billion|million|B|M)",
    re.IGNORECASE,
)
RE_EPS_GAAP = re.compile(
    r"(?:GAAP\s+)?(?:diluted\s+)?(?:net\s+)?(?:income|earnings|loss)\s+per\s+share[^.]{0,80}?\$([\d.,]+)",
    re.IGNORECASE,
)
RE_EPS_NON_GAAP = re.compile(
    r"non[-\s]?GAAP[^.]{0,80}?per\s+share[^.]{0,80}?\$([\d.,]+)",
    re.IGNORECASE,
)


def first(pattern: re.Pattern, text: str) -> str | None:
    m = pattern.search(text)
    if not m:
        return None
    if m.lastindex and m.lastindex >= 2:
        return f"${m.group(1)} {m.group(2)}"
    return f"${m.group(1)}"


def extract_metrics(text: str) -> Extracted:
    ex = Extracted()
    ex.revenue = first(RE_TOTAL_REV, text)
    ex.product_revenue = first(RE_PROD_REV, text)
    ex.eps_gaap = first(RE_EPS_GAAP, text)
    ex.eps_non_gaap = first(RE_EPS_NON_GAAP, text)

    for line in text.splitlines():
        s = line.strip()
        if 40 < len(s) < 280 and any(
            k in s.lower() for k in ("ai", "agentforce", "cortex", "ai studio", "atlas")
        ):
            ex.snippets.append(s)
            if ex.quote is None and ('"' in s or "'" in s):
                ex.quote = s
        if len(ex.snippets) >= 8:
            break
    return ex


def latest_8k(cik: str) -> tuple[str, str, str] | None:
    """Return (accession_no_dashes, primary_doc, filing_date) for newest 8-K."""
    url = f"https://data.sec.gov/submissions/CIK{cik}.json"
    data = json.loads(fetch(url))
    recent = data["filings"]["recent"]
    for form, acc, primary, date in zip(
        recent["form"],
        recent["accessionNumber"],
        recent["primaryDocument"],
        recent["filingDate"],
    ):
        if form == "8-K":
            return acc, primary, date
    return None


def press_release_url(cik: str, accession: str) -> str | None:
    """Find Exhibit 99.1 in the filing's index.json."""
    acc_nodash = accession.replace("-", "")
    idx_url = f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}"  # unused, kept for debug
    files_url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc_nodash}/index.json"
    data = json.loads(fetch(files_url))
    items = data.get("directory", {}).get("item", [])

    candidates = []
    for item in items:
        name = item.get("name", "").lower()
        if name.endswith((".htm", ".html")) and any(
            tag in name for tag in ("ex99", "ex-99", "exhibit99", "991", "ex991")
        ):
            candidates.append(item["name"])
    if not candidates:
        for item in items:
            name = item.get("name", "").lower()
            if "press" in name and name.endswith((".htm", ".html")):
                candidates.append(item["name"])
    if not candidates:
        return None
    candidates.sort(key=len)
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc_nodash}/{candidates[0]}"


def process(ticker: str) -> tuple[Extracted, str] | None:
    info = COMPANIES[ticker]
    print(f"[{ticker}] {info['name']}  CIK={info['cik']}")
    try:
        latest = latest_8k(info["cik"])
    except Exception as e:
        print(f"  ! failed to fetch submissions: {e}")
        return None
    if not latest:
        print("  ! no 8-K filings found")
        return None
    accession, _primary, date = latest
    print(f"  latest 8-K: {accession}  filed {date}")

    try:
        pr_url = press_release_url(info["cik"], accession)
    except Exception as e:
        print(f"  ! failed to read filing index: {e}")
        return None
    if not pr_url:
        print("  ! no Exhibit 99.1 found in latest 8-K (probably not an earnings filing)")
        return None
    print(f"  press release: {pr_url}")

    try:
        html = fetch(pr_url, accept="text/html").decode("utf-8", errors="replace")
    except Exception as e:
        print(f"  ! failed to fetch press release: {e}")
        return None
    text = html_to_text(html)

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    raw_path = RAW_DIR / f"{ticker}_{date}.txt"
    raw_path.write_text(text, encoding="utf-8")
    print(f"  saved raw text -> {raw_path.relative_to(REPO_ROOT)}")

    ex = extract_metrics(text)
    ex.filing_url = pr_url
    ex.filing_date = date

    print(f"  revenue:        {ex.revenue or '(not found)'}")
    print(f"  product rev:    {ex.product_revenue or '(n/a)'}")
    print(f"  EPS GAAP:       {ex.eps_gaap or '(not found)'}")
    print(f"  EPS non-GAAP:   {ex.eps_non_gaap or '(not found)'}")
    if ex.snippets:
        print(f"  AI snippets:    {len(ex.snippets)}")
    return ex, text


def render_results_block(ticker: str, ex: Extracted) -> str:
    info = COMPANIES[ticker]
    lines = [
        f"<!-- RESULTS:{ticker}:START -->",
        f"_Updated {datetime.utcnow().strftime('%Y-%m-%d %H:%MZ')} from "
        f"[8-K filed {ex.filing_date}]({ex.filing_url})._",
        "",
        f"- Revenue: {ex.revenue or '_TBD_'}",
    ]
    if ticker == "SNOW" and ex.product_revenue:
        lines.append(f"- Product revenue: {ex.product_revenue}")
    lines += [
        f"- EPS (GAAP): {ex.eps_gaap or '_TBD_'}",
        f"- EPS (non-GAAP): {ex.eps_non_gaap or '_TBD_'}",
    ]
    if ex.snippets:
        lines.append("- AI commentary snippets:")
        for s in ex.snippets[:5]:
            lines.append(f"  - {s}")
    lines.append(f"<!-- RESULTS:{ticker}:END -->")
    return "\n".join(lines)


def update_markdown(updates: dict[str, Extracted]) -> bool:
    if not EARNINGS_MD.exists():
        print(f"! {EARNINGS_MD} not found")
        return False
    content = EARNINGS_MD.read_text(encoding="utf-8")
    changed = False
    for ticker, ex in updates.items():
        block = render_results_block(ticker, ex)
        pattern = re.compile(
            rf"<!-- RESULTS:{ticker}:START -->.*?<!-- RESULTS:{ticker}:END -->",
            re.DOTALL,
        )
        if pattern.search(content):
            content = pattern.sub(block, content)
            changed = True
            print(f"  [{ticker}] updated in EARNINGS.md")
        else:
            print(f"  [{ticker}] no <!-- RESULTS:{ticker}:START --> marker — skipped")
    if changed:
        EARNINGS_MD.write_text(content, encoding="utf-8")
    return changed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("tickers", nargs="*", help="Tickers to update (default: all)")
    ap.add_argument("--dry-run", action="store_true", help="Don't write EARNINGS.md")
    args = ap.parse_args()

    tickers = [t.upper() for t in args.tickers] or list(COMPANIES)
    unknown = [t for t in tickers if t not in COMPANIES]
    if unknown:
        print(f"unknown ticker(s): {unknown}. known: {list(COMPANIES)}")
        return 2

    if EDGAR_UA.endswith("example.com"):
        print("note: set EDGAR_UA env var with real contact info (SEC policy)")

    updates: dict[str, Extracted] = {}
    for i, t in enumerate(tickers):
        if i:
            time.sleep(0.2)  # be polite to EDGAR
        result = process(t)
        if result:
            updates[t] = result[0]

    if not updates:
        print("no updates extracted")
        return 1
    if args.dry_run:
        print("\n--dry-run: not writing EARNINGS.md")
        return 0
    update_markdown(updates)
    return 0


if __name__ == "__main__":
    sys.exit(main())
