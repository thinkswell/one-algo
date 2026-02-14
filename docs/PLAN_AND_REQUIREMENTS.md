# Algo Trading Setup: Plan & Requirements

**Platform:** [OpenAlgo](https://github.com/marketcalls/openalgo) (Open Source Algo Trading Platform)  
**Broker:** Fyers (via OpenAlgo's unified API)  
**AI Integration:** OpenAlgo MCP Server + Cursor  
**Goal:** Create strategies → Backtest on historical data → Execute live with Fyers

**Document version:** 2.0  
**Last updated:** Feb 2026

---

## 1. Executive Summary

Instead of building an algo trading platform from scratch, we use **OpenAlgo** as the foundation. OpenAlgo is a production-ready, open-source platform (Flask + React) that already provides:

- Unified API across 24+ Indian brokers (including Fyers)
- Python Strategy Manager (write, host, and run strategies with built-in code editor)
- Flow Visual Strategy Builder (drag-and-drop, no code)
- API Analyzer Mode (paper trading with ₹1 Cr virtual capital)
- Historical data API, real-time WebSocket, market depth
- MCP server for AI-assisted trading (works with Cursor)
- Telegram bot for notifications
- PnL tracker, latency monitor, traffic monitor

**What we build on top:** A lightweight backtesting module that uses OpenAlgo's historical data to run strategies on past data and produce metrics (P&L, drawdown, win rate, Sharpe). Plus strategy versioning for comparing iterations.

---

## 2. What OpenAlgo Gives Us (Out of the Box)

### 2.1 Broker Integration (Fyers)

- Fyers is a supported broker. Unified API means all endpoints work the same regardless of broker.
- Auth: Configure `BROKER_API_KEY`, `BROKER_API_SECRET`, `REDIRECT_URL` in `.env`.
- Endpoints: `/api/v1/placeorder`, `/api/v1/placesmartorder`, `/api/v1/modifyorder`, `/api/v1/cancelorder`, `/api/v1/cancelallorder`, `/api/v1/closeposition`, `/api/v1/orderbook`, `/api/v1/tradebook`, `/api/v1/positionbook`, `/api/v1/holdings`, `/api/v1/funds`, `/api/v1/quotes`, `/api/v1/history`, `/api/v1/depth`, etc.

### 2.2 Strategy Creation & Execution

**Option A: Python Strategy Manager**
- Built-in code editor (CodeMirror with Python syntax highlighting).
- Write Python strategies directly in the OpenAlgo web UI.
- Run multiple strategies in parallel with process isolation.
- Automated scheduling (IST-based start/stop times).
- Secure environment variable management.
- Real-time logs.

**Option B: Flow Visual Strategy Builder**
- Node-based drag-and-drop editor (React Flow).
- Pre-built nodes: market data, conditions, order execution, notifications.
- Real-time execution with live data.
- Webhook triggers for TradingView and external signals.

**Option C: Webhook Strategies**
- TradingView Pine Script → webhook → OpenAlgo → Fyers.
- ChartInk scanner alerts → webhook → OpenAlgo → Fyers.
- Any custom platform → POST to `/strategy/webhook/<WEBHOOK_ID>`.

### 2.3 Paper Trading (API Analyzer Mode)

- ₹1 Crore virtual capital.
- Real market data, all order types (Market, Limit, SL, SL-M).
- Realistic margin system with leverage.
- Auto square-off at exchange timings.
- Separate database for complete isolation from live.
- **This replaces our "paper mode" requirement entirely.**

### 2.4 Market Data

- **Historical:** `get_historical_data` via REST API and MCP tool. OHLC candles for any symbol, any interval.
- **Real-time:** WebSocket proxy (port 8765) with LTP, Quote, Market Depth. ZeroMQ message bus.
- **Quotes:** `/api/v1/quotes` for current price.
- **Depth:** `/api/v1/depth` for Level 5 order book.
- **Symbol search:** `/api/v1/search` for finding instruments.
- **Option chain, Greeks, expiry dates:** All available via API.

### 2.5 MCP Server (AI Integration)

Already built. Tools available to Cursor:
- `place_order`, `place_smart_order`, `place_basket_order`, `place_split_order`
- `modify_order`, `cancel_order`, `cancel_all_orders`
- `close_all_positions`, `get_open_position`
- `get_order_status`, `get_order_book`, `get_trade_book`, `get_position_book`, `get_holdings`, `get_funds`
- `get_quote`, `get_market_depth`, `get_historical_data`
- `search_instruments`, `get_symbol_info`, `get_expiry_dates`, `get_available_intervals`
- `get_openalgo_version`, `validate_order_constants`

### 2.6 Telegram Notifications

Built-in Telegram bot:
- Automatic order and trade alerts.
- Get orderbook, positions, holdings, funds on demand.
- Generate intraday and daily charts.
- Interactive button-based menu.
- Strategy alerts directly to Telegram.

### 2.7 Monitoring & Analytics

- **PnL Tracker:** Real-time P&L with TradingView Lightweight Charts.
- **Latency Monitor:** Order execution performance, round-trip times.
- **Traffic Monitor:** API usage analytics, error tracking, endpoint stats.

### 2.8 Security

- Argon2 password hashing, Fernet encryption for tokens, TOTP 2FA.
- Rate limiting, IP banning, CSP headers, CORS, CSRF protection.
- Zero data collection -- everything runs on your machine.

---

## 3. What We Build on Top

### 3.1 Backtesting Module

OpenAlgo is a live execution platform. It does **not** have a built-in backtest engine that runs strategies bar-by-bar on historical data and produces metrics. We build this.

| ID | Requirement | Priority |
|----|-------------|----------|
| BT-1 | Fetch historical OHLC candles via OpenAlgo's `get_historical_data` API (or MCP tool). | Must |
| BT-2 | Backtest engine: run strategy logic bar-by-bar on historical candles, record hypothetical trades. | Must |
| BT-3 | For intraday strategies on intraday candles, respect market hours (9:15–15:30 IST). Skip bars outside hours. | Must |
| BT-4 | Backtest report: total P&L, win rate, max drawdown, trade count, Sharpe ratio (or similar). | Must |
| BT-5 | Cache historical data locally (JSON/CSV) to avoid repeated API calls. | Should |
| BT-6 | CLI: `python -m backtest --strategy X --symbol Y --from D1 --to D2`. | Should |
| BT-7 | Simple position sizing: fixed qty or % of capital (configurable). | Should |

### 3.2 Strategy Versioning

| ID | Requirement | Priority |
|----|-------------|----------|
| SV-1 | Every strategy has a version identifier (e.g. `sma_cross:v1`, `sma_cross:v2`). | Must |
| SV-2 | Version metadata: version string, description, parameter snapshot, timestamp. Stored as JSON in `data/strategies/<name>/versions/`. | Must |
| SV-3 | Every backtest run records which strategy version produced it. Results keyed by `(strategy, version, symbol, date_range)`. | Must |
| SV-4 | Compare two versions: side-by-side backtest metrics (P&L, drawdown, win rate, Sharpe, trade count). | Must |
| SV-5 | CLI: `python -m strategy versions sma_cross` and `python -m strategy compare sma_cross v1 v2`. | Should |

### 3.3 Storage (Local, DB-Ready)

| ID | Requirement | Priority |
|----|-------------|----------|
| ST-1 | Storage abstraction (`Store` interface: `save()`, `load()`, `list()`). Start with `LocalFileStore` (JSON/CSV in `data/`). Swappable to SQLite/Postgres later. | Must |
| ST-2 | File layout: `data/backtests/`, `data/strategies/<name>/versions/`, `data/cache/`. Human-readable, git-friendly. | Should |

---

## 4. Implementation Plan

### Phase 1: Clone & Setup OpenAlgo with Fyers (Day 1–2)

| Step | Task | Deliverable |
|------|------|-------------|
| 1.1 | Clone OpenAlgo: `git clone https://github.com/marketcalls/openalgo.git` | Repo on local machine. |
| 1.2 | Install dependencies: `python3 -m venv .venv && source .venv/bin/activate && pip install uv && uv pip install -r requirements.txt`. Build React frontend: `cd frontend && npm install && npm run build`. | OpenAlgo running at `http://127.0.0.1:5001`. |
| 1.3 | Create Fyers app at [MyAPI Dashboard](https://myapi.fyers.in/dashboard). Get APP ID, Secret, Redirect URL. | Fyers app credentials. |
| 1.4 | Configure `.env` with Fyers credentials (`BROKER_API_KEY`, `BROKER_API_SECRET`, `REDIRECT_URL`). | OpenAlgo connected to Fyers. |
| 1.5 | Log in to OpenAlgo web UI → authenticate with Fyers broker. | Fyers session active. |
| 1.6 | Test basic operations: get quotes, place a test order in Analyzer Mode (paper). | Confirm API works end-to-end. |

### Phase 2: MCP + Cursor Setup (Day 2–3)

| Step | Task | Deliverable |
|------|------|-------------|
| 2.1 | Configure OpenAlgo MCP server in Cursor's settings (macOS: `~/Library/Application Support/Cursor/User/settings.json`). Point to OpenAlgo's `mcp/mcpserver.py` with your API key and `http://127.0.0.1:5001`. | MCP tools visible in Cursor. |
| 2.2 | Test MCP from Cursor: "Get quote for RELIANCE", "Show my positions", "Get historical data for SBIN". | Confirm AI can query OpenAlgo. |
| 2.3 | Test Analyzer Mode via MCP: "Place a buy order for 10 shares of SBIN at market price" (paper). | Paper order placed via AI. |

### Phase 3: Explore Strategy Options (Day 3–5)

| Step | Task | Deliverable |
|------|------|-------------|
| 3.1 | Try **Python Strategy Manager**: write a simple SMA crossover strategy in the OpenAlgo web UI code editor. | Strategy running in OpenAlgo. |
| 3.2 | Try **Flow Visual Builder**: create a simple condition-based strategy with drag-and-drop nodes. | Flow strategy running. |
| 3.3 | Try **Webhook strategy**: set up a strategy with webhook, send a test signal via `curl` or Python. | Webhook order placed. |
| 3.4 | Evaluate which approach you prefer for creating strategies. All three can coexist. | Decision on primary strategy authoring method. |

### Phase 4: Backtesting Module (Day 5–10)

| Step | Task | Deliverable |
|------|------|-------------|
| 4.1 | Create project structure for our add-on: `pnl/algo/backtest/`, `pnl/algo/strategies/`, `pnl/algo/data/`. | Folder structure. |
| 4.2 | Implement storage abstraction (`store.py` with `LocalFileStore`). | `save()`, `load()`, `list()` working. |
| 4.3 | Implement historical data fetcher: call OpenAlgo's history API, cache results locally. | `fetch_history(symbol, interval, from, to)` → DataFrame. |
| 4.4 | Define strategy interface: `Strategy` base class with `version`, `get_params()`, `next_bar(bar, context) -> signal`. | Base class + SMA cross v1 sample. |
| 4.5 | Implement strategy version registry: `save_version()`, `list_versions()`, `load_version()`. | Versions stored in `data/strategies/<name>/versions/`. |
| 4.6 | Implement backtest engine: loop bars, call `next_bar`, record trades, respect market hours for intraday. | Trade log (DataFrame). |
| 4.7 | Implement metrics: P&L, win rate, max drawdown, trade count, Sharpe. Save results via storage abstraction. | Backtest report (JSON + console output). |
| 4.8 | Implement version comparison: load two backtest results, produce side-by-side table. | `compare_versions()` function. |
| 4.9 | CLI: `python -m backtest --strategy sma_cross --symbol NSE:SBIN-EQ --from 2025-01-01 --to 2025-12-31`. | Runnable from terminal. |

### Phase 4.5: Strategy Research & Implementation (Day 10–12)

| Step | Task | Deliverable |
|------|------|-------------|
| 4.5a | Research proven Indian intraday strategies (ORB, VWAP, Supertrend, VCP). | Strategy rules documented. |
| 4.5b | Implement ORB v1 (basic) + v2 (volume filter). | `strategies/examples/orb.py` |
| 4.5c | Implement VWAP+EMA v1 (basic) + v2 (RSI filter). | `strategies/examples/vwap_ema.py` |
| 4.5d | Implement Supertrend v1 (basic) + v2 (EMA filter). | `strategies/examples/supertrend.py` |
| 4.5e | Implement VCP Breakout v1 (basic) + v2 (strict + DMA). Manas Arora style. | `strategies/examples/vcp_breakout.py` |
| 4.5f | Backtest all strategies on 5 NIFTY 50 stocks (5m intraday data). | Multi-stock comparison table. |
| 4.5g | Document findings and recommend best strategies. | `docs/STRATEGY_RESEARCH_FINDINGS.md` |

**Result:** Supertrend v1 is the top performer (₹352 P&L, 0.56 Sharpe, consistent across all stocks). ORB v2 is secondary. See `docs/STRATEGY_RESEARCH_FINDINGS.md` for full analysis.

### Phase 5: Telegram + Live (Day 12–14)

| Step | Task | Deliverable |
|------|------|-------------|
| 5.1 | Set up OpenAlgo's built-in Telegram bot (create bot via @BotFather, configure in OpenAlgo `.env`). | Telegram alerts working for orders. |
| 5.2 | Run your best strategy (from backtest) in **Analyzer Mode** (paper) for a few days. Monitor via Telegram + PnL tracker. | Paper results validated. |
| 5.3 | When confident: switch from Analyzer Mode to **Live Mode** (real Fyers account). Start with minimum quantity. | Live trading active. |

---

## 5. Technology Stack

| Layer | Choice | Notes |
|-------|--------|-------|
| Platform | OpenAlgo v2.0 | Flask + React, self-hosted. |
| Broker | Fyers (via OpenAlgo) | Unified API, no direct Fyers SDK needed. |
| AI | OpenAlgo MCP Server + Cursor | Already built into OpenAlgo. |
| Notifications | OpenAlgo Telegram Bot | Built-in, free. |
| Paper Trading | OpenAlgo Analyzer Mode | ₹1 Cr virtual capital. |
| Backtest (add-on) | Custom Python module | Uses OpenAlgo's history API. |
| Data | `pandas` | OHLC DataFrames for backtest. |
| Storage | `LocalFileStore` (JSON/CSV) → DB later | Backtest results + strategy versions. |
| Language | Python 3.11+ | OpenAlgo requires 3.11+. |

---

## 6. Configuration

### OpenAlgo `.env` (key fields for Fyers)

```env
# Broker (Fyers)
BROKER_API_KEY=your_fyers_app_id
BROKER_API_SECRET=your_fyers_secret
REDIRECT_URL=http://127.0.0.1:5001/fyers/callback

# Telegram (optional but recommended)
TELEGRAM_BOT_TOKEN=your_telegram_bot_token
TELEGRAM_CHAT_ID=your_chat_id
```

### MCP Config for Cursor (macOS)

Add to `~/Library/Application Support/Cursor/User/settings.json`:

```json
{
  "mcpServers": {
    "openalgo": {
      "command": "/path/to/openalgo/.venv/bin/python3",
      "args": [
        "/path/to/openalgo/mcp/mcpserver.py",
      "YOUR_OPENALGO_API_KEY",
      "http://127.0.0.1:5001"
      ]
    }
  }
}
```

---

## 7. Success Criteria

- [x] OpenAlgo cloned, installed, and running at `http://127.0.0.1:5001` (port 5000 occupied by macOS AirPlay).
- [x] Fyers broker connected and authenticated.
- [x] Can fetch quotes and historical data via OpenAlgo API.
- [x] MCP tools working in Cursor (can query positions, place paper orders via AI). Tested: quotes (RELIANCE LTP ₹1,448.90), positions, historical data (SBIN 30+ daily candles), paper order placement & cancellation in Analyzer Mode.
- [x] At least one strategy created (Python Strategy Manager, Flow Builder, or Webhook). Evaluated all three: Python Strategy Manager chosen as primary for complex strategies (VCP breakout), Webhook as secondary for external signals.
- [x] Backtest module works: SMA cross v1 on SBIN (Jun 2025–Feb 2026): 7 trades, ₹251 P&L, 1.99 Sharpe, 3.65 profit factor.
- [x] Strategy versioned (v1 → v2), both backtested, comparison produced. V2 (volume filter) wins: ₹359 P&L, 3.00 Sharpe, 100% win rate.
- [ ] Strategy validated in Analyzer Mode (paper trading) for at least a few sessions.
- [ ] Telegram alerts received for order events.
- [ ] Live trading possible when ready (config switch, minimum qty, real Fyers account).

---

## 8. Risks & Mitigations

| Risk | Mitigation |
|------|------------|
| OpenAlgo version updates break something | Pin to a specific commit/tag (e.g. v2.0.0.0). Test before upgrading. |
| Fyers auth expires daily | OpenAlgo handles broker re-auth via its web UI. Log in each morning or automate with TOTP if supported. |
| Historical data rate limits | Cache locally after first fetch. Backtest reuses cached data. |
| Strategy works in backtest but not live | Run in Analyzer Mode (paper) first. Start live with minimum qty. Monitor via Telegram. |
| OpenAlgo MCP and Cursor compatibility | Pin MCP config. Test after Cursor updates. |

---

## 9. References

- OpenAlgo GitHub: [github.com/marketcalls/openalgo](https://github.com/marketcalls/openalgo)
- OpenAlgo Docs: [docs.openalgo.in](https://docs.openalgo.in)
- OpenAlgo + Fyers Setup: [docs.openalgo.in/connect-brokers/brokers/fyers](https://docs.openalgo.in/connect-brokers/brokers/fyers)
- OpenAlgo MCP: [docs.openalgo.in/mcp](https://docs.openalgo.in/mcp)
- OpenAlgo API Docs: [docs.openalgo.in/api-documentation/v1](https://docs.openalgo.in/api-documentation/v1)
- OpenAlgo Strategy Management: [docs.openalgo.in/strategy-management](https://docs.openalgo.in/strategy-management)
- OpenAlgo Python SDK: [github.com/marketcalls/openalgo-python-library](https://github.com/marketcalls/openalgo-python-library)
- Fyers MyAPI Dashboard: [myapi.fyers.in](https://myapi.fyers.in)

---

*End of Plan & Requirements (v2.0 -- OpenAlgo-first approach).*
