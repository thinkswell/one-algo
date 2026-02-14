# Market Analysis & Strategy Framework
## Algo Trading System — NSE (Indian Stock Market)

**Date:** February 14, 2026  
**System:** OpenAlgo-based Backtesting + Live Trading Platform  
**Trading Style:** Manas Arora-style VCP/Tight Action Breakouts | High Win Rate | Small Fixed Loss, Let Winners Run

---

## 1. Infrastructure Inventory

### 1.1 Core Backtesting Engine (READY)

| Module | File | Status | Description |
|--------|------|--------|-------------|
| Strategy Base | `strategies/base.py` | Complete | ABC with Signal dataclass (BUY/SELL/HOLD/CLOSE), quantity, price, SL, target, reason |
| Risk Manager | `strategies/risk_manager.py` | Complete | 0.25% risk/trade, 5% max SL, ATR trailing, breakeven stop, time exit, same-day adverse, pyramiding |
| Position Sizer | `strategies/risk_manager.py` | Complete | Dynamic qty = risk_amount / stop_distance, max 10 pyramid levels |
| Backtest Engine | `backtest/engine.py` | Complete | Bar-by-bar execution, commission/slippage, 15:15 IST squareoff, equity curve |
| Metrics Calculator | `backtest/metrics.py` | Complete | PnL, win rate, Sharpe, Calmar, profit factor, drawdown, expectancy, version comparison |
| Strategy Registry | `strategies/registry.py` | Complete | Save/load/compare strategy versions with semver |
| Data Fetcher | `data/fetcher.py` | Complete | OpenAlgo API integration with CSV caching (1m to Monthly intervals) |
| Data Store | `data/store.py` | Complete | Abstract storage layer (JSON/CSV) for persistence |
| Backtest CLI | `backtest/cli.py` | Complete | Command-line runner with comparison mode |
| Backtest UI | `backtest_ui.py` | Complete | Streamlit dashboard with equity curves, candlestick charts, trade markers |
| Config | `config.py` | Complete | Central config — API keys, paths, defaults, IST market hours |

### 1.2 Live Trading Scripts (OpenAlgo — Standalone)

| Script | File | Description |
|--------|------|-------------|
| Supertrend Intraday | `openalgo/strategies/scripts/supertrend_intraday.py` | ATR(10) mult 3.0, 5m bars, direction-change entries |
| VWAP + EMA Intraday | `openalgo/strategies/scripts/vwap_ema_intraday.py` | VWAP + EMA(21) confluence with volume confirmation |
| ORB Intraday | `openalgo/strategies/scripts/orb_intraday.py` | First 30-min range breakout, max 1 trade/day |
| Simple EMA Example | `openalgo/strategies/examples/simple_ema_strategy.py` | Basic 5/10 EMA crossover demo |

### 1.3 Current Gaps

| Gap | Impact | Priority |
|-----|--------|----------|
| **No backtest-compatible strategies** | `strategies/examples/` is empty — cannot run backtests | CRITICAL |
| **Empty strategy registries** | Both `cli.py` `_STRATEGIES` and `backtest_ui.py` `STRATEGIES` are empty | CRITICAL |
| **Live scripts not integrated** | OpenAlgo scripts don't use the Strategy base class | MEDIUM |
| **No market regime detection** | No module to classify trending/ranging/volatile conditions | HIGH |
| **No stock screening/filtering** | No automated universe selection | HIGH |
| **No sector analysis** | No sector rotation or relative strength tracking | MEDIUM |

---

## 2. Risk Management Rules (Built-In)

