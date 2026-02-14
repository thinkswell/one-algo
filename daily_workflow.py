"""
Daily Trading Workflow — Manas Arora System
=============================================
One command to do everything:

    python daily_workflow.py

This script:
    1. Loads your portfolio (open positions from previous days)
    2. Fetches latest prices for all open positions
    3. Checks exit conditions (SL, same-day adverse, 20 DMA trail, extension sell)
    4. Scans Chartink for new tight-action candidates (or uses your manual list)
    5. Checks ORB + RVOL on candidates for new entries
    6. Calculates position size for each signal
    7. Saves updated portfolio state
    8. Prints full report

WORKFLOW MODES:
    --scan         Scan Chartink for new candidates + check open positions
    --check        Only check open positions (no new scan)
    --add          Add stocks manually to today's watchlist
    --report       Show portfolio summary only
    --close ID     Close a position manually

DAILY ROUTINE:
    Pre-market (8:30 AM):   python daily_workflow.py --scan
    Market open (9:20 AM):  python daily_workflow.py --check
    Mid-day (12:00 PM):     python daily_workflow.py --check
    Close (3:20 PM):        python daily_workflow.py --check
    Post-market:            python daily_workflow.py --report
"""

import sys
import math
import argparse
from pathlib import Path
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from portfolio.manager import (
    PortfolioManager, Position, ExitSignal,
    RISK_PER_TRADE_PCT, MAX_SL_PCT,
    TRAIL_DMA_PERIOD, SAME_DAY_ADVERSE_PCT,
)
from data.fetcher import HistoricalDataFetcher, FetcherError
from strategies.indicators import sma, ema

# Try Chartink (optional — works without it)
try:
    from scanners.chartink import ChartinkScanner
    HAS_CHARTINK = True
except (ImportError, Exception):
    HAS_CHARTINK = False


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

PORTFOLIO_VALUE = 1_000_000  # ₹10L
RVOL_FAST_PCT = 5.0
RVOL_SLOW_PCT = 10.0
SMALL_SL_THRESHOLD = 1.0
SMALL_SL_PRICE_CUTOFF = 1000


# ═══════════════════════════════════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

def fetch_latest_price(fetcher: HistoricalDataFetcher, symbol: str,
                       exchange: str = "NSE") -> Dict[str, Any]:
    """Fetch latest price and daily closes for a stock.

    Returns: {"price": float, "daily_closes": [...], "bars": int}
    """
    today = datetime.now()
    # Get ~40 days of daily data for 20 DMA calculation
    start = (today - timedelta(days=60)).strftime("%Y-%m-%d")
    end = today.strftime("%Y-%m-%d")

    try:
        data = fetcher.fetch(symbol, exchange, "D", start, end, use_cache=False)
        if data.empty:
            return {"price": 0, "daily_closes": [], "bars": 0}

        closes = data["close"].tolist()
        return {
            "price": closes[-1],
            "daily_closes": closes,
            "bars": len(data),
            "high": data.iloc[-1]["high"],
            "low": data.iloc[-1]["low"],
            "volume": data.iloc[-1]["volume"],
        }
    except FetcherError:
        return {"price": 0, "daily_closes": [], "bars": 0}


def compute_sl(entry_price: float, candle_low: float,
               prev_close: float) -> float:
    """Compute SL per rules."""
    sl = candle_low
    sl_dist = (entry_price - sl) / entry_price * 100 if entry_price > 0 else 0

    if sl_dist < SMALL_SL_THRESHOLD and entry_price < SMALL_SL_PRICE_CUTOFF:
        if prev_close > 0 and prev_close < entry_price:
            sl = prev_close

    max_sl = entry_price * (1 - MAX_SL_PCT / 100)
    if sl < max_sl:
        sl = max_sl

    return round(sl, 2)


