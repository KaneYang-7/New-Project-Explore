# New-Project-Explore

SaaS earnings tracker — see [EARNINGS.md](./EARNINGS.md) for the live board.

## Updating results

After a company reports, run:

```bash
export EDGAR_UA="Your Name your.email@example.com"   # SEC requires real contact
python3 scripts/update_earnings.py                   # all tracked tickers
python3 scripts/update_earnings.py CRM SNOW          # specific ones
python3 scripts/update_earnings.py --dry-run         # parse only, don't write
```

The script pulls the latest 8-K from SEC EDGAR for each ticker, extracts the
Exhibit 99.1 press release, parses revenue / EPS / AI commentary, saves the
raw text under `data/raw/`, and rewrites the `<!-- RESULTS:TICKER:START -->`
block in `EARNINGS.md`. Stdlib-only — no install needed.

Tickers currently tracked: CRM, SNOW, ASAN, MDB.

**Network:** the script needs egress to `data.sec.gov` and `www.sec.gov`.
The Claude Code on the web sandbox blocks these by default; run it locally,
or configure the environment's network policy to allow SEC hosts.

## Tests

Offline parser smoke test (no network):

```bash
python3 tests/test_parser.py
```
