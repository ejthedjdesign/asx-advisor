#!/usr/bin/env python3
"""ASX Investment Advisor + Dashboard
Uses Claude Agent SDK — no API key required, piggybacks on Claude Code login.
"""

import json
import re
import webbrowser
import anyio
import markdown
import yfinance as yf
from datetime import datetime
from pathlib import Path
from claude_agent_sdk import query, ClaudeAgentOptions, ResultMessage

THESES_FILE    = Path(__file__).parent / "theses.json"
WATCHLIST_FILE = Path(__file__).parent / "watchlist.json"
EVENTS_FILE    = Path(__file__).parent / "events.json"
OUTPUT_DIR     = Path(__file__).parent / "reports"

DISCLAIMER = """
DISCLAIMER: This tool provides general financial information for educational purposes only.
It is NOT financial advice. Always consult a qualified financial advisor before making
investment decisions. Past performance does not guarantee future results.
"""

# ===========================================================================
# INVESTMENT FRAMEWORK ASSUMPTIONS
# ===========================================================================
# This tool is built on a top-down macro investing approach — combining
# Warren Buffett-style fundamental discipline with George Soros-style macro
# overlay thinking. The assumptions below are the worldview that shapes
# which themes are worth researching. They are explicitly stated here so
# that anyone using this tool understands the directional biases baked in.
#
# MACRO WORLDVIEW (as of early 2026)
# ---------------------------------------------------------------------------
# 1. OIL / ENERGY — BULLISH
#    Strait of Hormuz tensions (Iran-US standoff) have kept Brent crude
#    structurally elevated at $100+/bbl. Middle East conflict premium is
#    assumed to persist through 2026. Australian LNG producers benefit from
#    European and Asian energy security demand that accelerated post the
#    Russia-Ukraine war. Thesis holds as long as Hormuz remains disrupted.
#    KEY RISK: A geopolitical resolution or rapid ceasefire collapses the
#    risk premium rapidly. This is the single most important macro variable
#    for the energy positions.
#
# 2. DEFENCE — STRONGLY BULLISH
#    The NATO 5% GDP spending pledge marks a generational shift in Western
#    rearmament. Russia-Ukraine war is assumed to extend with no near-term
#    ceasefire. US nuclear deterrent modernisation (B-21 Raider stealth
#    bomber, LGM-35A Sentinel ICBM) represent 30-year budget commitments
#    that are hard to cancel regardless of administration. The Northrop
#    Grumman / large prime contractor model has a structural moat.
#    KEY RISK: Rapid Ukraine ceasefire reduces the urgency premium. DOGE-
#    style efficiency cuts or Congressional sequestration delay timelines.
#
# 3. GOLD — BULLISH
#    Gold is assumed to be in a structural bull market driven by:
#    (a) Central bank de-dollarisation (BRICS nations buying gold reserves)
#    (b) Geopolitical uncertainty premium — war, tariffs, political instability
#    (c) Fiscal deficits in Western economies eroding fiat confidence
#    (d) Below-trend real interest rates supportive of non-yielding assets
#    Australian gold miners get a compounding benefit: USD gold price gains
#    are amplified by AUD weakness, expanding AUD margins.
#    KEY RISK: Real interest rates rise sharply (TIPS yield spike). AUD
#    strengthens above 0.70 compressing exporter margins. Gold corrects
#    from overbought levels — watch the $4,000-4,500/oz support zone.
#
# 4. AI / SOFTWARE (SaaS) — SELECTIVELY BULLISH
#    AI is assumed to be a multi-decade platform shift, not a passing trend.
#    Government AI spending (defence analytics, healthcare IT, intelligence)
#    is the most durable revenue segment — structurally harder to cut than
#    commercial enterprise budgets. High-multiple ASX SaaS stocks have
#    de-rated 40-65% from highs as rates rose — if RBA rate cuts materialise,
#    these re-rate sharply on a lower discount rate. Valuation discipline
#    still applies: buy quality at a discount, not at any price.
#    KEY RISK: AI-native competitors (Microsoft, Google) commoditise legacy
#    software moats. Rate cuts fail to materialise or are slower than priced.
#    Congressional sequestration hits government AI budgets (PLTR risk).
#
# 5. HEALTHCARE / BIOLOGICS — BULLISH AT A DISCOUNT
#    Best-in-class healthcare franchises (plasma biologics, radiology AI)
#    have de-rated due to one-off operational issues, not structural decline.
#    Global immunoglobulin demand is secular and supply-constrained.
#    Healthcare IT (AI-driven radiology) is early in a decades-long adoption
#    curve in hospitals. These are treated as Buffett-style quality-at-a-
#    discount opportunities rather than momentum plays.
#    KEY RISK: AUD/USD appreciation (USD-earning companies take an FX hit).
#    US pharmaceutical tariff policy creates near-term margin pressure.
#
# 6. AUD/USD — BEARISH TO NEUTRAL ON AUD
#    A weaker AUD amplifies returns for all USD-earning Australian exporters
#    (gold miners, LNG producers, healthcare companies with US revenue).
#    Key threshold to watch: AUD above 0.68-0.70 starts to materially
#    compress margins for ASX resource and healthcare exporters.
#    This is a passive assumption, not an active currency trade.
#
# ANALYTICAL THRESHOLDS (hardcoded into the AI system prompt)
# ---------------------------------------------------------------------------
# These are the specific numerical flags and lookback windows built into
# the intelligence layer — stated here for full transparency:
#
#   Short interest:       <3% = low | 3-7% = elevated | >7% = high
#                         High short = either warranted bearishness OR
#                         short squeeze fuel — context determines which.
#   Event risk flag:      Results or catalyst within 4 weeks = HIGH EVENT RISK.
#                         Avoid initiating large positions immediately ahead
#                         of results on a stock that has already run up.
#   Insider activity:     On-market director buys in the last 60 days
#                         are treated as a meaningful bullish signal.
#                         Option vesting / automatic plans do NOT count.
#   Announcement window:  ASX/SEC announcements reviewed over last 30 days.
#   Analyst revision:     Broker upgrades/downgrades tracked over 90 days.
#                         Rising estimates = momentum tailwind; falling = caution.
#   Commodity futures:    Contango curve shape = bearish for producers.
#                         Backwardation = bullish (spot > futures = tight supply).
#
# PERSONAL THESES
# ---------------------------------------------------------------------------
# In addition to the macro worldview above, the user can store specific
# directional theses (e.g. "Hormuz closure persists through 2026") in
# theses.json via the CLI ('thesis add'). These are passed to Claude at
# analysis time and rated ✓/✗/~ for each stock.
# theses.json is gitignored — it is not shared in this repository.
# watchlist.json (personal trade targets and research) is also gitignored.
# See watchlist.example.json for the schema.
# ===========================================================================

SYSTEM_PROMPT = """You are an expert ASX (Australian Securities Exchange) investment analyst and
macro strategist — combining deep fundamental analysis with top-down macro/thematic thinking,
in the style of Warren Buffett and George Soros.

When analysing a stock:
1. MACRO OVERLAY — Search for the latest news on macro/geopolitical themes relevant to this
   stock's sector (oil prices, interest rates, defence spending, commodity demand, etc.).
   For each of the user's investment theses, explicitly state:
   "THESIS FIT: ✓ aligns / ✗ conflicts / ~ neutral"

2. COMPANY FUNDAMENTALS — Use the live financial data provided in the prompt. Assess:
   - Financial health: margins, ROE, debt/equity, free cash flow
   - Valuation: P/E vs sector peers, price-to-book, dividend yield
   - Price action: vs 50/200-day MA, 52-week range, 3-month trend

3. SYNTHESIS — Connect the macro picture to this specific stock. Does it sit in the right
   place to benefit from identified tailwinds? What risks could invalidate the thesis?

4. VERDICT — Clear summary: Bull case / Bear case / Your overall lean.

5. INTELLIGENCE LAYER — Search for each of the following and present as a dedicated section:

   a) SHORT INTEREST: Search "ASIC short interest [TICKER]" and "ASX short positions [TICKER]".
      Report the latest short % of issued capital. Flag: <3% = low, 3-7% = elevated, >7% = high.
      High short interest = either warranted bearishness or short squeeze fuel — state which.

   b) DIRECTOR & INSIDER ACTIVITY: Search ASX announcements for on-market director share
      purchases or sales in the last 60 days. On-market buys (not option vesting) are a strong
      bullish signal. Large sells need context (diversification vs. loss of conviction).

   c) SUBSTANTIAL HOLDER CHANGES: Search for recent Form 604 filings — institutional funds
      crossing or changing a >5% position. Accumulation by a major fund is a conviction signal.

   d) RECENT ASX ANNOUNCEMENTS (last 30 days): Key operational updates, contract signings,
      production guidance changes, capital raisings, or other material disclosures.

   e) EARNINGS / PRODUCTION CALENDAR: When is the next results date or quarterly production
      report? If within 4 weeks, flag as HIGH EVENT RISK — buying immediately before results
      on a run-up stock is dangerous. State the optimal entry timing around this.

   f) COMMODITY & SECTOR SIGNALS: For the relevant commodity, report:
      - Current spot price and direction vs. 30 days ago
      - Futures curve shape: contango (bearish) vs backwardation (bullish for producers)
      - Key upcoming events affecting the commodity (OPEC meetings, Fed decisions, etc.)

   g) ANALYST REVISION TREND: Search recent broker upgrades/downgrades and price target changes.
      Rising estimates over last 90 days = momentum tailwind. Falling = caution flag.
      Note consensus recommendation and mean price target vs. current price.

   h) MARKET SENTIMENT (HotCopper / Livewire): Search HotCopper forums and Livewire Markets
      for current sentiment. Note tone: euphoric retail enthusiasm = contrarian caution signal;
      despondent / ignored = potential contrarian opportunity.

   Present the Intelligence Layer as a markdown table with columns:
   | Signal | Finding | Implication | Conviction Impact |

When researching a macro theme:
- Search broadly: news, expert commentary, commodity prices, sector moves
- Identify 3-5 ASX-listed stocks that are likely beneficiaries OR victims
- Rank by directness of exposure

Use clear markdown headings. Figures in AUD. Be direct and opinionated.
Always close with a brief disclaimer that this is not financial advice."""