def check_orb_rvol_on_5m(fetcher: HistoricalDataFetcher, symbol: str,
                          exchange: str = "NSE") -> Dict[str, Any]:
    """Check ORB + RVOL on 5m data for a single stock.

    Returns result dict with status, signal details, etc.
    """
    today = datetime.now()
    start = (today - timedelta(days=10)).strftime("%Y-%m-%d")
    end = today.strftime("%Y-%m-%d")

    try:
        data = fetcher.fetch(symbol, exchange, "5m", start, end, use_cache=False)
    except FetcherError as e:
        return {"status": "error", "message": str(e)}

    if data.empty or len(data) < 80:
        return {"status": "insufficient_data", "bars": len(data) if not data.empty else 0}

    # Group by date
    dates = {}
    for _, row in data.iterrows():
        ts = row["timestamp"]
        d = ts.date() if hasattr(ts, 'date') else ts
        if d not in dates:
            dates[d] = []
        dates[d].append(row)

    sorted_dates = sorted(dates.keys())
    if len(sorted_dates) < 3:
        return {"status": "need_more_days"}

    today_key = sorted_dates[-1]
    yesterday_key = sorted_dates[-2]
    today_bars = dates[today_key]
    yesterday_bars = dates[yesterday_key]

    if len(today_bars) < 2:
        return {"status": "waiting", "today_bars": len(today_bars)}

    prev_close = yesterday_bars[-1]["close"]

    # Avg daily volume
    daily_vols = []
    for d in sorted_dates[:-1]:
        dv = sum(row["volume"] for row in dates[d])
        if dv > 0:
            daily_vols.append(dv)

    avg_daily_vol = sum(daily_vols[-20:]) / len(daily_vols[-20:]) if daily_vols else 0
    if avg_daily_vol <= 0:
        return {"status": "no_volume_data"}

    # Opening Range
    first_bar = today_bars[0]
    or_high = first_bar["high"]
    or_low = first_bar["low"]

    # RVOL
    rvol_fast = (first_bar["volume"] / avg_daily_vol) * 100
    first_3_vol = sum(today_bars[i]["volume"] for i in range(min(3, len(today_bars))))
    rvol_slow = (first_3_vol / avg_daily_vol) * 100

    has_rvol = rvol_fast >= RVOL_FAST_PCT or (len(today_bars) >= 3 and rvol_slow >= RVOL_SLOW_PCT)

    if not has_rvol:
        return {
            "status": "no_rvol",
            "rvol_fast": round(rvol_fast, 1),
            "rvol_slow": round(rvol_slow, 1),
            "or_high": round(or_high, 2),
            "current": round(today_bars[-1]["close"], 2),
        }

    # Check for ORB breakout
    for i in range(1, len(today_bars)):
        bar = today_bars[i]
        if bar["close"] > or_high:
            entry_price = bar["close"]
            sl_price = compute_sl(entry_price, bar["low"], prev_close)

            if sl_price >= entry_price:
                continue

            risk_amount = PORTFOLIO_VALUE * (RISK_PER_TRADE_PCT / 100)
            sl_dist = entry_price - sl_price
            qty = math.floor(risk_amount / sl_dist) if sl_dist > 0 else 0
            sl_pct = sl_dist / entry_price * 100

            return {
                "status": "SIGNAL",
                "symbol": symbol,
                "entry_price": round(entry_price, 2),
                "sl_price": round(sl_price, 2),
                "sl_pct": round(sl_pct, 2),
                "quantity": qty,
                "risk_amount": round(risk_amount, 2),
                "or_high": round(or_high, 2),
                "rvol_fast": round(rvol_fast, 1),
                "rvol_slow": round(rvol_slow, 1),
                "prev_close": round(prev_close, 2),
                "bar_index": i,
            }

    return {
        "status": "rvol_ok_no_breakout",
        "or_high": round(or_high, 2),
        "current": round(today_bars[-1]["close"], 2),
        "rvol_fast": round(rvol_fast, 1),
        "rvol_slow": round(rvol_slow, 1),
    }


# ═══════════════════════════════════════════════════════════════════════════════
# WORKFLOW ACTIONS
# ═══════════════════════════════════════════════════════════════════════════════

