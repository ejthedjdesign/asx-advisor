# ASX Advisor

Single-file Python investment advisor CLI. Launch with `asx` in any terminal.

## Key files
- `asx_advisor.py` — all logic (~1,300 lines); single entry point
- `watchlist.json` — source of truth for all tracked stocks (ASX + US + crypto)
- `theses.json` — investment theses (managed via `thesis add/remove` CLI)
- `events.json` — event calendar (managed via `event add/list` CLI)
- `reports/dashboard.html` — master dashboard (regenerate with `dashboard` CLI command)

## Key functions
- `build_dashboard()` — generates dashboard.html with live prices
- `_build_stock_card()` — per-stock card HTML (verdict, price vs target, signals, bull/bear)
- `_build_priority_queue()` — P1-P5 ranked top section of dashboard
- `get_asx_stock_data()` / `get_us_stock_data()` / `get_crypto_data()` — yfinance fetchers
- `analyse_stock()` / `analyse_us_stock()` / `analyse_crypto()` — Claude agent analysis

## CLI commands
- `watch BHP 45.00 Resources play` — add/update ASX entry
- `us LMT 450 Defence play` — add/update US entry
- `status BHP holding` — update position status
- `dashboard` — generate and open dashboard
- `event add 2026-08-20 BHP Full-year results` — add calendar event
- `crypto BTC` / `us LMT` / `BHP` — run full AI analysis

## Watchlist entry structure
`code`, `entry_target`, `status`, `note`, `added`, `sector`, `verdict`, `verdict_lean` (buy/neutral/avoid),
`priority` (1-5), `report_date`, `bull_case`, `bear_case`, `entry_condition`, `stop_note`,
`catalysts` (list of {date, label, impact}), `watch` (list of {type, label, detail})
Signal types: "time" | "price" | "macro" | "intel"

## Token efficiency
- Modifying dashboard HTML: read only the relevant helper function, not the whole file
- Adding a stock with full signal data: write JSON entry directly into watchlist.json
- Updating entry target or status: use CLI commands — no Claude needed
- Future plan: split into modules/ (data.py, dashboard.py, analysis.py, cli.py)