| Rule | Value | Implementation |
|------|-------|----------------|
| Portfolio risk per trade | 0.25% of capital | `PositionSizer.calculate_quantity()` |
| Max stop loss | 5% of entry price | `PositionSizer.calculate_stop_loss()` |
| ATR trailing stop | 1.5x ATR (configurable) | `RiskManager.check_atr_trailing_stop()` |
| Breakeven stop | Move SL to entry after +1x ATR profit | `RiskManager.check_breakeven_stop()` |
| Time-based exit | Close if <0.5% profit after 10 bars | `RiskManager.check_time_exit()` |
| Same-day adverse exit | Exit if losing on entry day close | `RiskManager.check_same_day_adverse()` |
| Pyramiding | Up to 10 positions, 0.25% risk each | `RiskManager.can_add_pyramid()` |
| Auto squareoff | 15:15 IST for intraday | `BacktestEngine._SQUAREOFF_TIME` |
| Commission | 0.03% per trade | `config.DEFAULT_COMMISSION_PCT` |
| Slippage | 0.05% per trade | `config.DEFAULT_SLIPPAGE_PCT` |

---

## 3. Market Regime Identification Framework

### 3.1 Regime Classification

| Regime | Characteristics | Best Strategies | Detection Method |
|--------|----------------|-----------------|------------------|
| **Strong Uptrend** | Nifty > 20 EMA > 50 EMA, ADX > 25 | VCP Breakout, Tight Action, Momentum | EMA alignment + ADX |
| **Weak Uptrend** | Nifty > 50 EMA but < 20 EMA, ADX 15-25 | VWAP Reclaim, ORB (long bias) | Price vs EMA zones |
| **Ranging/Choppy** | Nifty between 20 & 50 EMA, ADX < 20 | Mean reversion, ORB both sides | Bollinger Band width, ADX |
| **Weak Downtrend** | Nifty < 50 EMA but > 20 EMA, ADX 15-25 | Short breakdowns, VWAP rejection | EMA alignment |
| **Strong Downtrend** | Nifty < 20 EMA < 50 EMA, ADX > 25 | Avoid longs, short breakdowns only | EMA alignment + ADX |
| **High Volatility** | India VIX > 20, large daily ranges | Reduce position size, widen stops | VIX level, ATR expansion |

### 3.2 Regime Detection Indicators

```
Primary:
  - Nifty 50 vs 20/50/200 EMA alignment
  - ADX (14) for trend strength
  - India VIX for volatility regime
  - Nifty advance/decline ratio

Secondary:
  - Sector breadth (% sectors above 20 EMA)
  - FII/DII flow direction (net buy/sell)
  - Put/Call ratio (PCR) for sentiment
  - Number of stocks at 52-week highs vs lows
```

### 3.3 Regime-Based Strategy Activation Rules

| Regime | Activate | Deactivate | Position Size |
|--------|----------|------------|---------------|
| Strong Uptrend | VCP, Tight Action, Momentum, ORB-Long | Short strategies | 100% normal |
| Weak Uptrend | ORB, VWAP Reclaim | Aggressive breakouts | 75% normal |
| Ranging | ORB (both sides), VWAP | All breakout strategies | 50% normal |
| Downtrend | Cash / Short only | All long strategies | 25% normal or flat |
| High Volatility | Widen stops, ORB with larger range | Tight-stop strategies | 50% normal |

---

## 4. Sector Heat Map Framework

### 4.1 Key NSE Sectors to Track

| Sector | Index | Key Stocks | Typical Behavior |
|--------|-------|------------|------------------|
| **Banking** | NIFTY BANK | HDFCBANK, ICICIBANK, SBIN, KOTAKBANK, AXISBANK | High beta, rate sensitive |
| **IT** | NIFTY IT | INFY, TCS, WIPRO, HCLTECH, TECHM | USD-correlated, global tech sentiment |
| **Pharma** | NIFTY PHARMA | SUNPHARMA, DRREDDY, CIPLA, DIVISLAB | Defensive, US FDA events |
| **Auto** | NIFTY AUTO | TATAMOTORS, MARUTI, M&M, BAJAJ-AUTO | Cyclical, monthly sales data |
| **FMCG** | NIFTY FMCG | HINDUNILVR, ITC, NESTLEIND, DABUR | Defensive, low volatility |
| **Metal** | NIFTY METAL | TATASTEEL, HINDALCO, JSWSTEEL, VEDL | Commodity-linked, high volatility |
| **Realty** | NIFTY REALTY | DLF, GODREJPROP, OBEROIRLTY, PRESTIGE | Rate sensitive, high beta |
| **Energy** | NIFTY ENERGY | RELIANCE, ONGC, NTPC, POWERGRID, ADANIGREEN | Mixed — commodity + utility |
| **Infrastructure** | Custom | LT, ADANIENT, ADANIPORTS, IRB | Capex cycle play |
| **PSU Bank** | NIFTY PSU BANK | SBIN, BANKBARODA, PNB, CANBK, IOB | Highest beta, government policy |