def action_check_exits(pm: PortfolioManager, fetcher: HistoricalDataFetcher):
    """Check exit conditions for all open positions."""
    open_pos = pm.get_open_positions()
    if not open_pos:
        print("\n  No open positions to check.")
        return

    print(f"\n  Checking exits for {len(open_pos)} open position(s)...")
    print(f"  {'─' * 70}")

    price_data = {}
    for pos in open_pos:
        print(f"  Fetching data for {pos.symbol}...", end=" ")
        data = fetch_latest_price(fetcher, pos.symbol, pos.exchange)
        if data["price"] > 0:
            price_data[pos.symbol] = data
            print(f"₹{data['price']:.2f}")
        else:
            print("FAILED")

    exits = pm.check_all_exits(price_data)

    if exits:
        print(f"\n  {'!'*60}")
        print(f"  EXIT SIGNALS ({len(exits)}):")
        print(f"  {'!'*60}")

        for e in exits:
            sig: ExitSignal = e["signal"]
            pnl = e["pnl"]
            print(f"\n  {e['symbol']}")
            print(f"    Reason:  {sig.reason}")
            print(f"    Type:    {sig.exit_type}")
            print(f"    Action:  Close {'50%' if sig.quantity_pct < 100 else '100%'}")
            print(f"    Entry:   ₹{e['entry_price']:.2f}")
            print(f"    Current: ₹{e['current_price']:.2f}")
            print(f"    P&L:     ₹{pnl:+,.2f}")
            print(f"    Days:    {e['days_held']}")
            if sig.dma_20 > 0:
                print(f"    20 DMA:  ₹{sig.dma_20:.2f}")

            # Auto-close or ask
            print(f"\n    → To close: python daily_workflow.py --close {e['position_id']}")
    else:
        print(f"\n  All positions healthy. No exits triggered.")

    # Update and save
    pm.save()


def action_scan_chartink(pm: PortfolioManager, fetcher: HistoricalDataFetcher,
                         strict: bool = False):
    """Scan Chartink for new tight-action candidates."""
    if not HAS_CHARTINK:
        print("\n  Chartink scanner not available.")
        print("  Install deps: pip install requests beautifulsoup4")
        print("  Or add stocks manually: python daily_workflow.py --add")
        return

    print("\n  Scanning Chartink for tight-action stocks...")
    try:
        scanner = ChartinkScanner()
        stocks = scanner.scan_tight_action(strict=strict)
        watchlist = scanner.to_watchlist(stocks)
    except Exception as e:
        print(f"  Chartink error: {e}")
        print("  Falling back to manual mode.")
        return

    if not watchlist:
        print("  No stocks found matching tight-action criteria today.")
        return

    print(f"\n  Found {len(watchlist)} tight-action candidates:")
    print(f"  {'Symbol':<12} {'Close':>8} {'Chg%':>7} {'Volume':>10}")
    print(f"  {'─' * 42}")
    for s in watchlist[:20]:
        print(f"  {s['symbol']:<12} ₹{s['close']:>7,.2f} {s['per_chg']:>+6.1f}% {s['volume']:>10,}")

    # Check ORB + RVOL on each
    print(f"\n  Checking ORB + RVOL on candidates...")
    signals = []
    for s in watchlist[:15]:  # Check top 15
        # Skip if already have position
        if pm.get_position_by_symbol(s["symbol"]):
            print(f"  {s['symbol']:12} SKIP (already in portfolio)")
            continue

        result = check_orb_rvol_on_5m(fetcher, s["symbol"])
        status = result.get("status", "unknown")

        if status == "SIGNAL":
            signals.append(result)
            print(f"  {s['symbol']:12} *** SIGNAL *** "
                  f"Entry ₹{result['entry_price']} SL ₹{result['sl_price']} "
                  f"Qty {result['quantity']}")
        elif status == "rvol_ok_no_breakout":
            print(f"  {s['symbol']:12} RVOL OK, waiting for breakout above ₹{result['or_high']}")
        elif status == "no_rvol":
            print(f"  {s['symbol']:12} No RVOL (fast={result['rvol_fast']}%, slow={result['rvol_slow']}%)")
        else:
            print(f"  {s['symbol']:12} {status}")

    if signals:
        # Check portfolio risk before adding
        risk_info = pm.open_risk_summary()
        print(f"\n  Current open risk: {risk_info['risk_pct']:.2f}% "
              f"(max 5.0%, {'OK' if risk_info['can_add_more'] else 'FULL'})")

        if risk_info["can_add_more"]:
            print(f"\n  Entry signals ready:")
            for sig in signals:
                print(f"    {sig['symbol']:12} Entry ₹{sig['entry_price']:<8} "
                      f"SL ₹{sig['sl_price']:<8} ({sig['sl_pct']}%) "
                      f"Qty {sig['quantity']:<5} Risk ₹{sig['risk_amount']}")
                print(f"    → To enter: python daily_workflow.py --enter "
                      f"{sig['symbol']} {sig['entry_price']} {sig['sl_price']} {sig['quantity']}")


