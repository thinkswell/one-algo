"""
Manas Arora Watchlist Monitor
==============================
You provide a list of pre-screened stocks (tight 1-2% action for 2-3 days).
This script fetches real-time 5m data and checks for:
    1. ORB (Opening Range Breakout above first 5-min candle high)
    2. RVOL (5%+ of daily avg volume in first 5 min, or 10%+ in first 15 min)
    3. Computes dynamic SL (entry candle low, prev close fallback, 4% cap)
    4. Position sizing at 0.25% portfolio risk

Usage:
    python watchlist_monitor.py

    Enter stocks interactively, or pre-fill WATCHLIST below.

Each stock: symbol, exchange, price_range_low, price_range_high
"""

import sys
import math
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from data.fetcher import HistoricalDataFetcher, FetcherError
from strategies.indicators import sma, ema


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

PORTFOLIO_VALUE = 1_000_000     # ₹10L portfolio
RISK_PER_TRADE_PCT = 0.25       # 0.25% risk per trade
MAX_SL_PCT = 4.0                # Hard cap 4% SL
SMALL_SL_THRESHOLD = 1.0        # If SL < 1% on stocks < ₹1000
SMALL_SL_PRICE_CUTOFF = 1000.0

RVOL_FAST_PCT = 5.0             # 5% of daily vol in first 5 min (1 bar)
RVOL_SLOW_PCT = 10.0            # 10% of daily vol in first 15 min (3 bars)

# Pre-fill your watchlist here (or enter interactively)
WATCHLIST: List[Dict[str, Any]] = [
    # {"symbol": "TATAELXSI", "exchange": "NSE", "range_low": 6500, "range_high": 6700},
    # {"symbol": "POLYCAB",   "exchange": "NSE", "range_low": 5800, "range_high": 6100},
]


# ═══════════════════════════════════════════════════════════════════════════════
# SIGNAL CHECKER
# ═══════════════════════════════════════════════════════════════════════════════

def compute_sl(entry_price: float, candle_low: float,
               prev_day_close: float) -> float:
    """Compute SL per Manas Arora rules:
    - SL = low of entry candle
    - If SL < 1% AND stock < ₹1000 → use prev day close
    - Max SL = 4%
    """
    sl = candle_low
    sl_dist = (entry_price - sl) / entry_price * 100

    if sl_dist < SMALL_SL_THRESHOLD and entry_price < SMALL_SL_PRICE_CUTOFF:
        if prev_day_close > 0:
            sl = prev_day_close
            sl_dist = (entry_price - sl) / entry_price * 100

    max_sl = entry_price * (1 - MAX_SL_PCT / 100)
    if sl < max_sl:
        sl = max_sl

    return round(sl, 2)