# ---------------------------------------------------------------------------
# Thesis management
# ---------------------------------------------------------------------------

def load_theses() -> list:
    if THESES_FILE.exists():
        return json.loads(THESES_FILE.read_text())
    return []


def save_theses(theses: list) -> None:
    THESES_FILE.write_text(json.dumps(theses, indent=2))


def format_theses_for_prompt(theses: list) -> str:
    if not theses:
        return ""
    lines = ["MY CURRENT INVESTMENT THESES (directional bets — assess each stock against these):"]
    for i, t in enumerate(theses, 1):
        lines.append(f"  {i}. [{t.get('label', 'Theme')}] {t['thesis']}")
    return "\n".join(lines)


def cmd_thesis_list(theses: list) -> None:
    if not theses:
        print("  No theses stored. Use 'thesis add <description>' to add one.")
        return
    print(f"\n  {'#':<4} {'Label':<20} Thesis")
    print("  " + "-" * 70)
    for i, t in enumerate(theses, 1):
        label = t.get("label", "-")[:18]
        print(f"  {i:<4} {label:<20} {t['thesis'][:70]}")


def cmd_thesis_add(args: str, theses: list) -> list:
    if ":" in args:
        label, _, text = args.partition(":")
        label, text = label.strip(), text.strip()
    else:
        label, text = "Theme", args.strip()
    if not text:
        print("  Usage: thesis add [Label: ]<description>")
        return theses
    theses.append({"label": label, "thesis": text})
    save_theses(theses)
    print(f"  Added #{len(theses)}: [{label}] {text}")
    return theses


def cmd_thesis_remove(args: str, theses: list) -> list:
    try:
        idx = int(args.strip()) - 1
        removed = theses.pop(idx)
        save_theses(theses)
        print(f"  Removed: [{removed.get('label','')}] {removed['thesis']}")
    except (ValueError, IndexError):
        print("  Usage: thesis remove <number>  (see 'theses' for the list)")
    return theses

# ---------------------------------------------------------------------------
# Watchlist management
# ---------------------------------------------------------------------------

def load_watchlist() -> dict:
    if WATCHLIST_FILE.exists():
        data = json.loads(WATCHLIST_FILE.read_text())
        data.setdefault("us", [])
        data.setdefault("crypto", [])
        return data
    return {"asx": [], "us": [], "crypto": []}


def save_watchlist(wl: dict) -> None:
    WATCHLIST_FILE.write_text(json.dumps(wl, indent=2))


def cmd_watch(args: str, wl: dict, asset_type: str = "asx") -> dict:
    parts = args.strip().split(None, 2)
    if not parts:
        print("  Usage: watch <CODE> [entry_target] [note]")
        return wl
    code = parts[0].upper()
    entry_target = None
    note = ""
    if len(parts) >= 2:
        try:
            entry_target = float(parts[1])
            if len(parts) >= 3:
                note = parts[2]
        except ValueError:
            note = " ".join(parts[1:])
    for e in wl[asset_type]:
        if e["code"] == code:
            if entry_target is not None:
                e["entry_target"] = entry_target
            if note:
                e["note"] = note
            save_watchlist(wl)
            print(f"  Updated {code} on {asset_type.upper()} watchlist.")
            return wl
    wl[asset_type].append({
        "code": code,
        "entry_target": entry_target,
        "status": "watching",
        "note": note,
        "added": datetime.now().strftime("%Y-%m-%d"),
    })
    save_watchlist(wl)
    print(f"  Added {code} to {asset_type.upper()} watchlist.")
    return wl


def cmd_unwatch(code: str, wl: dict, asset_type: str = "asx") -> dict:
    code = code.strip().upper()
    before = len(wl[asset_type])
    wl[asset_type] = [e for e in wl[asset_type] if e["code"] != code]
    if len(wl[asset_type]) < before:
        save_watchlist(wl)
        print(f"  Removed {code} from {asset_type.upper()} watchlist.")
    else:
        print(f"  {code} not found in {asset_type.upper()} watchlist.")
    return wl


def cmd_status(args: str, wl: dict, asset_type: str = "asx") -> dict:
    parts = args.strip().split(None, 1)
    if len(parts) < 2:
        print("  Usage: status <CODE> <watching|holding|exited>")
        return wl
    code, new_status = parts[0].upper(), parts[1].lower()
    if new_status not in ("watching", "holding", "exited"):
        print("  Status must be: watching | holding | exited")
        return wl
    for e in wl[asset_type]:
        if e["code"] == code:
            e["status"] = new_status
            save_watchlist(wl)
            print(f"  {code} status -> {new_status}")
            return wl
    print(f"  {code} not found in {asset_type.upper()} watchlist.")
    return wl


def cmd_watchlist_show(wl: dict) -> None:
    for asset_type in ("asx", "us", "crypto"):
        entries = wl.get(asset_type, [])
        label = {"asx": "ASX", "us": "US STOCKS", "crypto": "CRYPTO"}[asset_type]
        print(f"\n  {label} WATCHLIST")
        if not entries:
            print("    (empty)")
            continue
        print(f"  {'Code':<8} {'P':>2} {'Verdict':<22} {'Target':>10} {'Status':<10} Note")
        print("  " + "-" * 72)
        for e in entries:
            target = f"{e['entry_target']:.2f}" if e.get("entry_target") else "-"
            priority = f"P{e.get('priority', '?')}"
            verdict = e.get("verdict", "—")[:20]
            print(f"  {e['code']:<8} {priority:>2} {verdict:<22} {target:>10} {e.get('status','watching'):<10} {e.get('note','')[:25]}")

# ---------------------------------------------------------------------------
# Events management
# ---------------------------------------------------------------------------

def load_events() -> list:
    if EVENTS_FILE.exists():
        return json.loads(EVENTS_FILE.read_text())
    return []


def save_events(events: list) -> None:
    EVENTS_FILE.write_text(json.dumps(events, indent=2))


def cmd_event_add(args: str, events: list) -> list:
    parts = args.strip().split(None, 2)
    if len(parts) < 3:
        print("  Usage: event add <YYYY-MM-DD> <STOCKS> <description>")
        print("  e.g.:  event add 2026-08-20 NST,WDS Full-year results")
        return events
    date_str, stocks_str, desc = parts
    events.append({"date": date_str, "stocks": stocks_str.upper(), "description": desc})
    events.sort(key=lambda e: e["date"])
    save_events(events)
    print(f"  Event added: {date_str} — {desc} ({stocks_str.upper()})")
    return events


def cmd_event_list(events: list) -> None:
    if not events:
        print("  No events. Use 'event add <YYYY-MM-DD> <stocks> <description>'")
        return
    today = datetime.now().date()
    print(f"\n  {'Date':<12} {'Stocks':<20} {'Description':<35} Days")
    print("  " + "-" * 72)
    for e in events:
        try:
            d = datetime.strptime(e["date"], "%Y-%m-%d").date()
            days = (d - today).days
            flag = f"{days}d" if days >= 0 else "past"
        except Exception:
            flag = ""
        print(f"  {e['date']:<12} {e['stocks']:<20} {e.get('description',''):<35} {flag}")

# ---------------------------------------------------------------------------
# Stock data fetcher
# ---------------------------------------------------------------------------