### 4.2 Sector Rotation Signals

```
Leading:     Sector breaking out while Nifty consolidates → Overweight
Confirming:  Sector and Nifty both trending same direction → Normal weight
Lagging:     Sector consolidating while Nifty advances → Underweight
Declining:   Sector breaking down → Avoid / Short candidates
```

---

## 5. Stock Universe for Algo Trading

### 5.1 Selection Criteria

| Filter | Threshold | Rationale |
|--------|-----------|-----------|
| Average daily volume | > 50 lakh shares | Ensures fills without impact |
| Average daily turnover | > ₹50 Cr | Ensures sufficient liquidity |
| Stock price | ₹100 – ₹5,000 | Avoid penny stocks (slippage) and ultra-high-priced (capital efficiency) |
| Bid-ask spread | < 0.10% | Algo-friendly execution |
| F&O availability | Preferred | Better liquidity, can hedge |
| Beta to Nifty | 0.8 – 1.5 | Avoid uncorrelated or excessively volatile |
| Trending tendency | RS rank > 50 | Prefer stocks that trend rather than mean-revert |

### 5.2 Recommended Universe

#### Tier 1 — Core (Always scan, highest liquidity)
```
RELIANCE    HDFCBANK    ICICIBANK    SBIN        INFY
TCS         BHARTIARTL  ITC          LT          BAJFINANCE
TATAMOTORS  AXISBANK    KOTAKBANK    MARUTI      WIPRO
HCLTECH     SUNPHARMA   NTPC         POWERGRID   ADANIENT
```

#### Tier 2 — Extended (Scan when sector is hot)
```
TATASTEEL   HINDALCO    JSWSTEEL     DRREDDY     CIPLA
TECHM       M&M         BAJAJ-AUTO   HINDUNILVR  NESTLEIND
DLF         GODREJPROP  VEDL         ONGC        COALINDIA
TRENT       ZOMATO      JIOFIN       DMART       PERSISTENT
```

#### Tier 3 — Momentum Candidates (Scan for VCP/Breakout setups)
```
Dynamic list based on:
  - 52-week high proximity (within 5%)
  - Relative strength vs Nifty > 80th percentile
  - Volume contraction pattern detected
  - Institutional buying (bulk/block deals)
```

### 5.3 Stocks to AVOID for Algo Trading

```
- Stocks with average volume < 10 lakh shares/day
- Stocks suspended or under ASM/GSM surveillance
- Recently listed (< 6 months) — insufficient data
- Stocks with frequent operator activity (sudden 10%+ moves on no news)
- Illiquid mid/small caps with wide spreads (> 0.3%)
```

---

## 6. Strategy Recommendations

### 6.1 Priority Matrix