def check_orb_rvol(data, stock: Dict) -> Optional[Dict]:
    """Check ORB + RVOL conditions on 5m data.

    Returns signal dict if triggered, else None.
    """
    if len(data) < 80:
        return {"status": "insufficient_data", "bars": len(data)}

    # Group bars by date
    dates = {}
    for _, row in data.iterrows():
        ts = row["timestamp"] if "timestamp" in row else row.name
        d = ts.date() if hasattr(ts, 'date') else ts
        if d not in dates:
            dates[d] = []
        dates[d].append(row)

    sorted_dates = sorted(dates.keys())
    if len(sorted_dates) < 3:
        return {"status": "need_more_days", "days": len(sorted_dates)}

    today = sorted_dates[-1]
    yesterday = sorted_dates[-2]
    today_bars = dates[today]
    yesterday_bars = dates[yesterday]

    if len(today_bars) < 2:
        return {"status": "waiting_for_more_bars", "today_bars": len(today_bars)}

    # Previous day stats
    prev_close = yesterday_bars[-1]["close"]

    # Compute avg daily volume from previous days (exclude today)
    daily_volumes = []
    for d in sorted_dates[:-1]:
        day_vol = sum(row["volume"] for row in dates[d])
        if day_vol > 0:
            daily_volumes.append(day_vol)

    avg_daily_vol = (sum(daily_volumes[-20:]) / len(daily_volumes[-20:])
                     if daily_volumes else 0)

    if avg_daily_vol <= 0:
        return {"status": "no_volume_history"}

    # Opening Range (first bar)
    first_bar = today_bars[0]
    or_high = first_bar["high"]
    or_low = first_bar["low"]

    # RVOL checks
    first_bar_vol = first_bar["volume"]
    rvol_fast = (first_bar_vol / avg_daily_vol) * 100

    first_3_vol = sum(today_bars[i]["volume"] for i in range(min(3, len(today_bars))))
    rvol_slow = (first_3_vol / avg_daily_vol) * 100

    rvol_fast_ok = rvol_fast >= RVOL_FAST_PCT
    rvol_slow_ok = (len(today_bars) >= 3 and rvol_slow >= RVOL_SLOW_PCT)

    if not rvol_fast_ok and not rvol_slow_ok:
        return {
            "status": "no_rvol",
            "rvol_fast": f"{rvol_fast:.1f}% (need {RVOL_FAST_PCT}%)",
            "rvol_slow": f"{rvol_slow:.1f}% (need {RVOL_SLOW_PCT}%)" if len(today_bars) >= 3 else "waiting",
            "or_high": round(or_high, 2),
        }

    # Check for ORB breakout in any bar after first
    for i in range(1, len(today_bars)):
        bar = today_bars[i]
        if bar["close"] > or_high:
            # BREAKOUT FOUND!
            entry_price = bar["close"]
            candle_low = bar["low"]

            sl_price = compute_sl(entry_price, candle_low, prev_close)

            if sl_price >= entry_price:
                continue

            sl_dist_pct = (entry_price - sl_price) / entry_price * 100
            risk_amount = PORTFOLIO_VALUE * (RISK_PER_TRADE_PCT / 100)
            sl_dist = entry_price - sl_price
            qty = math.floor(risk_amount / sl_dist) if sl_dist > 0 else 0

            rvol_used = f"fast={rvol_fast:.1f}%" if rvol_fast_ok else f"slow={rvol_slow:.1f}%"

            return {
                "status": "SIGNAL",
                "symbol": stock["symbol"],
                "signal": "ORB + RVOL BUY",
                "entry_price": round(entry_price, 2),
                "or_high": round(or_high, 2),
                "stop_loss": sl_price,
                "sl_pct": round(sl_dist_pct, 2),
                "quantity": qty,
                "risk_amount": round(risk_amount, 2),
                "rvol": rvol_used,
                "rvol_fast_pct": round(rvol_fast, 1),
                "rvol_slow_pct": round(rvol_slow, 1),
                "prev_close": round(prev_close, 2),
                "candle_low": round(candle_low, 2),
                "bar_index": i,
                "timestamp": str(bar.get("timestamp", "")),
            }

    # RVOL ok but no breakout yet
    latest = today_bars[-1]
    return {
        "status": "rvol_ok_waiting_breakout",
        "or_high": round(or_high, 2),
        "current_price": round(latest["close"], 2),
        "distance_to_breakout": round(or_high - latest["close"], 2),
        "rvol_fast": f"{rvol_fast:.1f}%",
        "rvol_slow": f"{rvol_slow:.1f}%",
    }


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════════

def scan_watchlist(watchlist: List[Dict]) -> List[Dict]:
    """Scan all stocks in watchlist and return results."""
    if not watchlist:
        print("Watchlist is empty.")
        return []

    fetcher = HistoricalDataFetcher()
    signals = []
    today = datetime.now()
    start = (today - timedelta(days=10)).strftime("%Y-%m-%d")
    end = today.strftime("%Y-%m-%d")

    for stock in watchlist:
        sym = stock["symbol"]
        exch = stock.get("exchange", "NSE")
        range_low = stock.get("range_low", 0)
        range_high = stock.get("range_high", float('inf'))

        print(f"\n{'─'*65}")
        print(f"  {exch}:{sym}  |  Range: ₹{range_low} – ₹{range_high}")
        print(f"{'─'*65}")

        try:
            data = fetcher.fetch(sym, exch, "5m", start, end, use_cache=False)
            if data.empty:
                print(f"  No data returned for {sym}")
                continue

            latest_price = data.iloc[-1]["close"]
            print(f"  Latest price: ₹{latest_price:.2f}  |  Bars loaded: {len(data)}")

            # Price range filter
            if range_low > 0 and latest_price < range_low:
                print(f"  SKIP: Price ₹{latest_price:.2f} below range ₹{range_low}")
                continue
            if range_high < float('inf') and latest_price > range_high:
                print(f"  SKIP: Price ₹{latest_price:.2f} above range ₹{range_high}")
                continue

            result = check_orb_rvol(data, stock)

            if result is None:
                print(f"  No result")
                continue

            status = result.get("status", "unknown")

            if status == "SIGNAL":
                signals.append(result)
                print(f"\n  ╔═══════════════════════════════════════╗")
                print(f"  ║  *** ENTRY SIGNAL TRIGGERED ***       ║")
                print(f"  ╠═══════════════════════════════════════╣")
                print(f"  ║  Signal:  {result['signal']:<28}║")
                print(f"  ║  Entry:   ₹{result['entry_price']:<27}║")
                print(f"  ║  SL:      ₹{result['stop_loss']} ({result['sl_pct']}%){' '*(19-len(str(result['stop_loss']))-len(str(result['sl_pct'])))}║")
                print(f"  ║  Qty:     {result['quantity']:<28}║")
                print(f"  ║  Risk:    ₹{result['risk_amount']:<27}║")
                print(f"  ║  RVOL:    {result['rvol']:<28}║")
                print(f"  ║  ORH:     ₹{result['or_high']:<27}║")
                print(f"  ╚═══════════════════════════════════════╝")

            elif status == "rvol_ok_waiting_breakout":
                print(f"  RVOL OK (fast={result['rvol_fast']}, slow={result['rvol_slow']})")
                print(f"  Waiting for ORB breakout above ₹{result['or_high']}")
                print(f"  Current: ₹{result['current_price']} (need +₹{result['distance_to_breakout']})")

            elif status == "no_rvol":
                print(f"  No RVOL: fast={result['rvol_fast']}, slow={result['rvol_slow']}")
                print(f"  ORB high: ₹{result['or_high']}")

            else:
                print(f"  Status: {status}")
                for k, v in result.items():
                    if k != "status":
                        print(f"    {k}: {v}")

        except FetcherError as e:
            print(f"  Data error: {e}")
        except Exception as e:
            print(f"  Error: {e}")

    return signals