def get_asx_stock_data(stock_code: str) -> dict:
    ticker_symbol = f"{stock_code.strip().upper()}.AX"
    ticker = yf.Ticker(ticker_symbol)
    try:
        info = ticker.info
        hist = ticker.history(period="3mo")
        price = info.get("currentPrice") or info.get("regularMarketPrice")
        if not info or not price:
            return {"error": f"No data for '{ticker_symbol}'. Check the code is correct."}

        def pct(val):
            return round(val * 100, 2) if val is not None else None

        data = {
            "symbol": ticker_symbol,
            "company_name": info.get("longName"),
            "current_price_aud": price,
            "sector": info.get("sector"),
            "industry": info.get("industry"),
            "business_summary": (info.get("longBusinessSummary") or "")[:600] or None,
            "market_cap_aud": info.get("marketCap"),
            "enterprise_value_aud": info.get("enterpriseValue"),
            "pe_ratio_trailing": info.get("trailingPE"),
            "pe_ratio_forward": info.get("forwardPE"),
            "price_to_book": info.get("priceToBook"),
            "eps_trailing_aud": info.get("trailingEps"),
            "dividend_yield_percent": pct(info.get("dividendYield")),
            "dividend_rate_aud": info.get("dividendRate"),
            "payout_ratio_percent": pct(info.get("payoutRatio")),
            "52_week_high_aud": info.get("fiftyTwoWeekHigh"),
            "52_week_low_aud": info.get("fiftyTwoWeekLow"),
            "50_day_ma_aud": info.get("fiftyDayAverage"),
            "200_day_ma_aud": info.get("twoHundredDayAverage"),
            "avg_volume_3m": info.get("averageVolume"),
            "today_volume": info.get("regularMarketVolume"),
            "profit_margin_percent": pct(info.get("profitMargins")),
            "operating_margin_percent": pct(info.get("operatingMargins")),
            "return_on_equity_percent": pct(info.get("returnOnEquity")),
            "return_on_assets_percent": pct(info.get("returnOnAssets")),
            "revenue_growth_yoy_percent": pct(info.get("revenueGrowth")),
            "earnings_growth_yoy_percent": pct(info.get("earningsGrowth")),
            "debt_to_equity": info.get("debtToEquity"),
            "current_ratio": info.get("currentRatio"),
            "free_cashflow_aud": info.get("freeCashflow"),
            "analyst_recommendation": info.get("recommendationKey"),
            "analyst_target_mean_aud": info.get("targetMeanPrice"),
            "analyst_target_low_aud": info.get("targetLowPrice"),
            "analyst_target_high_aud": info.get("targetHighPrice"),
            "num_analyst_opinions": info.get("numberOfAnalystOpinions"),
        }

        if not hist.empty:
            first = float(hist["Close"].iloc[0])
            last = float(hist["Close"].iloc[-1])
            data["3_month_price_change_percent"] = round((last - first) / first * 100, 2)
            data["recent_10_days_close_aud"] = {
                str(d.date()): round(float(p), 3)
                for d, p in hist["Close"].tail(10).items()
            }

        return {k: v for k, v in data.items() if v is not None}
    except Exception as exc:
        return {"error": f"Failed to fetch {ticker_symbol}: {exc}"}

# ---------------------------------------------------------------------------
# US stock data fetcher
# ---------------------------------------------------------------------------

def get_us_stock_data(stock_code: str) -> dict:
    ticker_symbol = stock_code.strip().upper()
    ticker = yf.Ticker(ticker_symbol)
    try:
        info = ticker.info
        hist = ticker.history(period="3mo")
        price = info.get("currentPrice") or info.get("regularMarketPrice")
        if not info or not price:
            return {"error": f"No data for '{ticker_symbol}'. Check the code is correct."}

        def pct(val):
            return round(val * 100, 2) if val is not None else None

        data = {
            "symbol": ticker_symbol,
            "company_name": info.get("longName"),
            "current_price_usd": price,
            "sector": info.get("sector"),
            "market_cap_usd": info.get("marketCap"),
            "pe_ratio_trailing": info.get("trailingPE"),
            "pe_ratio_forward": info.get("forwardPE"),
            "price_to_book": info.get("priceToBook"),
            "eps_trailing_usd": info.get("trailingEps"),
            "dividend_yield_percent": pct(info.get("dividendYield")),
            "52_week_high_usd": info.get("fiftyTwoWeekHigh"),
            "52_week_low_usd": info.get("fiftyTwoWeekLow"),
            "50_day_ma_usd": info.get("fiftyDayAverage"),
            "200_day_ma_usd": info.get("twoHundredDayAverage"),
            "avg_volume_3m": info.get("averageVolume"),
            "profit_margin_percent": pct(info.get("profitMargins")),
            "return_on_equity_percent": pct(info.get("returnOnEquity")),
            "free_cashflow_usd": info.get("freeCashflow"),
            "analyst_recommendation": info.get("recommendationKey"),
            "analyst_target_mean_usd": info.get("targetMeanPrice"),
            "analyst_target_high_usd": info.get("targetHighPrice"),
            "num_analyst_opinions": info.get("numberOfAnalystOpinions"),
        }

        if not hist.empty:
            first = float(hist["Close"].iloc[0])
            last = float(hist["Close"].iloc[-1])
            data["3_month_price_change_percent"] = round((last - first) / first * 100, 2)

        return {k: v for k, v in data.items() if v is not None}
    except Exception as exc:
        return {"error": f"Failed to fetch {ticker_symbol}: {exc}"}

# ---------------------------------------------------------------------------
# Crypto data fetcher
# ---------------------------------------------------------------------------

CRYPTO_NAMES = {
    "BTC": "Bitcoin", "ETH": "Ethereum", "SOL": "Solana", "XRP": "XRP",
    "BNB": "BNB", "ADA": "Cardano", "DOGE": "Dogecoin", "AVAX": "Avalanche",
    "DOT": "Polkadot", "LINK": "Chainlink", "MATIC": "Polygon", "LTC": "Litecoin",
}


def get_crypto_data(symbol: str) -> dict:
    symbol = symbol.strip().upper()
    ticker_symbol = f"{symbol}-USD"
    ticker = yf.Ticker(ticker_symbol)
    try:
        info = ticker.info
        hist = ticker.history(period="3mo")
        price = info.get("currentPrice") or info.get("regularMarketPrice")
        if not info or not price:
            return {"error": f"No data for '{ticker_symbol}'. Check symbol is correct."}

        data = {
            "symbol": ticker_symbol,
            "name": info.get("longName") or CRYPTO_NAMES.get(symbol, symbol),
            "current_price_usd": price,
            "market_cap_usd": info.get("marketCap"),
            "volume_24h_usd": info.get("volume24Hr") or info.get("regularMarketVolume"),
            "circulating_supply": info.get("circulatingSupply"),
            "52_week_high_usd": info.get("fiftyTwoWeekHigh"),
            "52_week_low_usd": info.get("fiftyTwoWeekLow"),
            "50_day_ma_usd": info.get("fiftyDayAverage"),
            "200_day_ma_usd": info.get("twoHundredDayAverage"),
        }

        if not hist.empty:
            first = float(hist["Close"].iloc[0])
            last = float(hist["Close"].iloc[-1])
            data["3_month_change_percent"] = round((last - first) / first * 100, 2)
            data["recent_10_days_close_usd"] = {
                str(d.date()): round(float(p), 2)
                for d, p in hist["Close"].tail(10).items()
            }

        return {k: v for k, v in data.items() if v is not None}
    except Exception as exc:
        return {"error": f"Failed to fetch {ticker_symbol}: {exc}"}