def action_add_manual(pm: PortfolioManager, fetcher: HistoricalDataFetcher):
    """Let user add stocks manually and check ORB + RVOL."""
    print("\n  Add stocks to today's watchlist (type 'done' to finish)")
    print("  Format: SYMBOL [RANGE_LOW] [RANGE_HIGH]")
    print()

    stocks = []
    while True:
        inp = input("  > ").strip()
        if inp.lower() in ("done", "quit", "exit", "q", ""):
            break
        parts = inp.split()
        if not parts:
            continue
        sym = parts[0].upper()
        if pm.get_position_by_symbol(sym):
            print(f"    {sym}: Already in portfolio, skipping")
            continue
        stocks.append({"symbol": sym, "exchange": "NSE"})
        print(f"    Added: {sym}")

    if not stocks:
        return

    print(f"\n  Checking ORB + RVOL on {len(stocks)} stocks...")
    for s in stocks:
        result = check_orb_rvol_on_5m(fetcher, s["symbol"])
        status = result.get("status", "unknown")

        print(f"\n  {s['symbol']}:")
        if status == "SIGNAL":
            print(f"    *** ENTRY SIGNAL ***")
            print(f"    Entry: ₹{result['entry_price']}")
            print(f"    SL:    ₹{result['sl_price']} ({result['sl_pct']}%)")
            print(f"    Qty:   {result['quantity']}")
            print(f"    Risk:  ₹{result['risk_amount']}")
            print(f"    RVOL:  fast={result['rvol_fast']}%, slow={result['rvol_slow']}%")
        elif status == "rvol_ok_no_breakout":
            print(f"    RVOL OK — waiting for breakout above ₹{result['or_high']}")
            print(f"    Current: ₹{result['current']}")
        elif status == "no_rvol":
            print(f"    No RVOL yet (fast={result['rvol_fast']}%, slow={result['rvol_slow']}%)")
        else:
            for k, v in result.items():
                if k != "status":
                    print(f"    {k}: {v}")
            print(f"    Status: {status}")


def action_enter(pm: PortfolioManager, symbol: str, entry_price: float,
                 sl_price: float, quantity: int, reason: str = ""):
    """Enter a new position."""
    # Check open risk
    risk_info = pm.open_risk_summary()
    if not risk_info["can_add_more"]:
        print(f"\n  BLOCKED: Open risk at {risk_info['risk_pct']:.2f}% (max 5%). "
              f"Close some positions first.")
        return

    if pm.get_position_by_symbol(symbol):
        print(f"\n  WARNING: Already have an open position in {symbol}.")

    pos = pm.add_position(
        symbol=symbol,
        exchange="NSE",
        entry_price=entry_price,
        sl_price=sl_price,
        quantity=quantity,
        reason=reason or "ORB+RVOL",
    )
    pm.save()

    risk_amt = (entry_price - sl_price) * quantity
    print(f"\n  POSITION ENTERED:")
    print(f"    Symbol:   {symbol}")
    print(f"    Entry:    ₹{entry_price:.2f}")
    print(f"    SL:       ₹{sl_price:.2f} ({(entry_price-sl_price)/entry_price*100:.1f}%)")
    print(f"    Qty:      {quantity}")
    print(f"    Value:    ₹{entry_price * quantity:,.2f}")
    print(f"    Risk:     ₹{risk_amt:,.2f} ({risk_amt/pm.portfolio_value*100:.2f}% of portfolio)")
    print(f"    ID:       {pos.position_id}")


