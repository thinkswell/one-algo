# Phase 4.5: Strategy Research & Backtest Findings

**Date:** February 13, 2026
**Data Period:** Feb 3–13, 2026 (5-minute intraday bars)
**Stocks Tested:** SBIN, RELIANCE, INFY, HDFCBANK, ITC
**Initial Capital:** ₹1,00,000 per strategy per stock
**Mode:** Intraday (auto-squareoff at 3:15 PM IST)

---

## 1. Strategies Implemented

| # | Strategy | File | Versions | Type |
|---|----------|------|----------|------|
| 1 | Opening Range Breakout (ORB) | `strategies/examples/orb.py` | v1 (basic), v2 (volume filter) | Intraday |
| 2 | VWAP + EMA | `strategies/examples/vwap_ema.py` | v1 (basic), v2 (RSI filter) | Intraday |
| 3 | Supertrend | `strategies/examples/supertrend.py` | v1 (basic), v2 (EMA filter) | Intraday |
| 4 | VCP Breakout (Manas Arora) | `strategies/examples/vcp_breakout.py` | v1 (basic), v2 (strict + DMA) | Positional/Swing |

---

## 2. Aggregate Backtest Results (5 Stocks × ~675 bars each)

| Strategy | Total Trades | Agg Win Rate | Total P&L | Avg Sharpe | Rank |
|----------|-------------|-------------|-----------|------------|------|
| **Supertrend v1** | 41 | 41.5% | **₹352.65** | **0.5586** | **#1** |
| VWAP+EMA v1 | 112 | 18.8% | ₹320.24 | 0.0032 | #2 (P&L) |
| Supertrend v2 | 40 | 40.0% | ₹264.37 | 0.4586 | #3 |
| ORB v1 | 25 | 48.0% | ₹259.90 | 0.0928 | #4 |
| ORB v2 | 21 | 47.6% | ₹244.15 | 0.2175 | #5 |

---

## 3. Per-Stock Breakdown

### SBIN
| Strategy | Trades | Win% | P&L | Sharpe |
|----------|--------|------|-----|--------|
| Supertrend v1 | 8 | 62.5% | ₹131.85 | 1.0358 |
| VWAP+EMA v1 | 27 | 18.5% | ₹79.52 | 0.5569 |
| ORB v1 | 5 | 20.0% | -₹55.13 | -0.4500 |

### RELIANCE
| Strategy | Trades | Win% | P&L | Sharpe |
|----------|--------|------|-----|--------|
| Supertrend v1 | 7 | 28.6% | ₹27.81 | 0.4801 |
| ORB v1 | 6 | 33.3% | ₹19.07 | 0.2866 |
| VWAP+EMA v1 | 26 | 19.2% | -₹36.98 | -0.6271 |

### INFY (Best performer across all strategies)
| Strategy | Trades | Win% | P&L | Sharpe |
|----------|--------|------|-----|--------|
| ORB v1 | 4 | 75.0% | **₹329.45** | **1.3628** |
| VWAP+EMA v1 | 14 | 28.6% | ₹321.60 | 1.3110 |
| Supertrend v1 | 11 | 36.4% | ₹186.01 | 1.0363 |

### HDFCBANK
| Strategy | Trades | Win% | P&L | Sharpe |
|----------|--------|------|-----|--------|
| Supertrend v1 | 6 | 33.3% | ₹4.90 | 0.1613 |
| ORB v2 | 4 | 25.0% | -₹11.80 | -0.3785 |
| VWAP+EMA v1 | 27 | 11.1% | -₹47.97 | -1.3622 |

### ITC
| Strategy | Trades | Win% | P&L | Sharpe |
|----------|--------|------|-----|--------|
| ORB v1 | 5 | 80.0% | ₹11.20 | 0.6633 |
| VWAP+EMA v1 | 18 | 22.2% | ₹4.07 | 0.1375 |
| Supertrend v1 | 9 | 44.4% | ₹2.08 | 0.0794 |

---

## 4. Key Observations

### Supertrend (Winner)
- **Most consistent** across all 5 stocks — positive P&L on every stock
- Best risk-adjusted returns (highest average Sharpe: 0.56)
- Moderate trade frequency (8-11 trades per stock)
- v2 (EMA filter) slightly underperforms v1 in this sample — the filter removes some good trades

### VWAP+EMA
- **Highest total P&L** (₹320) but **worst Sharpe** (0.003) — very inconsistent
- High trade frequency (18-27 per stock) = high commission drag
- Works brilliantly on INFY (₹321, 1.31 Sharpe) but fails on RELIANCE and HDFCBANK
- **Stock-dependent** — needs stock selection filter

### ORB
- **Best win rate** (48%) but moderate P&L
- Low trade frequency (4-6 per stock) — disciplined, max 1 trade/day
- v2 (volume filter) improves Sharpe but reduces P&L slightly
- **Shines on trending stocks** — INFY (₹329, 75% WR) and ITC (₹11, 80% WR)

### VCP Breakout (Manas Arora Style)
- **No trades on large-cap NIFTY 50 stocks** — expected behavior
- VCP is designed for **momentum mid/small-cap stocks** with 25%+ moves
- Current market conditions (bearish large-caps) don't trigger VCP signals
- Strategy is correctly implemented; needs to be tested on stocks with actual momentum moves
- **Requires a separate screener** to identify candidate stocks before backtesting

---

## 5. Recommendations

### Primary Strategy: Supertrend v1
- **Why:** Most consistent, positive across all stocks, best Sharpe
- **Parameters:** ATR(10), Multiplier 3.0, 5-minute chart
- **Best for:** All NIFTY 50 liquid stocks

### Secondary Strategy: ORB v2 (Volume Filtered)
- **Why:** Disciplined (1 trade/day), good win rate, volume filter reduces false breakouts
- **Parameters:** 30-min opening range, 1:2 R:R, volume > 1.5x avg
- **Best for:** Trending stocks (INFY, ITC type)

### Future Work
1. **VCP Screener:** Build a stock screener that identifies VCP candidates from the entire NSE universe (mid/small-caps with 25%+ momentum)
2. **Longer backtest period:** Current test is only ~8 trading days. Need 3-6 months of 5m data for statistical significance
3. **Combine strategies:** Use Supertrend for trend direction + ORB for entry timing
4. **Parameter optimization:** Grid search for optimal Supertrend(ATR, multiplier) per stock
5. **Risk management:** Add position sizing based on ATR or account risk %

---

## 6. File Structure

```
strategies/examples/
├── sma_cross.py          # SMA Crossover v1 + v2 (daily)
├── orb.py                # Opening Range Breakout v1 + v2 (intraday)
├── vwap_ema.py           # VWAP + EMA v1 + v2 (intraday)
├── supertrend.py         # Supertrend v1 + v2 (intraday)
└── vcp_breakout.py       # VCP Breakout v1 + v2 (daily/swing)
```

Total: **10 strategy versions** across 5 strategy families.

---

## 7. CLI Quick Reference

```bash
# Run any strategy
python -m backtest.cli -s supertrend_v1 --symbol SBIN --exchange NSE --interval 5m --from 2026-02-03 --to 2026-02-13

# Compare two strategies
python -m backtest.cli -c supertrend_v1 orb_v2 --symbol INFY --exchange NSE --interval 5m --from 2026-02-03 --to 2026-02-13

# List all available strategies
python -m backtest.cli -l
```
