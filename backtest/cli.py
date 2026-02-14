#!/usr/bin/env python
"""
CLI for the backtesting engine.

Usage examples:

    # Run a strategy on SBIN daily data
    python -m backtest.cli --strategy my_strat_v1 --symbol SBIN --exchange NSE \
        --interval D --from 2025-02-01 --to 2026-02-13

    # Compare two versions
    python -m backtest.cli --compare strat_a strat_b --symbol SBIN \
        --exchange NSE --interval D --from 2025-02-01 --to 2026-02-13

    # List registered strategy versions
    python -m backtest.cli --list-strategies
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Ensure project root is importable
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import DEFAULT_INITIAL_CAPITAL, DEFAULT_COMMISSION_PCT, DEFAULT_SLIPPAGE_PCT
from data.fetcher import HistoricalDataFetcher, FetcherError
from strategies.registry import StrategyVersionRegistry
from backtest.engine import BacktestEngine
from backtest.metrics import (
    calculate_metrics,
    compare_versions,
    format_metrics_table,
    format_comparison_table,
)

# ── Strategy imports ──────────────────────────────────────────────────────────
from strategies.examples.rubber_band import RubberBandV1, RubberBandV2
from strategies.examples.zscore_vwap import ZScoreVwapV1, ZScoreVwapV2
from strategies.examples.cumulative_rsi import CumulativeRsiV1, CumulativeRsiV2
from strategies.examples.manas_arora import ManasAroraV1, ManasAroraV2

# ── Strategy registry (add new strategies here) ──────────────────────────────
# Format:  "cli_name": StrategyClass
_STRATEGIES = {
    "rubber_band_v1": RubberBandV1,
    "rubber_band_v2": RubberBandV2,
    "zscore_vwap_v1": ZScoreVwapV1,
    "zscore_vwap_v2": ZScoreVwapV2,
    "cum_rsi_v1": CumulativeRsiV1,
    "cum_rsi_v2": CumulativeRsiV2,
    "manas_arora_v1": ManasAroraV1,
    "manas_arora_v2": ManasAroraV2,
}


def _get_strategy(name: str):
    """Instantiate a strategy by its CLI name."""
    cls = _STRATEGIES.get(name)
    if cls is None:
        print(f"Error: Unknown strategy '{name}'.")
        print(f"Available: {', '.join(sorted(_STRATEGIES.keys())) if _STRATEGIES else '(none registered)'}")
        sys.exit(1)
    return cls()


def _run_backtest(args: argparse.Namespace):
    """Fetch data, run backtest, display results."""
    strategy = _get_strategy(args.strategy)

    print(f"\n{'=' * 60}")
    print(f"  Backtest: {strategy.name} v{strategy.version}")
    print(f"  Symbol:   {args.exchange}:{args.symbol}")
    print(f"  Interval: {args.interval}")
    print(f"  Period:   {args.start} → {args.end}")
    print(f"  Capital:  ₹{args.capital:,.2f}")
    print(f"  Mode:     {'Intraday' if args.intraday else 'Positional'}")
    print(f"{'=' * 60}\n")

    # Fetch data
    print("Fetching historical data...")
    fetcher = HistoricalDataFetcher()
    try:
        data = fetcher.fetch(
            symbol=args.symbol,
            exchange=args.exchange,
            interval=args.interval,
            start_date=args.start,
            end_date=args.end,
            use_cache=not args.no_cache,
        )
    except FetcherError as e:
        print(f"Error fetching data: {e}")
        sys.exit(1)

    if data.empty:
        print("No data returned. Check symbol/exchange/dates.")
        sys.exit(1)

    print(f"Loaded {len(data)} bars.\n")

    # Run backtest
    engine = BacktestEngine(
        initial_capital=args.capital,
        commission_pct=args.commission,
        slippage_pct=args.slippage,
        intraday=args.intraday,
    )
    result = engine.run(
        strategy=strategy,
        data=data,
        symbol=args.symbol,
        exchange=args.exchange,
        interval=args.interval,
    )

    # Calculate and display metrics
    metrics = calculate_metrics(result)
    print(format_metrics_table(metrics))

    # Trade summary
    if result.trades:
        print(f"\n  Trades ({len(result.trades)} total):")
        print(f"  {'#':<4} {'Action':<6} {'Entry':>10} {'Exit':>10} {'P&L':>10} {'Bars':>5} {'Reason'}")
        print(f"  {'─' * 75}")
        for i, t in enumerate(result.trades, 1):
            pnl_str = f"₹{t.pnl:,.2f}" if t.pnl is not None else "N/A"
            exit_str = f"₹{t.exit_price:,.2f}" if t.exit_price is not None else "open"
            print(
                f"  {i:<4} {t.action:<6} ₹{t.entry_price:>9,.2f} {exit_str:>10} {pnl_str:>10} "
                f"{t.bars_held:>5} {t.reason_exit[:30]}"
            )

    # Save result
    if args.save:
        path = engine.save_result(result)
        print(f"\n  Result saved → {path}")

    # Register version
    if args.register:
        registry = StrategyVersionRegistry()
        try:
            vpath = registry.save_version(strategy, description=f"Backtest on {args.symbol}")
            print(f"  Version registered → {vpath}")
        except FileExistsError:
            print(f"  Version {strategy.version} already registered.")

    return result, metrics


def _run_comparison(args: argparse.Namespace):
    """Run two strategies and compare."""
    strat_a_name, strat_b_name = args.compare

    print(f"\nComparing: {strat_a_name} vs {strat_b_name}")
    print(f"Symbol: {args.exchange}:{args.symbol} | Interval: {args.interval}")
    print(f"Period: {args.start} → {args.end}\n")

    # Fetch data once (shared)
    fetcher = HistoricalDataFetcher()
    try:
        data = fetcher.fetch(
            symbol=args.symbol,
            exchange=args.exchange,
            interval=args.interval,
            start_date=args.start,
            end_date=args.end,
            use_cache=not args.no_cache,
        )
    except FetcherError as e:
        print(f"Error fetching data: {e}")
        sys.exit(1)

    if data.empty:
        print("No data returned.")
        sys.exit(1)

    print(f"Loaded {len(data)} bars.\n")

    engine = BacktestEngine(
        initial_capital=args.capital,
        commission_pct=args.commission,
        slippage_pct=args.slippage,
        intraday=args.intraday,
    )

    # Run strategy A
    strat_a = _get_strategy(strat_a_name)
    print(f"Running {strat_a}...")
    result_a = engine.run(strat_a, data.copy(), args.symbol, args.exchange, args.interval)
    metrics_a = calculate_metrics(result_a)

    # Run strategy B
    strat_b = _get_strategy(strat_b_name)
    print(f"Running {strat_b}...\n")
    result_b = engine.run(strat_b, data.copy(), args.symbol, args.exchange, args.interval)
    metrics_b = calculate_metrics(result_b)

    # Compare
    comp = compare_versions(result_a, result_b, metrics_a, metrics_b)
    print(format_comparison_table(comp))


def _list_strategies(args: argparse.Namespace):
    """List available strategies and registered versions."""
    print("\nAvailable strategies for backtesting:")
    if not _STRATEGIES:
        print("  (none registered yet — add strategies to _STRATEGIES dict in cli.py)")
    else:
        print(f"  {'Name':<20} {'Strategy':<20} {'Version'}")
        print(f"  {'─' * 55}")
        for cli_name, cls in sorted(_STRATEGIES.items()):
            instance = cls()
            print(f"  {cli_name:<20} {instance.name:<20} v{instance.version}")

    # Check registry
    registry = StrategyVersionRegistry()
    strategies = registry.list_strategies()
    if strategies:
        print(f"\nRegistered strategy versions:")
        for sname in strategies:
            versions = registry.list_versions(sname)
            vers = ", ".join(f"v{v['version']}" for v in versions)
            print(f"  {sname}: {vers}")
    print()


def main():
    parser = argparse.ArgumentParser(
        description="Backtest trading strategies against historical data.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    # Mode selection
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--strategy", "-s",
        type=str,
        help="Strategy to backtest (e.g., my_strat_v1)",
    )
    mode_group.add_argument(
        "--compare", "-c",
        nargs=2,
        metavar=("STRAT_A", "STRAT_B"),
        help="Compare two strategies side-by-side",
    )
    mode_group.add_argument(
        "--list-strategies", "-l",
        action="store_true",
        help="List available strategies and registered versions",
    )

    # Data parameters
    parser.add_argument("--symbol", type=str, default="SBIN", help="Symbol (default: SBIN)")
    parser.add_argument("--exchange", type=str, default="NSE", help="Exchange (default: NSE)")
    parser.add_argument("--interval", type=str, default="D", help="Interval (default: D)")
    parser.add_argument("--from", dest="start", type=str, default="2025-02-13",
                        help="Start date YYYY-MM-DD (default: 2025-02-13)")
    parser.add_argument("--to", dest="end", type=str, default="2026-02-13",
                        help="End date YYYY-MM-DD (default: 2026-02-13)")

    # Engine parameters
    parser.add_argument("--capital", type=float, default=DEFAULT_INITIAL_CAPITAL,
                        help=f"Initial capital (default: {DEFAULT_INITIAL_CAPITAL:,.0f})")
    parser.add_argument("--commission", type=float, default=DEFAULT_COMMISSION_PCT,
                        help=f"Commission %% (default: {DEFAULT_COMMISSION_PCT})")
    parser.add_argument("--slippage", type=float, default=DEFAULT_SLIPPAGE_PCT,
                        help=f"Slippage %% (default: {DEFAULT_SLIPPAGE_PCT})")
    parser.add_argument("--positional", dest="intraday", action="store_false",
                        help="Positional mode (no intraday squareoff)")

    # Output options
    parser.add_argument("--save", action="store_true", help="Save result to disk")
    parser.add_argument("--register", action="store_true", help="Register strategy version")
    parser.add_argument("--no-cache", action="store_true", help="Skip data cache")

    args = parser.parse_args()

    if args.list_strategies:
        _list_strategies(args)
    elif args.compare:
        _run_comparison(args)
    elif args.strategy:
        _run_backtest(args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