| # | Strategy | Timeframe | Type | Win Rate Target | Risk:Reward | Priority | Complexity |
|---|----------|-----------|------|----------------|-------------|----------|------------|
| 1 | **VCP Breakout** | Daily | Swing | 55-65% | 1:3+ | **P0** | High |
| 2 | **Tight Action Breakout** | Daily | Swing | 55-65% | 1:3+ | **P0** | Medium |
| 3 | **ORB Enhanced** | 5m | Intraday | 50-55% | 1:2 | **P0** | Medium |
| 4 | **VWAP Reclaim/Rejection** | 5m | Intraday | 55-60% | 1:2 | **P1** | Low |
| 5 | **Supertrend + EMA Confluence** | 5m | Intraday | 50-55% | 1:1.5 | **P1** | Low |
| 6 | **Relative Strength Breakout** | Daily | Swing | 50-55% | 1:3+ | **P1** | High |
| 7 | **Gap & Go (VWAP Pullback)** | 5m | Intraday | 45-50% | 1:3 | **P2** | Medium |
| 8 | **Momentum Squeeze** | 5m/Daily | Both | 50-55% | 1:2 | **P2** | High |

### 6.2 Strategy Details

---

#### STRATEGY 1: VCP Breakout (Volatility Contraction Pattern) — P0

**Concept:** Manas Arora's core pattern. Price forms successive contractions (T1 > T2 > T3) with declining volume, then breaks out of the pivot on expanding volume.

**Entry Rules:**
- Daily timeframe
- Stock must be in an uptrend (price > 50 EMA > 150 EMA)
- Relative strength vs Nifty > 70th percentile
- Identify 2-3 successive contractions where each range is 40-60% of the previous
- Volume declining during contractions (at least 30% below 50-day average)
- Entry: breakout above pivot high with volume > 1.5x 20-day average

**Exit Rules:**
- Stop loss: Below the last contraction low (typically 3-8%)
- If SL > 5%, use smaller position size to keep risk at 0.25%
- Trail: ATR(14) x 2.0 trailing stop
- Breakeven: Move to entry after +1x ATR profit
- Time exit: If no follow-through in 10 days, exit at close
- Target: Let it run — no fixed target, trail stops handle exit

**Risk Profile:**
- Win rate: 55-65% with proper selection
- Average winner: 15-30% (multi-week holds)
- Average loser: 3-5% (quick stops)
- Expectancy per trade: HIGH

**Ideal Market Regime:** Strong Uptrend, Weak Uptrend

---

#### STRATEGY 2: Tight Action Breakout — P0

**Concept:** Stock consolidates in a tight range (ATR contracts to <50% of 20-day average) for 5-15 days, then breaks out. Tight action = institutional accumulation.

**Entry Rules:**
- Daily timeframe
- Stock above 20 EMA and 50 EMA
- 5-15 day consolidation with daily range < 2%
- ATR(14) in bottom 25th percentile of its 100-day range
- Volume below 20-day average during tight days
- Entry: Close above the consolidation high

**Exit Rules:**
- Stop loss: Below consolidation low (typically 2-5%)
- Trail with ATR(14) x 1.5
- Breakeven after +1x ATR profit
- Exit same day if closes below entry on day 1

**Risk Profile:**
- Win rate: 55-65%
- Average winner: 10-20%
- Average loser: 2-4%

**Ideal Market Regime:** Any uptrend, even works in ranging markets

---

#### STRATEGY 3: ORB Enhanced — P0

**Concept:** Enhanced version of the existing ORB script. Uses first 15-30 min range but adds gap analysis, previous day levels, and volume profile.

**Entry Rules:**
- 5m timeframe, intraday
- Capture opening range: 9:15-9:30 IST (first 3 candles) OR 9:15-9:45 IST (first 6 candles)
- Additional filters:
  - Gap analysis: If gap > 1%, only trade in gap direction
  - Previous day high/low as support/resistance
  - Volume on breakout bar > 1.5x average of OR bars
  - Nifty direction alignment (only long if Nifty > VWAP)
- Entry: First close outside OR range with volume confirmation

**Exit Rules:**
- Stop loss: Opposite end of OR (or middle of OR if range too wide)
- Max stop: 0.5% of stock price for intraday
- Target: 1:2 minimum (2x the OR range)
- Trail: After 1:1, move SL to entry; after 1:2, use 5-bar trailing low
- Time exit: No new entry after 14:30, auto-squareoff at 15:15