def interactive_add():
    """Let user add stocks interactively."""
    stocks = []
    print("\n╔══════════════════════════════════════════════════════════════════╗")
    print("║  MANAS ARORA WATCHLIST — Add Pre-Screened Stocks               ║")
    print("╠══════════════════════════════════════════════════════════════════╣")
    print("║  Stocks should show tight 1-2% action for past 2-3 days       ║")
    print("║  Format: SYMBOL [RANGE_LOW] [RANGE_HIGH]                       ║")
    print("║  Example: TATAELXSI 6500 6700                                  ║")
    print("║  Type 'done' when finished                                     ║")
    print("╚══════════════════════════════════════════════════════════════════╝\n")

    while True:
        inp = input("  > ").strip()
        if inp.lower() in ("done", "quit", "exit", "q", ""):
            break
        parts = inp.split()
        if not parts:
            continue

        sym = parts[0].upper()
        range_low = float(parts[1]) if len(parts) > 1 else 0
        range_high = float(parts[2]) if len(parts) > 2 else float('inf')

        stock = {
            "symbol": sym,
            "exchange": "NSE",
            "range_low": range_low,
            "range_high": range_high,
        }
        stocks.append(stock)
        rng = f"₹{range_low}-₹{range_high}" if range_high < float('inf') else f"₹{range_low}+"
        print(f"  Added: {sym} [{rng}]")

    return stocks


def main():
    print("\n" + "="*65)
    print("  MANAS ARORA — ORB + RVOL WATCHLIST MONITOR")
    print(f"  Portfolio: ₹{PORTFOLIO_VALUE:,.0f} | Risk: {RISK_PER_TRADE_PCT}% | Max SL: {MAX_SL_PCT}%")
    print(f"  RVOL gates: {RVOL_FAST_PCT}% in 5min OR {RVOL_SLOW_PCT}% in 15min")
    print("="*65)

    watchlist = WATCHLIST.copy()

    if not watchlist:
        watchlist = interactive_add()

    if not watchlist:
        print("\nNo stocks. Exiting.")
        return

    print(f"\n  Scanning {len(watchlist)} stocks...")
    signals = scan_watchlist(watchlist)

    # Summary
    print("\n" + "="*65)
    print("  SCAN SUMMARY")
    print("="*65)
    if signals:
        print(f"\n  {len(signals)} SIGNAL(S) TRIGGERED:\n")
        for s in signals:
            print(f"  {s['symbol']:12} Entry ₹{s['entry_price']:>8}"
                  f"  SL ₹{s['stop_loss']:>8} ({s['sl_pct']}%)"
                  f"  Qty {s['quantity']:>5}"
                  f"  Risk ₹{s['risk_amount']:>8}")
        total_risk = sum(s["risk_amount"] for s in signals)
        pct = total_risk / PORTFOLIO_VALUE * 100
        print(f"\n  Total risk: ₹{total_risk:,.2f} ({pct:.2f}% of portfolio)")
    else:
        print("\n  No entry signals triggered. Stocks waiting for ORB + RVOL.")
    print()


if __name__ == "__main__":
    main()
