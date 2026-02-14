# Intraday Trading Strategy Specifications — Indian Market (NSE/BSE)

> Research-backed, implementable strategy rules for algorithmic trading.
> Each strategy has a corresponding Python class in `strategies/examples/`.

---

## Table of Contents

1. [Opening Range Breakout (ORB)](#1-opening-range-breakout-orb)
2. [VWAP + EMA Strategy](#2-vwap--ema-strategy)
3. [Supertrend Strategy](#3-supertrend-strategy)
4. [VCP / Tight Action Breakout](#4-vcp--tight-action-breakout)
5. [Common Configuration](#5-common-configuration)
6. [Stock Universe Recommendations](#6-stock-universe-recommendations)

---

## 1. Opening Range Breakout (ORB)

**File:** `strategies/examples/orb_strategy.py`
**Classes:** `ORB15Strategy`, `ORB30Strategy`

### 1.1 Concept

The market's first 15–30 minutes establish a "battleground" range. Institutional order flow and overnight gap reactions settle into a high and low. A decisive breakout from this range, confirmed by volume, signals the intraday trend direction.

### 1.2 Backtested Performance (Indian Markets)

| Variant | Win Rate | Avg R | Return | Period |
|---------|----------|-------|--------|--------|
| ORB-30 + RSI≥70 exit (Nifty) | 71.4% | 0.18R | +1.54% | Jul–Oct 2025 |
| ORB-30 + Fixed 1.5R cap (Nifty) | 57.1% | 0.28R | +2.88% | Jul–Oct 2025 |
| ORB-15 (Bank Nifty) | ~60% | — | — | General |

### 1.3 Step-by-Step Rules

```
PHASE 1: DEFINE OPENING RANGE
├── Market open = 09:15 IST
├── 15-min ORB: collect bars from 09:15 to 09:29:59
├── 30-min ORB: collect bars from 09:15 to 09:44:59
├── OR_HIGH = max(high) of all bars in range
├── OR_LOW  = min(low) of all bars in range
├── OR_MID  = (OR_HIGH + OR_LOW) / 2
└── Chart timeframe: 5-minute candles

PHASE 2: VALIDATE OPENING RANGE
├── or_width = OR_HIGH - OR_LOW
├── or_width_pct = or_width / ((OR_HIGH + OR_LOW) / 2)
├── SKIP if or_width_pct > 2.0% (too wide → risk too large)
└── SKIP if or_width_pct < 0.3% (too narrow → whipsaw)

PHASE 3: ENTRY
├── LONG when:
│   ├── 5-min candle CLOSES above OR_HIGH
│   ├── Close > VWAP (institutional bias filter)
│   ├── Volume > 1.5 × 20-bar avg volume
│   └── Time between 09:30 and 14:30
├── SHORT when:
│   ├── 5-min candle CLOSES below OR_LOW
│   ├── Close < VWAP (institutional bias filter)
│   ├── Volume > 1.5 × 20-bar avg volume
│   └── Time between 09:30 and 14:30
└── Max 1 trade per day per direction

PHASE 4: STOP LOSS
├── Mode A (opposite_end): LONG SL = OR_LOW, SHORT SL = OR_HIGH
├── Mode B (midpoint): SL = OR_MID
└── Mode C (atr): SL = entry ± 1.5 × ATR(14)

PHASE 5: TARGETS
├── T1 = entry ± 1.5 × risk → move SL to breakeven
├── T2 = entry ± 2.0 × risk → primary target
├── T3 = entry ± 3.0 × risk → trailing runner
└── After T1: trail SL to breakeven

PHASE 6: TIME-BASED EXIT
└── Force square-off at 15:15 IST
```

### 1.4 Parameters

| Parameter | Default | Range | Notes |
|-----------|---------|-------|-------|
| `or_minutes` | 15 or 30 | 5–60 | 15 and 30 most common for NSE |
| `chart_tf_minutes` | 5 | 1–15 | 5m for 15-min ORB |
| `risk_reward` | 2.0 | 1.5–3.0 | Primary target multiplier |
| `sl_mode` | "opposite_end" | opposite_end/midpoint/atr | Midpoint for tighter SL |
| `volume_multiplier` | 1.5 | 1.2–2.0 | Higher = fewer but better signals |
| `use_vwap_filter` | True | True/False | Highly recommended |
| `risk_pct` | 0.01 | 0.005–0.02 | 1% of capital |
| `max_or_width_pct` | 0.02 | 0.015–0.03 | Skip if range too wide |
| `min_or_width_pct` | 0.003 | 0.002–0.005 | Skip if range too narrow |

### 1.5 Position Sizing

```
risk_amount = capital × risk_pct (e.g., ₹1,00,000 × 0.01 = ₹1,000)
risk_per_share = |entry_price - stop_loss|
quantity = risk_amount / risk_per_share
```

---

## 2. VWAP + EMA Strategy

**File:** `strategies/examples/vwap_ema_strategy.py`
**Class:** `VWAPEMAStrategy`

### 2.1 Concept

VWAP (Volume Weighted Average Price) represents the "fair value" for the day, heavily watched by institutional traders. Price above VWAP = net institutional buying; below = net selling. Combined with EMA crossovers (9/21), this creates a high-probability mean-reversion and trend-following hybrid.

### 2.2 VWAP Calculation

```python
# Resets daily at market open (09:15 IST)
typical_price = (high + low + close) / 3
cumulative_tp_volume = cumsum(typical_price × volume)  # from day start
cumulative_volume = cumsum(volume)                       # from day start
VWAP = cumulative_tp_volume / cumulative_volume

# Standard deviation bands (optional)
VWAP_upper = VWAP + 1.0 × rolling_std(typical_price, 20)
VWAP_lower = VWAP - 1.0 × rolling_std(typical_price, 20)
```

### 2.3 Step-by-Step Rules

```
SETUP: COMPUTE INDICATORS
├── VWAP: cumulative, resets daily
├── EMA_fast = EMA(close, 9)
├── EMA_slow = EMA(close, 21)
└── Chart timeframe: 5-minute candles

DIRECTIONAL BIAS:
├── Close > VWAP → BULLISH day → only LONG trades
└── Close < VWAP → BEARISH day → only SHORT trades

LONG ENTRY (ALL conditions):
├── close > VWAP
├── EMA(9) > EMA(21) (bullish momentum)
├── EMA(9) crossed above EMA(21) within last 3 bars
├── Current candle is GREEN (close > open)
├── Volume > 1.2 × 20-bar avg volume
└── Time: 09:30–14:30 IST

SHORT ENTRY (ALL conditions):
├── close < VWAP
├── EMA(9) < EMA(21) (bearish momentum)
├── EMA(9) crossed below EMA(21) within last 3 bars
├── Current candle is RED (close < open)
├── Volume > 1.2 × 20-bar avg volume
└── Time: 09:30–14:30 IST

STOP LOSS (pick one):
├── Mode A (vwap): SL = VWAP itself
├── Mode B (slow_ema): SL = EMA(21) value at entry
├── Mode C (swing): SL = lowest low (long) / highest high (short) of last 5 bars
└── Mode D (atr): SL = entry ± 1.5 × ATR(14)

TARGETS:
├── T1 = entry ± 1.5 × risk → move SL to breakeven
└── T2 = entry ± 2.0 × risk → full exit

EXIT CONDITIONS (any one):
├── Stop loss hit
├── Target hit
├── Price crosses VWAP against trade direction
├── Reverse EMA crossover
└── Force exit at 15:15 IST
```

### 2.4 Parameters

| Parameter | Default | Range | Notes |
|-----------|---------|-------|-------|
| `fast_ema_period` | 9 | 5–13 | Short-term momentum |
| `slow_ema_period` | 21 | 15–30 | Medium-term trend |
| `vwap_std_mult` | 1.0 | 0.5–2.0 | For VWAP bands |
| `volume_multiplier` | 1.2 | 1.0–1.5 | Entry volume filter |
| `risk_reward` | 2.0 | 1.5–3.0 | Target = R × risk |
| `sl_mode` | "slow_ema" | vwap/slow_ema/swing_low/atr | Recommended: slow_ema |
| `crossover_lookback` | 3 | 2–5 | Bars to check for recent crossover |
| `exit_on_vwap_cross` | True | True/False | Exit if price crosses VWAP |
| `max_trades_per_day` | 2 | 1–3 | Limit overtrading |
| `require_candle_color` | True | True/False | Green for long, red for short |

### 2.5 Time-of-Day Recommendations

| Time Window | Action |
|-------------|--------|
| 09:15–09:30 | **SKIP** — VWAP unstable, high volatility |
| 09:30–11:30 | **PRIME TIME** — best signals, trends establish |
| 11:30–13:30 | **LUNCH RANGE** — lower probability, tighter targets |
| 13:30–14:30 | **AFTERNOON TREND** — new trends can start |
| 14:30–15:30 | **NO NEW ENTRIES** — only manage existing trades |

---

## 3. Supertrend Strategy

**File:** `strategies/examples/supertrend_strategy.py`
**Classes:** `SupertrendStrategy`, `SupertrendEMAStrategy`

### 3.1 Concept

Supertrend is an ATR-based trend-following indicator that provides a dynamic support/resistance line. When price is above the line (green) = uptrend; below (red) = downtrend. The line itself serves as a trailing stop loss that automatically tightens as the trend progresses.

### 3.2 Calculation (for implementation)

```python
# Step 1: True Range
TR = max(high - low, abs(high - prev_close), abs(low - prev_close))

# Step 2: Average True Range
ATR = EMA(TR, atr_period)  # or SMA

# Step 3: Basic bands
HL2 = (high + low) / 2
basic_upper = HL2 + multiplier × ATR
basic_lower = HL2 - multiplier × ATR

# Step 4: Final bands (smoothed — key to Supertrend)
if prev_close <= prev_final_upper:
    final_upper = min(basic_upper, prev_final_upper)
else:
    final_upper = basic_upper

if prev_close >= prev_final_lower:
    final_lower = max(basic_lower, prev_final_lower)
else:
    final_lower = basic_lower

# Step 5: Trend direction
if prev_trend == UP:
    trend = DOWN if close < final_lower else UP
else:  # prev_trend == DOWN
    trend = UP if close > final_upper else DOWN

# Step 6: Supertrend line
supertrend = final_lower if trend == UP else final_upper
```

### 3.3 Step-by-Step Rules

```
SIGNAL: TREND REVERSAL
├── LONG signal: Supertrend flips from DOWN → UP
│   └── close crossed above upper band (resistance becomes support)
├── SHORT signal: Supertrend flips from UP → DOWN
│   └── close crossed below lower band (support becomes resistance)
└── The Supertrend line = dynamic trailing SL

ENTRY:
├── Enter on the bar where trend reversal occurs
├── Confirm: close is on the correct side of ST line
├── Optional volume filter: vol > 1.3 × avg
└── Time: 09:30–14:30 IST

STOP LOSS:
├── = Supertrend line itself (naturally trails)
├── LONG SL = lower band (rises as trend progresses)
└── SHORT SL = upper band (falls as trend progresses)

TARGETS:
├── Option A: NO fixed target — ride the trend with trailing ST line
├── Option B: Fixed target = risk_reward × initial_risk
└── Exit signal = next Supertrend reversal

EXIT:
├── Supertrend reversal (primary exit)
├── Stop loss hit (ST line touched)
├── Fixed target hit (if configured)
└── Force exit at 15:15 IST
```

### 3.4 Parameter Sets for Indian Markets

| Profile | ATR Period | Multiplier | Timeframe | Use Case |
|---------|-----------|------------|-----------|----------|
| **Conservative** | 10 | 3.0 | 15-min | Fewer signals, higher accuracy. Best for trending days. |
| **Moderate** | 10 | 2.5 | 5-min | Balanced signals and accuracy. Good default. |
| **Aggressive** | 7 | 3.0 | 5-min | More signals, catches shorter trends. |
| **Scalping** | 5 | 1.5 | 3-min | Maximum signals. High noise, needs experience. |

### 3.5 EMA Confirmation (SupertrendEMAStrategy)

Adding EMA as a trend filter dramatically reduces false signals:

```
LONG only if:
├── Supertrend flipped UP
├── EMA(50) > EMA(200) — broad uptrend
└── Close > EMA(200) — price above long-term trend

SHORT only if:
├── Supertrend flipped DOWN
├── EMA(50) < EMA(200) — broad downtrend
└── Close < EMA(200) — price below long-term trend
```

| EMA Combo | Supertrend Params | Timeframe | Style |
|-----------|-------------------|-----------|-------|
| EMA(50, 200) | ST(10, 3) | 15-min | Position intraday |
| EMA(9, 21) | ST(7, 3) | 5-min | Scalping |
| EMA(20, 50) | ST(10, 2) | 5-min | Balanced |

---

## 4. VCP / Tight Action Breakout (Manas Arora Style)

**File:** `strategies/examples/vcp_breakout_strategy.py`
**Classes:** `VCPScreener`, `VCPBreakoutStrategy`

### 4.1 Concept

This is a two-phase strategy:
1. **Pre-market screening (daily data):** Find stocks that have shown momentum (30-40% move), consolidated (4-5 weeks), and now show tight action (daily range < 2-3%).
2. **Intraday execution:** Trade the breakout from the tight range in the first 15-60 minutes with volume confirmation.

### 4.2 Phase 1: Screening Rules (VCPScreener)

```
STEP 1: MOMENTUM FILTER (stock has moved 30-40%+ recently)
├── 3-month return ≥ 30%
├── Current price ≥ 30% above 3-month low
├── Within 25% of 52-week high
│   └── (52w_high - price) / 52w_high ≤ 0.25
├── Price > 200-day SMA
├── SMA stack: price > 50 SMA > 150 SMA > 200 SMA
└── 200-day SMA is rising (current > 20 days ago)

STEP 2: CONSOLIDATION FILTER (forming a base)
├── Price range in last 20-40 days < 15% of consolidation-start price
├── Second half of consolidation is tighter than first half
│   └── range(second_half) < range(first_half) = volatility contraction
└── Duration: 20-40 trading days (≈ 4-8 weeks)

STEP 3: TIGHT ACTION FILTER (volatility contracted to minimum)
├── At least 2 consecutive days where:
│   ├── Daily range (high-low)/close < 2.5%
│   └── Volume < 0.7 × 20-day average volume
└── ADR(5) < ADR(20) — confirming contraction

STEP 4: QUALITY FILTERS
├── Price ≥ ₹50
├── Average daily volume ≥ 100,000 shares
├── 3-month return > Nifty 3-month return (relative strength)
└── Output: breakout_level, tight_range_low, tight_range_high
```

### 4.3 Phase 2: Intraday Execution Rules (VCPBreakoutStrategy)

```
PRE-TRADE CHECKS:
├── Stock is on VCPScreener watchlist
├── Know: breakout_level, tight_range_low, tight_range_high
└── Check gap: skip if gap-up > 3% from previous close

ENTRY (ALL conditions):
├── 5-min candle CLOSES above breakout_level
├── Candle is GREEN (close > open)
├── Volume > 2.0 × 20-bar avg volume (volume surge)
├── Time: 09:15–12:00 IST (first hour preferred)
├── Risk ≤ 3% of entry price (max SL distance)
└── Risk:Reward ≥ 1:3

STOP LOSS:
├── SL = tight_range_low (below entire tight range)
├── Alternative: breakout_level - 0.5% buffer
└── Max SL = 3% from entry price

TARGETS:
├── T1 = entry + 1.5 × risk → book 50%, trail SL to breakeven
├── T2 = entry + 3.0 × risk → primary target
├── T3 = entry + 5.0 × risk → runner (trail SL to T1)
└── Minimum R:R = 1:3 (do NOT take trades below this)

FAILURE DETECTION:
├── If price goes back inside tight range within 2 bars → EXIT immediately
└── Don't wait for SL — breakout has failed

TIME EXIT:
└── Force square-off at 15:15 IST (for intraday)
```

### 4.4 Programmatic Screening (Python Pseudocode)

```python
# Run daily at 09:00 AM before market opens
for symbol in nse_universe:
    df = get_daily_data(symbol, days=252)

    # 1. Momentum
    ret_3m = (df.close[-1] / df.close[-63]) - 1
    if ret_3m < 0.30: continue

    low_3m = df.low[-63:].min()
    if (df.close[-1] / low_3m - 1) < 0.30: continue

    high_52w = df.high[-252:].max()
    if (high_52w - df.close[-1]) / high_52w > 0.25: continue

    # 2. SMA stack
    sma50  = df.close[-50:].mean()
    sma150 = df.close[-150:].mean()
    sma200 = df.close[-200:].mean()
    if not (df.close[-1] > sma50 > sma150 > sma200): continue

    # 3. Consolidation
    for days in range(20, 41):
        window = df[-days:]
        range_pct = (window.high.max() - window.low.min()) / df.close[-days]
        if range_pct < 0.15:
            # Check volatility contraction
            half = days // 2
            if (window[-half:].high.max() - window[-half:].low.min()) < \
               (window[:half].high.max() - window[:half].low.min()):
                consolidation_ok = True
                break

    # 4. Tight action
    tight_count = 0
    for i in [-1, -2, -3]:
        daily_range = (df.high[i] - df.low[i]) / df.close[i]
        vol_ratio = df.volume[i] / df.volume[-20:].mean()
        if daily_range < 0.025 and vol_ratio < 0.7:
            tight_count += 1
        else:
            break
    if tight_count < 2: continue

    # 5. Compute levels
    breakout_level = df.high[-5:].max() * 1.002
    tight_range_low = min(df.low[i] for i in range(-tight_count, 0))
    watchlist.append(symbol, breakout_level, tight_range_low)
```

### 4.5 Parameters

| Parameter | Default | Range | Notes |
|-----------|---------|-------|-------|
| **Screener** | | | |
| `min_3m_return` | 0.30 | 0.20–0.50 | 30% min momentum |
| `max_from_high` | 0.25 | 0.15–0.30 | Within 25% of 52W high |
| `min_consolidation_days` | 20 | 15–25 | ~4 weeks |
| `max_consolidation_days` | 40 | 30–60 | ~8 weeks |
| `max_consolidation_range` | 0.15 | 0.10–0.20 | Max 15% range |
| `tight_days` | 2 | 1–3 | Consecutive tight days |
| `max_tight_range_pct` | 0.025 | 0.02–0.03 | Daily range < 2.5% |
| `tight_volume_ratio` | 0.7 | 0.5–0.8 | Volume below avg |
| **Execution** | | | |
| `volume_multiplier` | 2.0 | 1.5–3.0 | Breakout volume surge |
| `min_risk_reward` | 3.0 | 2.0–5.0 | Minimum R:R ratio |
| `max_sl_pct` | 0.03 | 0.02–0.05 | Max 3% SL |
| `max_gap_pct` | 0.03 | 0.02–0.05 | Skip if gap > 3% |
| `entry_end` | "12:00" | 10:15–14:00 | Earlier = better signals |

---

## 5. Common Configuration

### 5.1 Market Hours (IST)

```
Market Open:   09:15
Pre-Open:      09:00–09:15 (auction, no execution)
Core Session:  09:15–15:30
Last Trade:    15:30
```

### 5.2 Universal Time Filters

| Filter | Value | Reason |
|--------|-------|--------|
| Skip first 15 min | 09:15–09:30 | High volatility, gap reactions, unstable VWAP |
| No new entries after | 14:30 | Not enough time for targets to play out |
| Force square-off | 15:15 | Safety margin before market close |

### 5.3 Position Sizing Formula

```python
risk_amount = capital × risk_pct
risk_per_share = abs(entry_price - stop_loss_price)
quantity = int(risk_amount / risk_per_share)
quantity = max(quantity, 1)  # at least 1 share

# Example:
# Capital = ₹5,00,000, Risk = 1%, Entry = ₹2500, SL = ₹2475
# risk_amount = 5,00,000 × 0.01 = ₹5,000
# risk_per_share = |2500 - 2475| = ₹25
# quantity = 5,000 / 25 = 200 shares
```

### 5.4 Commission and Slippage (Indian Markets)

| Component | Value | Notes |
|-----------|-------|-------|
| Brokerage | 0.03% or ₹20/order | Discount broker (Zerodha, Fyers) |
| STT | 0.025% (sell side) | Securities Transaction Tax |
| Exchange charges | ~0.003% | NSE charges |
| GST | 18% on brokerage | |
| Stamp duty | 0.003% (buy side) | |
| **Total round-trip** | **~0.08–0.10%** | |
| Slippage assumption | 0.05% | Conservative for liquid stocks |

---

## 6. Stock Universe Recommendations

### 6.1 By Strategy

| Strategy | Best Universe | Why |
|----------|---------------|-----|
| **ORB** | NIFTY 50, BANK NIFTY futures/options, top 10 liquid stocks | Needs high liquidity for breakout fills |
| **VWAP + EMA** | NIFTY 50 stocks, BANK NIFTY stocks | VWAP is meaningful only with high volume |
| **Supertrend** | NIFTY 50, trending mid-caps, sectoral leaders | Works best in trending instruments |
| **VCP Breakout** | NIFTY MIDCAP 100, NIFTY SMALLCAP 250 | VCP patterns form more often in mid/small caps |

### 6.2 Top Liquid Stocks for ORB / VWAP / Supertrend

```
RELIANCE, HDFCBANK, ICICIBANK, TCS, INFY, SBIN,
BAJFINANCE, KOTAKBANK, BHARTIARTL, ITC, LT,
AXISBANK, TATAMOTORS, MARUTI, WIPRO, HCLTECH,
ADANIENT, SUNPHARMA, TITAN, ASIANPAINT
```

### 6.3 Index Instruments

```
NIFTY 50 (NSE:NIFTY50-INDEX)     — ORB, Supertrend, VWAP
BANK NIFTY (NSE:BANKNIFTY-INDEX) — ORB (highly popular), Supertrend
NIFTY NEXT 50                     — VCP screening universe
NIFTY MIDCAP 100                  — VCP screening universe
```

---

## Summary: Strategy Quick Reference

| Strategy | Entry | SL | Target | Time Window | Trades/Day |
|----------|-------|----|--------|-------------|------------|
| ORB-15 | Close > OR_HIGH + vol + VWAP | OR_LOW | 2R | 09:30–14:30 | 1 |
| ORB-30 | Close > OR_HIGH + vol + VWAP | OR_LOW | 2R | 09:45–14:30 | 1 |
| VWAP+EMA | Close > VWAP + EMA cross + vol | EMA(21) | 2R | 09:30–14:30 | 2 |
| Supertrend | ST flip + close on right side | ST line | Trailing | 09:30–14:30 | 3 |
| ST+EMA | ST flip + EMA(50)>EMA(200) | ST line | Trailing | 09:30–14:30 | 3 |
| VCP | Close > breakout + 2x vol | Tight low | 3R | 09:15–12:00 | 2 |