**Risk Profile:**
- Win rate: 50-55% (higher with gap filter)
- Average winner: 0.8-1.5%
- Average loser: 0.3-0.5%

**Ideal Market Regime:** Strong Uptrend, any trending regime

---

#### STRATEGY 4: VWAP Reclaim / Rejection — P1

**Concept:** Intraday mean-reversion/continuation using VWAP as the anchor. Long when price pulls back to VWAP from above and bounces; short when price rallies to VWAP from below and rejects.

**Entry Rules:**
- 5m timeframe, intraday
- VWAP Reclaim (Long): Price was above VWAP, pulls back to touch VWAP, bullish candle with close above VWAP
- VWAP Rejection (Short): Price was below VWAP, rallies to VWAP, bearish candle with close below VWAP
- Confirmation: EMA(9) must agree with direction
- Volume: Bounce/rejection bar volume > previous bar

**Exit Rules:**
- Stop loss: 0.3% below VWAP (long) or 0.3% above VWAP (short)
- Target: Previous high/low of the day, or 1:2 R:R
- Trail: 3-bar trailing stop after 1:1

**Risk Profile:**
- Win rate: 55-60%
- Average winner: 0.5-1.0%
- Average loser: 0.3-0.4%

**Ideal Market Regime:** Any (adapts well to all regimes)

---

#### STRATEGY 5: Supertrend + EMA Confluence — P1

**Concept:** Enhanced version of existing Supertrend. Only takes trades when Supertrend direction AND EMA(21) agree. Reduces whipsaws significantly.

**Entry Rules:**
- 5m timeframe, intraday
- Supertrend(10, 2.5) turns bullish AND price > EMA(21) → BUY
- Supertrend turns bearish AND price < EMA(21) → SELL
- Volume filter: Current bar volume > 20-bar average volume

**Exit Rules:**
- Stop loss: Supertrend level (built-in trailing nature)
- Additional: Exit if opposite signal forms on EMA
- Time exit: No entry after 14:00 IST

---

#### STRATEGY 6: Relative Strength Breakout — P1

**Concept:** Identify stocks with highest relative strength vs Nifty 50 that are breaking out of bases. RS leaders in uptrends tend to continue.

**Entry Rules:**
- Daily timeframe
- RS rank vs Nifty > 80th percentile (stock outperforming 80% of stocks)
- Sector RS also positive (sector outperforming Nifty)
- Base pattern: 3-8 week consolidation near highs
- Breakout with volume > 1.5x 20-day average

**Exit Rules:**
- Stop loss: Below base low (max 5%)
- Trail with 10 EMA on daily
- Exit if RS drops below 50th percentile

---

#### STRATEGY 7: Gap & Go (VWAP Pullback) — P2

**Concept:** Stocks that gap up > 1% on high volume, then pull back to VWAP on lower volume. Enter on VWAP bounce for continuation.

**Entry Rules:**
- 5m timeframe
- Gap up > 1% from previous close
- Gap up on volume > 2x average first-bar volume
- Wait for pullback to VWAP (within 0.2%)
- Bullish reversal candle at VWAP

---

#### STRATEGY 8: Momentum Squeeze — P2

**Concept:** Bollinger Bands (20, 2.0) squeeze inside Keltner Channels (20, 1.5). When the squeeze releases, trade in momentum direction.

**Entry Rules:**
- Both 5m (intraday) and Daily (swing)
- BB width < KC width = "squeeze is on"
- When BB expands outside KC = "squeeze fires"
- Direction: Momentum histogram (rate of change of price)
- Enter in direction of momentum on squeeze release

---

## 7. Implementation Roadmap

### Phase 1: Foundation (Week 1-2) — BUILD