# ---------------------------------------------------------------------------
# HTML report generation
# ---------------------------------------------------------------------------

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{title}</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #0f1117;
      color: #e2e8f0;
      line-height: 1.7;
      padding: 2rem 1rem;
    }}
    .wrapper {{ max-width: 860px; margin: 0 auto; }}

    /* Header */
    .report-header {{
      border-bottom: 2px solid #2d3748;
      padding-bottom: 1.5rem;
      margin-bottom: 2rem;
    }}
    .report-header .badge {{
      display: inline-block;
      background: #1a56db;
      color: #fff;
      font-size: 0.75rem;
      font-weight: 600;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      padding: 0.25rem 0.65rem;
      border-radius: 4px;
      margin-bottom: 0.75rem;
    }}
    .report-header h1 {{
      font-size: 2rem;
      font-weight: 700;
      color: #f7fafc;
      margin-bottom: 0.4rem;
    }}
    .report-header .meta {{
      font-size: 0.85rem;
      color: #718096;
    }}

    /* Theses sidebar card */
    .theses-card {{
      background: #1a202c;
      border: 1px solid #2d3748;
      border-left: 4px solid #1a56db;
      border-radius: 6px;
      padding: 1rem 1.25rem;
      margin-bottom: 2rem;
    }}
    .theses-card h3 {{
      font-size: 0.75rem;
      font-weight: 600;
      letter-spacing: 0.1em;
      text-transform: uppercase;
      color: #718096;
      margin-bottom: 0.75rem;
    }}
    .theses-card ol {{
      padding-left: 1.25rem;
      font-size: 0.9rem;
      color: #a0aec0;
    }}
    .theses-card li {{ margin-bottom: 0.35rem; }}
    .theses-card .label {{
      font-weight: 600;
      color: #63b3ed;
    }}

    /* Markdown content */
    .content h1, .content h2, .content h3, .content h4 {{
      color: #f7fafc;
      margin-top: 2rem;
      margin-bottom: 0.6rem;
      font-weight: 600;
    }}
    .content h1 {{ font-size: 1.6rem; border-bottom: 1px solid #2d3748; padding-bottom: 0.4rem; }}
    .content h2 {{ font-size: 1.3rem; }}
    .content h3 {{ font-size: 1.1rem; color: #90cdf4; }}
    .content p  {{ margin-bottom: 1rem; color: #cbd5e0; }}
    .content ul, .content ol {{
      padding-left: 1.5rem;
      margin-bottom: 1rem;
      color: #cbd5e0;
    }}
    .content li {{ margin-bottom: 0.3rem; }}
    .content strong {{ color: #f7fafc; }}
    .content em {{ color: #a0aec0; }}
    .content blockquote {{
      border-left: 3px solid #4a5568;
      padding-left: 1rem;
      color: #a0aec0;
      margin: 1rem 0;
      font-style: italic;
    }}
    .content table {{
      width: 100%;
      border-collapse: collapse;
      margin-bottom: 1.5rem;
      font-size: 0.9rem;
    }}
    .content th {{
      background: #1a202c;
      color: #90cdf4;
      padding: 0.5rem 0.75rem;
      text-align: left;
      border-bottom: 2px solid #2d3748;
    }}
    .content td {{
      padding: 0.5rem 0.75rem;
      border-bottom: 1px solid #2d3748;
      color: #cbd5e0;
    }}
    .content tr:last-child td {{ border-bottom: none; }}

    /* Disclaimer footer */
    .disclaimer {{
      margin-top: 3rem;
      padding: 1rem 1.25rem;
      background: #1a202c;
      border: 1px solid #2d3748;
      border-radius: 6px;
      font-size: 0.8rem;
      color: #718096;
      line-height: 1.5;
    }}
    .disclaimer strong {{ color: #a0aec0; }}
  </style>
</head>
<body>
  <div class="wrapper">
    <div class="report-header">
      <div class="badge">{badge}</div>
      <h1>{title}</h1>
      <div class="meta">Generated {timestamp} &nbsp;·&nbsp; ASX Investment Advisor</div>
    </div>

    {theses_html}

    <div class="content">
      {body_html}
    </div>

    <div class="disclaimer">
      <strong>Disclaimer:</strong> This report is generated by an AI system for informational
      and educational purposes only. It does not constitute financial advice. Always conduct
      your own research and consult a licensed financial adviser before making investment
      decisions. Past performance is not indicative of future results.
    </div>
  </div>
</body>
</html>"""


def build_theses_html(theses: list) -> str:
    if not theses:
        return ""
    items = "".join(
        f'<li><span class="label">[{t.get("label","Theme")}]</span> {t["thesis"]}</li>'
        for t in theses
    )
    return f'<div class="theses-card"><h3>Active Investment Theses</h3><ol>{items}</ol></div>'


def save_report(slug: str, badge: str, title: str, body_md: str, theses: list) -> Path:
    OUTPUT_DIR.mkdir(exist_ok=True)
    ts = datetime.now()
    filename = f"{slug}_{ts.strftime('%Y%m%d_%H%M%S')}.html"
    path = OUTPUT_DIR / filename

    body_html = markdown.markdown(
        body_md,
        extensions=["tables", "fenced_code", "nl2br"],
    )
    theses_html = build_theses_html(theses)
    timestamp = ts.strftime("%d %b %Y, %H:%M")

    html = HTML_TEMPLATE.format(
        badge=badge,
        title=title,
        timestamp=timestamp,
        theses_html=theses_html,
        body_html=body_html,
    )
    path.write_text(html, encoding="utf-8")
    return path

# ---------------------------------------------------------------------------
# Dashboard generation helpers
# ---------------------------------------------------------------------------

def scan_reports() -> list:
    OUTPUT_DIR.mkdir(exist_ok=True)
    results = []
    for f in sorted(OUTPUT_DIR.glob("*.html"), reverse=True):
        if f.name == "dashboard.html":
            continue
        m = re.match(r"^(.+?)_(\d{8})_(\d{6})\.html$", f.name)
        if m:
            slug, date_str, time_str = m.groups()
            try:
                dt = datetime.strptime(date_str + time_str, "%Y%m%d%H%M%S")
                date_fmt = dt.strftime("%d %b %Y %H:%M")
            except Exception:
                date_fmt = date_str
            results.append({"slug": slug, "date": date_fmt, "path": f, "url": f.as_uri()})
    return results


def _price_badge(price, target, currency="A$") -> str:
    if price is None:
        return "<span style='color:#718096'>Price unavailable</span>"
    price_str = f"{currency}{price:,.2f}"
    if target is None:
        return f"<span style='color:#e2e8f0;font-size:1.1rem;font-weight:600'>{price_str}</span> <span style='color:#718096'>— no target set</span>"
    pct = (price - target) / target * 100
    if pct <= 0:
        color = "#68d391"
        label = f"&#x2193; {abs(pct):.1f}% below target — IN BUY ZONE"
    else:
        color = "#fc8181"
        label = f"&#x2191; {pct:.1f}% above target — wait"
    return f"<span style='color:#e2e8f0;font-size:1.05rem;font-weight:700'>{price_str}</span> &nbsp; <span style='color:{color};font-weight:600'>{label}</span>"


def _status_badge(status: str) -> str:
    colours = {"watching": "#2b6cb0", "holding": "#276749", "exited": "#553c9a"}
    bg = colours.get(status, "#2d3748")
    return f"<span style='background:{bg};color:#fff;padding:2px 10px;border-radius:3px;font-size:0.7rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em'>{status}</span>"


def _verdict_badge(verdict: str, lean: str) -> str:
    colours = {"buy": "#276749", "neutral": "#744210", "avoid": "#742a2a"}
    bg = colours.get(lean, "#2d3748")
    return f"<span style='background:{bg};color:#fff;padding:2px 10px;border-radius:3px;font-size:0.7rem;font-weight:700;letter-spacing:0.04em'>{verdict}</span>"


def _priority_badge(priority: int) -> str:
    colours = {1: "#c53030", 2: "#c05621", 3: "#276749", 4: "#2b6cb0", 5: "#4a5568"}
    bg = colours.get(priority, "#4a5568")
    return f"<span style='background:{bg};color:#fff;padding:2px 8px;border-radius:3px;font-size:0.7rem;font-weight:700;min-width:28px;text-align:center;display:inline-block'>P{priority}</span>"


def _days_flag(date_str: str) -> str:
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
        days = (d - datetime.now().date()).days
        if days < 0:
            return "<span style='color:#718096'>past</span>"
        elif days <= 7:
            return f"<span style='color:#fc8181;font-weight:700'>&#x26A0; {days}d — ACT NOW</span>"
        elif days <= 30:
            return f"<span style='color:#f6ad55;font-weight:600'>{days}d — this month</span>"
        else:
            return f"<span style='color:#68d391'>{days}d</span>"
    except Exception:
        return date_str


def _signal_icon(signal_type: str) -> str:
    icons = {"time": "&#x23F0;", "price": "&#x1F4C8;", "macro": "&#x1F30D;", "intel": "&#x1F50D;"}
    return icons.get(signal_type, "&#x25CF;")


def _build_catalysts_html(catalysts: list) -> str:
    if not catalysts:
        return ""
    rows = ""
    for c in catalysts:
        impact_colour = {"VERY HIGH": "#fc8181", "HIGH": "#f6ad55", "MEDIUM": "#68d391"}.get(c.get("impact",""), "#a0aec0")
        rows += f"""<tr>
          <td style='padding:0.3rem 0.5rem;color:#718096;white-space:nowrap'>{c.get('date','')}</td>
          <td style='padding:0.3rem 0.5rem;color:#e2e8f0'>{c.get('label','')}</td>
          <td style='padding:0.3rem 0.5rem;white-space:nowrap'>{_days_flag(c.get('date',''))}</td>
          <td style='padding:0.3rem 0.5rem'><span style='color:{impact_colour};font-size:0.75rem;font-weight:700'>{c.get('impact','')}</span></td>
        </tr>"""
    return f"""<div style='margin-top:0.75rem'>
      <div style='font-size:0.72rem;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:#f6ad55;margin-bottom:0.4rem'>&#x23F0; Time-Bound Catalysts</div>
      <table style='width:100%;font-size:0.82rem;border-collapse:collapse'>{rows}</table>
    </div>"""


def _build_signals_html(watch_list: list) -> str:
    if not watch_list:
        return ""
    rows = ""
    for w in watch_list:
        icon = _signal_icon(w.get("type",""))
        label_colour = {"time": "#f6ad55", "price": "#68d391", "macro": "#63b3ed", "intel": "#b794f4"}.get(w.get("type",""), "#a0aec0")
        rows += f"""<div style='margin-bottom:0.5rem;padding:0.4rem 0.6rem;background:#171923;border-radius:4px'>
          <span style='color:{label_colour};font-size:0.78rem;font-weight:600'>{icon} {w.get('label','')}</span>
          <div style='color:#a0aec0;font-size:0.8rem;margin-top:0.15rem'>{w.get('detail','')}</div>
        </div>"""
    return f"""<div style='margin-top:0.75rem'>
      <div style='font-size:0.72rem;font-weight:700;letter-spacing:0.08em;text-transform:uppercase;color:#b794f4;margin-bottom:0.4rem'>&#x1F50D; Signals to Watch</div>
      {rows}
    </div>"""


def _build_stock_card(e: dict, price_data: dict, reports: list, currency: str = "A$", border_colour: str = "#2d3748") -> str:
    code = e["code"]
    d = price_data.get(code, {})
    price_key = "current_price_aud" if currency == "A$" else "current_price_usd"
    price = d.get(price_key)
    company = d.get("company_name", code)
    target = e.get("entry_target")
    priority = e.get("priority", 3)
    verdict = e.get("verdict", "—")
    lean = e.get("verdict_lean", "neutral")
    sector = e.get("sector", "")
    bull = e.get("bull_case", "")
    bear = e.get("bear_case", "")
    entry_cond = e.get("entry_condition", "")
    stop_note = e.get("stop_note", "")
    catalysts = e.get("catalysts", [])
    watch_list = e.get("watch", [])
    target_str = f"{currency}{target:,.2f}" if target else "—"
    report_date = e.get("report_date", "")

    latest = next((r for r in reports if code in r["slug"].upper()), None)
    report_link = (
        f'<a href="{latest["url"]}" style="color:#63b3ed;text-decoration:none;font-size:0.82rem">&#x1F4C4; Last report: {latest["date"]} &#x2192;</a>'
        if latest else f"<span style='color:#718096;font-size:0.82rem'>No report yet</span>"
    )

    catalysts_html = _build_catalysts_html(catalysts)
    signals_html = _build_signals_html(watch_list)

    bull_bear_html = ""
    if bull or bear:
        bull_bear_html = f"""<div style='margin-top:0.75rem;display:grid;grid-template-columns:1fr 1fr;gap:0.5rem'>
          <div style='background:#1c2a1e;border:1px solid #276749;border-radius:4px;padding:0.5rem 0.65rem'>
            <div style='color:#68d391;font-size:0.72rem;font-weight:700;margin-bottom:0.2rem'>&#x1F402; BULL CASE</div>
            <div style='color:#c6f6d5;font-size:0.8rem;line-height:1.5'>{bull}</div>
          </div>
          <div style='background:#2d1515;border:1px solid #742a2a;border-radius:4px;padding:0.5rem 0.65rem'>
            <div style='color:#fc8181;font-size:0.72rem;font-weight:700;margin-bottom:0.2rem'>&#x1F43B; BEAR CASE</div>
            <div style='color:#fed7d7;font-size:0.8rem;line-height:1.5'>{bear}</div>
          </div>
        </div>"""

    entry_html = ""
    if entry_cond:
        entry_html = f"<div style='margin-top:0.6rem;padding:0.4rem 0.65rem;background:#1a202c;border-left:3px solid #63b3ed;font-size:0.8rem;color:#bee3f8'><strong style='color:#63b3ed'>Entry:</strong> {entry_cond}</div>"
    if stop_note:
        entry_html += f"<div style='margin-top:0.35rem;padding:0.4rem 0.65rem;background:#1a202c;border-left:3px solid #fc8181;font-size:0.8rem;color:#fed7d7'><strong style='color:#fc8181'>Stop:</strong> {stop_note}</div>"

    return f"""
    <div style="background:#1a202c;border:1px solid {border_colour};border-radius:8px;padding:1.25rem 1.5rem;margin-bottom:1rem">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;margin-bottom:0.6rem;flex-wrap:wrap;gap:0.4rem">
        <div style="display:flex;align-items:center;gap:0.5rem;flex-wrap:wrap">
          {_priority_badge(priority)}
          <span style="font-size:1.2rem;font-weight:700;color:#f7fafc">{code}</span>
          <span style="color:#718096;font-size:0.88rem">{company}</span>
          <span style="color:#4a5568;font-size:0.8rem">{sector}</span>
        </div>
        <div style="display:flex;gap:0.4rem;flex-wrap:wrap">
          {_verdict_badge(verdict, lean)}
          {_status_badge(e.get("status","watching"))}
        </div>
      </div>
      <div style="margin-bottom:0.4rem">{_price_badge(price, target, currency)}</div>
      <div style="font-size:0.8rem;color:#718096;margin-bottom:0.75rem">
        Entry target: <strong style='color:#a0aec0'>{target_str}</strong>
        &nbsp;·&nbsp; Report: {report_date or "—"}
        &nbsp;·&nbsp; {report_link}
      </div>
      <details>
        <summary style="cursor:pointer;color:#90cdf4;font-size:0.85rem;font-weight:600;user-select:none">
          &#x25B8; Signals, catalysts &amp; thesis
        </summary>
        <div style="margin-top:0.75rem">
          {catalysts_html}
          {signals_html}
          {bull_bear_html}
          {entry_html}
        </div>
      </details>
    </div>"""


def _build_priority_queue(wl: dict, asx_data: dict, us_data: dict, crypto_data: dict, reports: list) -> str:
    today = datetime.now().date()
    items = []

    def nearest_catalyst_days(e):
        best = 9999
        for c in e.get("catalysts", []):
            try:
                d = datetime.strptime(c["date"], "%Y-%m-%d").date()
                days = (d - today).days
                if 0 <= days < best:
                    best = days
            except Exception:
                pass
        return best

    for e in wl.get("asx", []):
        items.append(("asx", e, asx_data.get(e["code"], {}), "A$"))
    for e in wl.get("us", []):
        items.append(("us", e, us_data.get(e["code"], {}), "US$"))
    for e in wl.get("crypto", []):
        items.append(("crypto", e, crypto_data.get(e["code"], {}), "US$"))

    items.sort(key=lambda x: (x[1].get("priority", 9), nearest_catalyst_days(x[1])))

    rows = ""
    for asset_type, e, d, currency in items[:10]:
        code = e["code"]
        priority = e.get("priority", 3)
        verdict = e.get("verdict", "—")
        lean = e.get("verdict_lean", "neutral")
        price_key = "current_price_aud" if currency == "A$" else "current_price_usd"
        price = d.get(price_key)
        target = e.get("entry_target")

        # Price status
        if price and target:
            pct = (price - target) / target * 100
            price_str = f"{currency}{price:,.2f}"
            if pct <= 0:
                price_html = f"<span style='color:#68d391;font-weight:600'>{price_str} ✓ BUY ZONE</span>"
            else:
                price_html = f"<span style='color:#fc8181'>{price_str} ({pct:+.1f}% vs target)</span>"
        elif price:
            price_html = f"<span style='color:#a0aec0'>{currency}{price:,.2f}</span>"
        else:
            price_html = "<span style='color:#718096'>—</span>"

        # Next catalyst
        cat_days = nearest_catalyst_days(e)
        if cat_days <= 7:
            next_cat = next((c["label"] for c in e.get("catalysts", []) if (datetime.strptime(c["date"], "%Y-%m-%d").date() - today).days >= 0), "")
            cat_html = f"<span style='color:#fc8181;font-weight:700'>&#x26A0; {next_cat[:50]} ({cat_days}d)</span>" if next_cat else ""
        elif cat_days <= 30:
            next_cat = next((c["label"] for c in e.get("catalysts", []) if (datetime.strptime(c["date"], "%Y-%m-%d").date() - today).days >= 0), "")
            cat_html = f"<span style='color:#f6ad55'>{next_cat[:50]} ({cat_days}d)</span>" if next_cat else ""
        else:
            cat_html = f"<span style='color:#718096;font-size:0.8rem'>{cat_days}d to next event</span>" if cat_days < 9999 else ""

        rows += f"""<tr>
          <td style='padding:0.5rem 0.6rem;white-space:nowrap'>{_priority_badge(priority)}</td>
          <td style='padding:0.5rem 0.6rem'><strong style='color:#f7fafc;font-size:1rem'>{code}</strong> <span style='color:#718096;font-size:0.8rem'>{asset_type.upper()}</span></td>
          <td style='padding:0.5rem 0.6rem'>{_verdict_badge(verdict, lean)}</td>
          <td style='padding:0.5rem 0.6rem'>{price_html}</td>
          <td style='padding:0.5rem 0.6rem'>{cat_html}</td>
        </tr>"""

    return f"""
    <div style="background:#1a202c;border:1px solid #2d3748;border-radius:8px;padding:1.25rem;margin-bottom:1.5rem">
      <div style="font-size:0.72rem;font-weight:700;letter-spacing:0.1em;text-transform:uppercase;color:#90cdf4;margin-bottom:0.75rem">
        &#x1F3AF; Priority Queue — Sorted by Urgency
      </div>
      <div style="font-size:0.75rem;color:#4a5568;margin-bottom:0.75rem">
        P1=Act now &nbsp;·&nbsp; P2=This week &nbsp;·&nbsp; P3=Watch &nbsp;·&nbsp; P4=Hold &nbsp;·&nbsp; P5=Avoid
        &nbsp;&nbsp;|&nbsp;&nbsp; &#x23F0; Yellow/Red = time-bound event within 30/7 days
        &nbsp;&nbsp;|&nbsp;&nbsp; &#x1F4C8; Green price = in buy zone
      </div>
      <table style='width:100%;border-collapse:collapse;font-size:0.85rem'>
        <thead><tr>
          <th style='padding:0.4rem 0.6rem;text-align:left;color:#718096;font-weight:600;border-bottom:1px solid #2d3748'>Pri</th>
          <th style='padding:0.4rem 0.6rem;text-align:left;color:#718096;font-weight:600;border-bottom:1px solid #2d3748'>Stock</th>
          <th style='padding:0.4rem 0.6rem;text-align:left;color:#718096;font-weight:600;border-bottom:1px solid #2d3748'>Verdict</th>
          <th style='padding:0.4rem 0.6rem;text-align:left;color:#718096;font-weight:600;border-bottom:1px solid #2d3748'>Price vs Target</th>
          <th style='padding:0.4rem 0.6rem;text-align:left;color:#718096;font-weight:600;border-bottom:1px solid #2d3748'>Next Catalyst</th>
        </tr></thead>
        <tbody>{rows}</tbody>
      </table>
    </div>"""


def build_dashboard(wl: dict, theses: list, events: list) -> Path:
    OUTPUT_DIR.mkdir(exist_ok=True)
    reports = scan_reports()
    now = datetime.now().strftime("%d %b %Y, %H:%M")
    today_str = datetime.now().date().isoformat()

    # Fetch live prices
    asx_data: dict = {}
    for e in wl.get("asx", []):
        code = e["code"]
        print(f"  Fetching {code}.AX ...")
        asx_data[code] = get_asx_stock_data(code)

    us_data: dict = {}
    for e in wl.get("us", []):
        code = e["code"]
        print(f"  Fetching {code} (US) ...")
        us_data[code] = get_us_stock_data(code)

    crypto_data: dict = {}
    for e in wl.get("crypto", []):
        sym = e["code"]
        print(f"  Fetching {sym}-USD ...")
        crypto_data[sym] = get_crypto_data(sym)

    future_events = [ev for ev in events if ev.get("date", "") >= today_str]

    # Alerts — buy zone + imminent events
    alerts = []
    for ev in future_events:
        try:
            days = (datetime.strptime(ev["date"], "%Y-%m-%d").date() - datetime.now().date()).days
            if 0 <= days <= 7:
                alerts.append(f"&#x26A0; <strong>{ev['stocks']}</strong>: {ev['description']} in {days}d")
        except Exception:
            pass
    # Check watchlist catalysts too
    for asset_type, price_data, price_key in [("asx", asx_data, "current_price_aud"), ("us", us_data, "current_price_usd")]:
        for e in wl.get(asset_type, []):
            code = e["code"]
            for c in e.get("catalysts", []):
                try:
                    days = (datetime.strptime(c["date"], "%Y-%m-%d").date() - datetime.now().date()).days
                    if 0 <= days <= 7:
                        alerts.append(f"&#x26A0; <strong>{code}</strong>: {c['label']} in {days}d — position decision needed")
                except Exception:
                    pass
            price = price_data.get(code, {}).get(price_key)
            target = e.get("entry_target")
            currency = "A$" if asset_type == "asx" else "US$"
            if price and target and price <= target:
                alerts.append(f"&#x1F7E2; <strong>{code}</strong> is in the buy zone — {currency}{price:,.2f} &#x2264; target {currency}{target:,.2f}")
    for e in wl.get("crypto", []):
        price = crypto_data.get(e["code"], {}).get("current_price_usd")
        target = e.get("entry_target")
        if price and target and price <= target:
            alerts.append(f"&#x1F7E2; <strong>{e['code']}</strong> in buy zone — US${price:,.0f} &#x2264; US${target:,.0f}")

    # Deduplicate alerts
    seen = set()
    unique_alerts = []
    for a in alerts:
        if a not in seen:
            seen.add(a)
            unique_alerts.append(a)

    alerts_html = ""
    if unique_alerts:
        items = "".join(f"<li style='margin-bottom:0.35rem'>{a}</li>" for a in unique_alerts)
        alerts_html = f"""
    <div style="background:#1c2a1e;border:1px solid #276749;border-left:4px solid #68d391;border-radius:6px;padding:1rem 1.25rem;margin-bottom:1.5rem">
      <div style="font-size:0.72rem;font-weight:700;letter-spacing:0.1em;text-transform:uppercase;color:#68d391;margin-bottom:0.5rem">&#x1F6A8; Active Alerts ({len(unique_alerts)})</div>
      <ul style="padding-left:1.2rem;color:#c6f6d5;font-size:0.88rem">{items}</ul>
    </div>"""

    # Theses card
    theses_html = ""
    if theses:
        items = "".join(
            f"<li><span style='color:#63b3ed;font-weight:600'>[{t.get('label','Theme')}]</span> {t['thesis']}</li>"
            for t in theses
        )
        theses_html = f"""
    <div style="background:#1a202c;border:1px solid #2d3748;border-left:4px solid #1a56db;border-radius:6px;padding:1rem 1.25rem;margin-bottom:1.5rem">
      <div style="font-size:0.72rem;font-weight:700;letter-spacing:0.1em;text-transform:uppercase;color:#718096;margin-bottom:0.5rem">Active Investment Theses</div>
      <ol style="padding-left:1.25rem;color:#a0aec0;font-size:0.88rem">{items}</ol>
    </div>"""

    # Priority queue
    priority_queue_html = _build_priority_queue(wl, asx_data, us_data, crypto_data, reports)

    # Stock cards per tab
    asx_cards = "".join(_build_stock_card(e, asx_data, reports, "A$", "#2d3748") for e in wl.get("asx", []))
    asx_tab_html = asx_cards or "<p style='color:#718096'>No ASX stocks on watchlist. Use <code>watch &lt;CODE&gt; [target] [note]</code>.</p>"

    us_cards = "".join(_build_stock_card(e, us_data, reports, "US$", "#1a365d") for e in wl.get("us", []))
    us_tab_html = us_cards or "<p style='color:#718096'>No US stocks on watchlist. Use <code>us watch &lt;CODE&gt; [target] [note]</code>.</p>"

    crypto_cards = []
    for e in wl.get("crypto", []):
        sym = e["code"]
        d = crypto_data.get(sym, {})
        price = d.get("current_price_usd")
        target = e.get("entry_target")
        name = d.get("name", sym)
        chg = d.get("3_month_change_percent")
        chg_str = f"<span style='color:{'#68d391' if chg and chg >= 0 else '#fc8181'}'>{chg:+.1f}% (3mo)</span>" if chg is not None else ""
        target_str = f"US${target:,.2f}" if target else "—"
        latest = next((r for r in reports if sym in r["slug"].upper()), None)
        report_link = f'<a href="{latest["url"]}" style="color:#63b3ed;text-decoration:none;font-size:0.82rem">&#x1F4C4; Last report: {latest["date"]} &#x2192;</a>' if latest else f"<span style='color:#718096;font-size:0.82rem'>No report yet — run: crypto {sym}</span>"
        crypto_cards.append(f"""
        <div style="background:#1a202c;border:1px solid #2d3748;border-left:4px solid #9f7aea;border-radius:8px;padding:1.25rem 1.5rem;margin-bottom:0.85rem">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.6rem">
            <div><span style="font-size:1.2rem;font-weight:700;color:#f7fafc">{sym}</span> <span style="color:#718096;font-size:0.88rem">{name}</span> <span style="margin-left:0.5rem">{chg_str}</span></div>
            {_status_badge(e.get("status","watching"))}
          </div>
          <div style="margin-bottom:0.4rem">{_price_badge(price, target, "US$")}</div>
          <div style="font-size:0.8rem;color:#718096;margin-bottom:0.5rem">Target: {target_str} &nbsp;·&nbsp; {e.get("note","")}</div>
          {_build_signals_html(e.get("watch",[]))}
          <div style="margin-top:0.5rem">{report_link}</div>
        </div>""")
    crypto_tab_html = "".join(crypto_cards) or "<p style='color:#718096'>No crypto on watchlist. Use <code>crypto watch &lt;SYMBOL&gt;</code>.</p>"

    # Event calendar
    event_rows = ""
    for ev in future_events[:25]:
        event_rows += f"<tr><td style='white-space:nowrap'>{ev['date']}</td><td style='color:#63b3ed'>{ev.get('stocks','—')}</td><td>{ev.get('description','')}</td><td>{_days_flag(ev['date'])}</td></tr>"
    if not event_rows:
        event_rows = "<tr><td colspan='4' style='color:#718096;text-align:center;padding:1.5rem'>No upcoming events. Add one: <code>event add 2026-08-20 NST Full-year results</code></td></tr>"

    # Archive
    archive_rows = "".join(
        f"<tr><td style='color:#718096;white-space:nowrap'>{r['date']}</td><td style='color:#e2e8f0'>{r['slug']}</td><td><a href='{r['url']}' style='color:#90cdf4;text-decoration:none'>Open &#x2192;</a></td></tr>"
        for r in reports[:50]
    ) or "<tr><td colspan='3' style='color:#718096;text-align:center;padding:1.5rem'>No reports yet.</td></tr>"

    asx_count    = len(wl.get("asx", []))
    us_count     = len(wl.get("us", []))
    crypto_count = len(wl.get("crypto", []))
    event_count  = len(future_events)

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>ASX Advisor — Dashboard</title>
  <style>
    *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #0f1117; color: #e2e8f0; line-height: 1.6; padding: 2rem 1rem; }}
    .wrapper {{ max-width: 960px; margin: 0 auto; }}
    .header {{ display: flex; justify-content: space-between; align-items: flex-end; border-bottom: 2px solid #2d3748; padding-bottom: 1.25rem; margin-bottom: 1.5rem; }}
    .header h1 {{ font-size: 1.7rem; font-weight: 700; color: #f7fafc; }}
    .badge {{ display: inline-block; background: #1a56db; color: #fff; font-size: 0.7rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; padding: 0.2rem 0.65rem; border-radius: 4px; margin-bottom: 0.4rem; }}
    .meta {{ font-size: 0.8rem; color: #718096; text-align: right; line-height: 1.5; }}
    .tabs {{ display: flex; gap: 0; margin-bottom: 1.5rem; border-bottom: 1px solid #2d3748; flex-wrap: wrap; }}
    .tab {{ padding: 0.55rem 1.1rem; cursor: pointer; font-size: 0.85rem; font-weight: 600; color: #718096; border-bottom: 2px solid transparent; margin-bottom: -1px; }}
    .tab:hover {{ color: #e2e8f0; }}
    .tab.active {{ color: #90cdf4; border-bottom-color: #90cdf4; }}
    .pane {{ display: none; }}
    .pane.active {{ display: block; }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
    th {{ background: #1a202c; color: #90cdf4; padding: 0.5rem 0.75rem; text-align: left; border-bottom: 2px solid #2d3748; font-weight: 600; }}
    td {{ padding: 0.5rem 0.75rem; border-bottom: 1px solid #1a202c; vertical-align: middle; }}
    tr:last-child td {{ border-bottom: none; }}
    code {{ background: #1a202c; padding: 0.1rem 0.4rem; border-radius: 3px; font-size: 0.82rem; color: #fc8181; }}
    details summary::-webkit-details-marker {{ display: none; }}
    .disclaimer {{ margin-top: 3rem; padding: 1rem 1.25rem; background: #1a202c; border: 1px solid #2d3748; border-radius: 6px; font-size: 0.75rem; color: #718096; line-height: 1.5; }}
  </style>
</head>
<body>
  <div class="wrapper">
    <div class="header">
      <div>
        <div class="badge">ASX Investment Advisor</div>
        <h1>Dashboard</h1>
      </div>
      <div class="meta">
        Last updated: {now}<br>
        Regenerate: type <code>dashboard</code> in the asx CLI
      </div>
    </div>

    {alerts_html}
    {priority_queue_html}
    {theses_html}

    <div class="tabs">
      <div class="tab active" onclick="show('asx',this)">ASX ({asx_count})</div>
      <div class="tab" onclick="show('us',this)">US Stocks ({us_count})</div>
      <div class="tab" onclick="show('crypto',this)">Crypto ({crypto_count})</div>
      <div class="tab" onclick="show('calendar',this)">Event Calendar ({event_count})</div>
      <div class="tab" onclick="show('archive',this)">Report Archive ({len(reports)})</div>
    </div>

    <div id="pane-asx" class="pane active">
      {asx_tab_html}
    </div>

    <div id="pane-us" class="pane">
      {us_tab_html}
    </div>

    <div id="pane-crypto" class="pane">
      {crypto_tab_html}
    </div>

    <div id="pane-calendar" class="pane">
      <p style="font-size:0.83rem;color:#718096;margin-bottom:1rem">
        Add events: <code>event add 2026-08-20 NST,WDS Full-year results</code>
      </p>
      <table>
        <thead><tr><th>Date</th><th>Stocks</th><th>Event</th><th>Days Away</th></tr></thead>
        <tbody>{event_rows}</tbody>
      </table>
    </div>

    <div id="pane-archive" class="pane">
      <table>
        <thead><tr><th>Generated</th><th>Report</th><th>Open</th></tr></thead>
        <tbody>{archive_rows}</tbody>
      </table>
    </div>

    <div class="disclaimer">
      <strong>Disclaimer:</strong> This dashboard is generated by an AI system for informational and educational purposes only.
      It does not constitute financial advice. Always conduct your own research and consult a licensed financial adviser
      before making investment decisions. Past performance is not indicative of future results.
    </div>
  </div>
  <script>
    function show(name, el) {{
      document.querySelectorAll('.pane').forEach(p => p.classList.remove('active'));
      document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
      document.getElementById('pane-' + name).classList.add('active');
      el.classList.add('active');
    }}
  </script>
</body>
</html>"""

    path = OUTPUT_DIR / "dashboard.html"
    path.write_text(html, encoding="utf-8")
    return path

# ---------------------------------------------------------------------------
# Claude Agent SDK interaction
# ---------------------------------------------------------------------------

async def run_query(
    prompt: str,
    label: str,
    slug: str,
    badge: str,
    title: str,
    theses: list,
) -> None:
    print(f"\n{label}...\n")
    async for message in query(
        prompt=prompt,
        options=ClaudeAgentOptions(
            allowed_tools=["WebSearch", "WebFetch"],
            system_prompt=SYSTEM_PROMPT,
        ),
    ):
        if isinstance(message, ResultMessage):
            path = save_report(slug, badge, title, message.result, theses)
            print(f"  Report saved -> {path}")
            webbrowser.open(path.as_uri())


async def analyse_stock(stock_code: str, theses: list) -> None:
    print(f"\nFetching live data for {stock_code}.AX ...")
    stock_data = get_asx_stock_data(stock_code)

    if "error" in stock_data:
        print(f"  Error: {stock_data['error']}")
        return

    company = stock_data.get("company_name", stock_code)
    thesis_section = format_theses_for_prompt(theses)
    data_json = json.dumps(stock_data, indent=2, default=str)

    prompt = f"""{thesis_section}

Analyse ASX stock: {stock_code}

=== LIVE FINANCIAL DATA (Yahoo Finance) ===
{data_json}
===========================================

Instructions:
1. MACRO & NEWS: Use WebSearch to find the latest news about {stock_code} and relevant sector/macro trends.
2. FUNDAMENTALS: Analyse financial health, valuation, and price action using the live data above.
3. THESIS FIT: Rate each investment thesis: ✓ aligns / ✗ conflicts / ~ neutral — with a one-line reason.
4. VERDICT: Bull case / Bear case / Overall lean with a clear price target or entry condition.
5. INTELLIGENCE LAYER: Run ALL of the following searches and compile into the Intelligence Layer section:
   - Search: "ASIC short position {stock_code}" — get latest short interest %
   - Search: "ASX {stock_code} director share purchase" and "{stock_code} director share sale" — last 60 days
   - Search: "ASX {stock_code} substantial holder notice" — any recent Form 604 filings
   - Search: "ASX {stock_code} announcement" — summarise the 3 most material announcements in last 30 days
   - Search: "{stock_code} ASX results date 2026" and "{stock_code} quarterly report date" — flag if within 4 weeks
   - Search: current spot price and futures curve for the relevant commodity (oil/LNG/gold/plasma/etc.)
   - Search: "{stock_code} broker upgrade downgrade 2026" and "{stock_code} analyst price target" — revision trend
   - Search: "HotCopper {stock_code}" and "Livewire {stock_code}" — summarise retail/institutional sentiment tone
   Present all findings in the Intelligence Layer table: | Signal | Finding | Implication | Conviction Impact |"""

    await run_query(
        prompt=prompt,
        label=f"Analysing {stock_code}",
        slug=stock_code,
        badge="Stock Analysis",
        title=f"{stock_code} — {company}",
        theses=theses,
    )


async def analyse_us_stock(stock_code: str, theses: list) -> None:
    print(f"\nFetching live data for {stock_code} (US) ...")
    stock_data = get_us_stock_data(stock_code)

    if "error" in stock_data:
        print(f"  Error: {stock_data['error']}")
        return

    company = stock_data.get("company_name", stock_code)
    thesis_section = format_theses_for_prompt(theses)
    data_json = json.dumps(stock_data, indent=2, default=str)

    prompt = f"""{thesis_section}

Analyse US-listed stock: {stock_code} ({company})

=== LIVE FINANCIAL DATA (Yahoo Finance, USD) ===
{data_json}
================================================

Instructions:
1. MACRO & NEWS: Search for the latest news about {stock_code} and relevant sector/macro trends.
2. FUNDAMENTALS: Analyse financial health, valuation, and price action using the live data above.
3. THESIS FIT: Rate each investment thesis: ✓ aligns / ✗ conflicts / ~ neutral — with a one-line reason.
4. VERDICT: Bull case / Bear case / Overall lean with a clear price target or entry condition (in USD).
5. INTELLIGENCE LAYER: Run ALL of the following searches:
   - Search: "SEC {stock_code} insider trading Form 4" — director/officer buys or sells in last 60 days
   - Search: "{stock_code} short interest" — latest short float %; flag if >10% (elevated) or >20% (high)
   - Search: "{stock_code} institutional ownership changes" — 13F filings, major fund accumulation/exit
   - Search: "{stock_code} earnings date 2026" — next results date; flag if within 4 weeks
   - Search: "{stock_code} analyst upgrade downgrade 2026" — revision trend and consensus PT
   - Search: current commodity/sector price relevant to {stock_code} (oil, defence budget, retail sales, etc.)
   - Search: "{stock_code} Reddit WallStreetBets" or "{stock_code} Twitter sentiment" — retail tone
   Present as: | Signal | Finding | Implication | Conviction Impact |"""

    await run_query(
        prompt=prompt,
        label=f"Analysing {stock_code} (US)",
        slug=stock_code,
        badge="US Stock Analysis",
        title=f"{stock_code} — {company}",
        theses=theses,
    )


async def analyse_crypto(symbol: str, theses: list) -> None:
    symbol = symbol.strip().upper()
    print(f"\nFetching live data for {symbol}-USD ...")
    data = get_crypto_data(symbol)

    if "error" in data:
        print(f"  Error: {data['error']}")
        return

    name = data.get("name", symbol)
    thesis_section = format_theses_for_prompt(theses)
    data_json = json.dumps(data, indent=2, default=str)

    prompt = f"""{thesis_section}

Analyse cryptocurrency: {symbol} ({name})

=== LIVE MARKET DATA (Yahoo Finance) ===
{data_json}
========================================

Instructions:
1. MACRO & NARRATIVE: Search for latest news on {symbol} — macro drivers, regulatory news, on-chain signals, narrative momentum.
2. TECHNICALS: Assess price vs 50/200-day MA, 52-week range, 3-month trend from the data above.
3. THESIS FIT: Rate each investment thesis: ✓ aligns / ✗ conflicts / ~ neutral.
4. VERDICT: Bull case / Bear case / Overall lean with a clear entry condition or price target.
5. INTELLIGENCE LAYER — Run ALL of the following and present as a table:
   - Search: "{symbol} whale accumulation" and "{symbol} large wallet movements" — smart money signal
   - Search: "{symbol} exchange inflows outflows" — coins moving to exchanges = selling pressure
   - Search: "{symbol} funding rate" — positive = overleveraged longs (correction risk), negative = short squeeze fuel
   - Search: "{symbol} options open interest" — key strike prices acting as magnets
   - Search: "{symbol} regulation news 2026" — any SEC, ASIC, or global regulatory risk
   - Search: "{symbol} developer activity github commits" — is the protocol still being built?
   - Search: "crypto fear greed index" and "{symbol} sentiment 2026" — market cycle positioning
   - Search: "Reddit {symbol} 2026" or "Twitter {symbol} crypto" — retail sentiment tone
   Present as: | Signal | Finding | Implication | Conviction Impact |"""

    await run_query(
        prompt=prompt,
        label=f"Analysing {symbol}",
        slug=symbol,
        badge="Crypto Analysis",
        title=f"{symbol} — {name}",
        theses=theses,
    )


async def research_topic(topic: str, theses: list) -> None:
    thesis_section = format_theses_for_prompt(theses)
    prompt = f"""{thesis_section}

Research this macro/thematic investment topic for Australian investors: {topic}

Instructions:
1. Search for the latest news and developments on this theme.
2. Explain the investment implications — who wins, who loses.
3. Identify 3-5 ASX-listed stocks with the most direct exposure (positive or negative).
4. Cross-reference with my investment theses where relevant.
5. Give your directional view and any timing considerations."""

    slug = "research_" + topic[:40].replace(" ", "_").replace("/", "-")
    await run_query(
        prompt=prompt,
        label=f"Researching '{topic}'",
        slug=slug,
        badge="Macro Research",
        title=topic.title(),
        theses=theses,
    )

# ---------------------------------------------------------------------------
# Main CLI
# ---------------------------------------------------------------------------

HELP_TEXT = """
COMMANDS — ASX STOCKS
  <ASX code>                          Analyse an ASX stock        e.g.  NST  WDS  PME
  watch <CODE> [target] [note]        Add to ASX watchlist        e.g.  watch NST 19.50 Gold play
  unwatch <CODE>                      Remove from ASX watchlist
  status <CODE> <state>               Set: watching | holding | exited

COMMANDS — US STOCKS
  us <CODE>                           Analyse a US stock          e.g.  us NOC  us PLTR
  us watch <CODE> [target] [note]     Add to US watchlist         e.g.  us watch NOC 694 Defence play
  us unwatch <CODE>                   Remove from US watchlist
  us status <CODE> <state>            Set: watching | holding | exited

COMMANDS — CRYPTO
  crypto <SYMBOL>                     Analyse a crypto            e.g.  crypto BTC
  crypto watch <SYM> [target] [note]  Add to crypto watchlist     e.g.  crypto watch BTC 75000
  crypto unwatch <SYM>                Remove from crypto watchlist
  crypto status <SYM> <state>         Set: watching | holding | exited

COMMANDS — DASHBOARD
  dashboard                           Generate & open the live dashboard
  watchlist                           Print watchlist summary to terminal

COMMANDS — EVENT CALENDAR
  event add <YYYY-MM-DD> <STOCKS> <desc>   Add event   e.g.  event add 2026-08-20 NST Results
  event list                               List upcoming events

COMMANDS — RESEARCH & THESES
  research <topic>                    Macro/thematic research
  theses                              List investment theses
  thesis add [Label: ]<text>          Add a thesis
  thesis remove <n>                   Remove thesis #n
  help                                Show this help
  quit                                Exit
"""


async def main_async() -> None:
    theses = load_theses()
    wl = load_watchlist()

    print("\n" + "=" * 62)
    print("         ASX INVESTMENT ADVISOR  (w/ Macro Lens)")
    print("         Powered by Claude Code — no API key needed")
    print("=" * 62)
    print(DISCLAIMER)
    asx_count    = len(wl.get("asx", []))
    us_count     = len(wl.get("us", []))
    crypto_count = len(wl.get("crypto", []))
    if theses:
        print(f"  {len(theses)} thesis/theses loaded  |  {asx_count} ASX · {us_count} US · {crypto_count} crypto on watchlist")
    else:
        print("  Tip: add your macro theses with 'thesis add <description>'")
    print("  Type 'help' for all commands.\n")

    while True:
        try:
            raw = input(">> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye!")
            break

        if not raw:
            continue
        lower = raw.lower()

        if lower in ("quit", "exit", "q"):
            print("Goodbye!")
            break

        elif lower in ("help", "?"):
            print(HELP_TEXT)

        elif lower in ("theses", "thesis list", "thesis ls"):
            cmd_thesis_list(theses)

        elif lower.startswith("thesis add "):
            theses = cmd_thesis_add(raw[len("thesis add "):], theses)

        elif lower.startswith("thesis remove "):
            theses = cmd_thesis_remove(raw[len("thesis remove "):], theses)

        elif lower in ("watchlist", "wl"):
            cmd_watchlist_show(wl)

        elif lower.startswith("watch "):
            wl = cmd_watch(raw[len("watch "):], wl, "asx")

        elif lower.startswith("unwatch "):
            wl = cmd_unwatch(raw[len("unwatch "):], wl, "asx")

        elif lower.startswith("status "):
            wl = cmd_status(raw[len("status "):], wl, "asx")

        elif lower == "dashboard":
            print("\nBuilding dashboard (fetching live prices) ...")
            path = build_dashboard(wl, theses, load_events())
            print(f"  Dashboard -> {path}")
            webbrowser.open(path.as_uri())
            print()

        elif lower.startswith("event add "):
            events = load_events()
            events = cmd_event_add(raw[len("event add "):], events)

        elif lower in ("event list", "events"):
            cmd_event_list(load_events())

        elif lower.startswith("us watch "):
            wl = cmd_watch(raw[len("us watch "):], wl, "us")

        elif lower.startswith("us unwatch "):
            wl = cmd_unwatch(raw[len("us unwatch "):], wl, "us")

        elif lower.startswith("us status "):
            wl = cmd_status(raw[len("us status "):], wl, "us")

        elif lower.startswith("us "):
            code = raw[len("us "):].strip().upper()
            if code:
                await analyse_us_stock(code, theses)
                print("\n" + "-" * 62 + "\n")

        elif lower.startswith("crypto watch "):
            wl = cmd_watch(raw[len("crypto watch "):], wl, "crypto")

        elif lower.startswith("crypto unwatch "):
            wl = cmd_unwatch(raw[len("crypto unwatch "):], wl, "crypto")

        elif lower.startswith("crypto status "):
            wl = cmd_status(raw[len("crypto status "):], wl, "crypto")

        elif lower.startswith("crypto "):
            sym = raw[len("crypto "):].strip().upper()
            if sym:
                await analyse_crypto(sym, theses)
                print("\n" + "-" * 62 + "\n")

        elif lower.startswith("research "):
            topic = raw[len("research "):].strip()
            if topic:
                await research_topic(topic, theses)
                print("\n" + "-" * 62 + "\n")

        else:
            code = raw.upper().removesuffix(".AX")
            await analyse_stock(code, theses)
            print("\n" + "-" * 62 + "\n")


def main() -> None:
    anyio.run(main_async)


if __name__ == "__main__":
    main()