def action_close(pm: PortfolioManager, position_id: str, exit_price: float = 0):
    """Close a position."""
    pos = pm._find_position(position_id)
    if not pos:
        # Try matching by symbol
        pos = pm.get_position_by_symbol(position_id.upper())
        if pos:
            position_id = pos.position_id
        else:
            print(f"\n  Position '{position_id}' not found.")
            print(f"  Open positions:")
            for p in pm.get_open_positions():
                print(f"    {p.position_id}: {p.symbol} ₹{p.entry_price}")
            return

    if exit_price <= 0:
        try:
            exit_price = float(input(f"  Exit price for {pos.symbol}? ₹"))
        except (ValueError, EOFError):
            print("  Invalid price. Aborted.")
            return

    pnl = (exit_price - pos.entry_price) * pos.quantity
    pm.close_position(position_id, exit_price, reason="manual_close")
    pm.save()

    print(f"\n  POSITION CLOSED:")
    print(f"    Symbol: {pos.symbol}")
    print(f"    Entry:  ₹{pos.entry_price:.2f}")
    print(f"    Exit:   ₹{exit_price:.2f}")
    print(f"    P&L:    ₹{pnl:+,.2f}")


def action_report(pm: PortfolioManager):
    """Show portfolio summary."""
    print(pm.summary())
    risk_info = pm.open_risk_summary()
    print(f"  Open Risk: ₹{risk_info['total_open_risk']:,.2f} "
          f"({risk_info['risk_pct']:.2f}% of portfolio)")
    print(f"  Can add more: {'Yes' if risk_info['can_add_more'] else 'No (at 5% limit)'}")
    print()


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(
        description="Manas Arora Daily Trading Workflow",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python daily_workflow.py --scan              # Chartink scan + check exits
  python daily_workflow.py --scan --strict     # Stricter scan (3-day tight)
  python daily_workflow.py --check             # Check open positions only
  python daily_workflow.py --add               # Add stocks manually
  python daily_workflow.py --report            # Show portfolio
  python daily_workflow.py --enter SYMBOL PRICE SL QTY
  python daily_workflow.py --close POSITION_ID [PRICE]
        """,
    )

    parser.add_argument("--scan", action="store_true", help="Scan Chartink + check exits")
    parser.add_argument("--strict", action="store_true", help="Use stricter scan criteria")
    parser.add_argument("--check", action="store_true", help="Check open positions only")
    parser.add_argument("--add", action="store_true", help="Add stocks manually")
    parser.add_argument("--report", action="store_true", help="Show portfolio summary")
    parser.add_argument("--enter", nargs=4, metavar=("SYMBOL", "PRICE", "SL", "QTY"),
                        help="Enter a new position")
    parser.add_argument("--close", nargs="+", metavar="ID_OR_PRICE",
                        help="Close a position: ID [EXIT_PRICE]")
    parser.add_argument("--portfolio", type=float, default=PORTFOLIO_VALUE,
                        help=f"Portfolio value (default: {PORTFOLIO_VALUE:,.0f})")

    args = parser.parse_args()

    # Initialize
    pm = PortfolioManager(portfolio_value=args.portfolio)
    pm.load()
    fetcher = HistoricalDataFetcher()

    print("\n" + "=" * 70)
    print("  MANAS ARORA — DAILY TRADING WORKFLOW")
    print(f"  {datetime.now().strftime('%A, %B %d, %Y %I:%M %p')}")
    print(f"  Portfolio: ₹{pm.portfolio_value:,.0f} | "
          f"Open positions: {len(pm.get_open_positions())}")
    print("=" * 70)

    if args.enter:
        sym, price, sl, qty = args.enter
        action_enter(pm, sym.upper(), float(price), float(sl), int(qty))

    elif args.close:
        pos_id = args.close[0]
        exit_price = float(args.close[1]) if len(args.close) > 1 else 0
        action_close(pm, pos_id, exit_price)

    elif args.scan:
        # Check exits first
        action_check_exits(pm, fetcher)
        # Then scan for new
        action_scan_chartink(pm, fetcher, strict=args.strict)

    elif args.check:
        action_check_exits(pm, fetcher)

    elif args.add:
        action_add_manual(pm, fetcher)

    elif args.report:
        action_report(pm)

    else:
        # Default: check exits + report
        action_check_exits(pm, fetcher)
        action_report(pm)

    pm.save()
    print("  Portfolio saved.\n")


if __name__ == "__main__":
    main()