```
Priority: Get first strategies running in backtest

Tasks:
  1. Build VCP Breakout strategy (strategies/examples/vcp_breakout.py)
     - Subclass Strategy from strategies.base
     - Use RiskManager for exits
     - Register in cli.py and backtest_ui.py

  2. Build Tight Action Breakout strategy (strategies/examples/tight_action.py)
     - Same integration pattern
     - Detect ATR contraction and range compression

  3. Build ORB Enhanced strategy (strategies/examples/orb_enhanced.py)
     - Upgrade from standalone script to Strategy base class
     - Add gap filter, volume filter, previous day levels
     - Register for intraday backtesting

  4. Backtest all 3 on Tier 1 stocks over 12 months of data
     - Run via CLI: python -m backtest.cli --strategy vcp_v1 --symbol SBIN --interval D
     - Compare results across stocks using the comparison feature
```

### Phase 2: Enhancement (Week 3-4) — OPTIMIZE

```
Tasks:
  1. Build VWAP Reclaim/Rejection strategy
  2. Build Supertrend + EMA Confluence strategy
  3. Add market regime detection module (data/regime.py)
     - Nifty 50 EMA alignment
     - ADX trend strength
     - VIX level tracking
  4. Parameter optimization for Phase 1 strategies
     - Walk-forward analysis
     - Out-of-sample testing
  5. Multi-stock backtest runner
     - Run strategy across entire Tier 1 universe
     - Aggregate statistics
```

### Phase 3: Production (Week 5-6) — DEPLOY

```
Tasks:
  1. Convert best-performing backtest strategies to OpenAlgo live scripts
  2. Build sector heat map scanner (data/sector_scanner.py)
  3. Build stock screener for VCP/Tight Action setups (data/screener.py)
  4. Paper trade for 2 weeks with real-time data
  5. Go live with 25% of intended capital
  6. Scale up after 1 month of live validation
```

### Phase 4: Advanced (Week 7+) — SCALE

```
Tasks:
  1. Add Relative Strength ranking system
  2. Build Gap & Go and Momentum Squeeze strategies
  3. Multi-strategy portfolio allocation
  4. Automated daily market regime report
  5. Risk dashboard with real-time P&L tracking
  6. Alert system (Telegram/Discord) for new setups
```

---

## 8. Backtest Checklist for Each Strategy

Before deploying any strategy, it MUST pass these criteria:

| Metric | Minimum Threshold | Ideal |
|--------|------------------|-------|
| Win Rate | > 45% | > 55% |
| Profit Factor | > 1.5 | > 2.0 |
| Sharpe Ratio (annualized) | > 0.5 | > 1.0 |
| Max Drawdown | < 15% | < 8% |
| Avg Win / Avg Loss | > 1.5 | > 2.5 |
| Expectancy per trade | > ₹50 (on ₹1L capital) | > ₹150 |
| Total trades (12 months) | > 30 | > 100 |
| Calmar Ratio | > 0.5 | > 1.5 |
| Consistency | Profitable in 8/12 months | 10/12 months |

---

## 9. Key Principles for Strategy Development

1. **Small loss, let winners run** — Every strategy MUST use the RiskManager for exits. Never override stop losses.

2. **Volume confirms everything** — No breakout entry without volume confirmation (>1.5x average).

3. **Trend is the friend** — Only take breakout longs in uptrends. Market regime determines which strategies are active.

4. **Fixed risk, variable reward** — Always risk 0.25% per trade. Let the trailing stop determine the reward.

5. **Same-day accountability** — If a trade is losing at the end of day 1, seriously consider exiting (use `check_same_day_adverse`).

6. **Multiple timeframe alignment** — Intraday trades should align with daily trend. Swing trades should align with weekly trend.

7. **Sector confirmation** — Prefer stocks whose sector is leading or confirming. Avoid stocks in lagging sectors.

8. **Quality over quantity** — It's better to take 3 perfect setups per week than 10 mediocre ones.

---

*This document is the north star for strategy development. Update as market conditions and backtest results evolve.*
