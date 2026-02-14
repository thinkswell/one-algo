"""Backtest metrics – P&L, win rate, max drawdown, Sharpe ratio, and version comparison."""

from __future__ import annotations

import math
from typing import Dict, Any, List, Optional

# ---------------------------------------------------------------------------
# Metric calculation
# ---------------------------------------------------------------------------

_TRADING_DAYS_PER_YEAR = 252


def calculate_metrics(result) -> Dict[str, Any]:
    """Calculate comprehensive performance metrics from a ``BacktestResult``.

    Parameters
    ----------
    result:
        A :class:`backtest.engine.BacktestResult` instance.

    Returns
    -------
    dict
        A flat dictionary of named metrics.  All monetary values are rounded
        to two decimal places; ratios to four.
    """
    trades = result.trades
    equity_curve = result.equity_curve
    initial_capital: float = result.initial_capital

    total_trades = len(trades)

    # ── Edge case: no trades ──────────────────────────────────────────────
    if total_trades == 0:
        return _empty_metrics(initial_capital, result.final_capital)

    # ── P&L aggregates ────────────────────────────────────────────────────
    pnls: List[float] = [t.pnl for t in trades if t.pnl is not None]
    winning = [p for p in pnls if p > 0]
    losing = [p for p in pnls if p < 0]
    flat = [p for p in pnls if p == 0]

    total_pnl = sum(pnls)
    total_pnl_pct = (total_pnl / initial_capital) * 100 if initial_capital else 0.0

    gross_profit = sum(winning) if winning else 0.0
    gross_loss = sum(losing) if losing else 0.0

    winning_trades = len(winning)
    losing_trades = len(losing)
    win_rate = (winning_trades / total_trades) * 100 if total_trades else 0.0
    loss_rate = 100.0 - win_rate

    avg_win = (gross_profit / winning_trades) if winning_trades else 0.0
    avg_loss = (gross_loss / losing_trades) if losing_trades else 0.0  # negative

    largest_win = max(winning) if winning else 0.0
    largest_loss = min(losing) if losing else 0.0  # most negative

    avg_win_loss_ratio = (avg_win / abs(avg_loss)) if avg_loss != 0 else float("inf")

    profit_factor = (gross_profit / abs(gross_loss)) if gross_loss != 0 else float("inf")

    total_commission = sum(t.commission for t in trades)
    net_pnl = total_pnl  # trades already have commission deducted in pnl

    avg_bars_held = (
        sum(t.bars_held for t in trades) / total_trades if total_trades else 0
    )

    # Expectancy: (win_rate/100 * avg_win) - (loss_rate/100 * |avg_loss|)
    expectancy = (win_rate / 100 * avg_win) - (loss_rate / 100 * abs(avg_loss))

    # ── Drawdown from equity curve ────────────────────────────────────────
    max_drawdown = 0.0
    max_drawdown_pct = 0.0
    if equity_curve:
        peak = equity_curve[0]["equity"]
        for pt in equity_curve:
            eq = pt["equity"]
            peak = max(peak, eq)
            dd = peak - eq
            dd_pct = (dd / peak * 100) if peak > 0 else 0.0
            if dd > max_drawdown:
                max_drawdown = dd
                max_drawdown_pct = dd_pct

    # ── Sharpe ratio (annualised) ─────────────────────────────────────────
    sharpe_ratio = _calculate_sharpe(equity_curve)

    # ── Calmar ratio: annualised return / max drawdown ────────────────────
    calmar_ratio = 0.0
    if equity_curve and max_drawdown > 0:
        num_days = len(equity_curve)  # approximate: 1 equity point per bar
        if num_days > 1:
            total_return = (
                equity_curve[-1]["equity"] / equity_curve[0]["equity"]
            ) - 1
            # Annualise assuming intraday bars → approximate trading days
            annualised_return = total_return * (_TRADING_DAYS_PER_YEAR / num_days)
            calmar_ratio = annualised_return / (max_drawdown_pct / 100) if max_drawdown_pct else 0.0

    return {
        "total_pnl": round(total_pnl, 2),
        "total_pnl_pct": round(total_pnl_pct, 4),
        "total_trades": total_trades,
        "winning_trades": winning_trades,
        "losing_trades": losing_trades,
        "win_rate": round(win_rate, 2),
        "avg_win": round(avg_win, 2),
        "avg_loss": round(avg_loss, 2),
        "largest_win": round(largest_win, 2),
        "largest_loss": round(largest_loss, 2),
        "avg_win_loss_ratio": round(avg_win_loss_ratio, 4),
        "max_drawdown": round(max_drawdown, 2),
        "max_drawdown_pct": round(max_drawdown_pct, 4),
        "sharpe_ratio": round(sharpe_ratio, 4),
        "profit_factor": round(profit_factor, 4),
        "avg_bars_held": round(avg_bars_held, 2),
        "total_commission": round(total_commission, 2),
        "net_pnl": round(net_pnl, 2),
        "expectancy": round(expectancy, 2),
        "calmar_ratio": round(calmar_ratio, 4),
        "initial_capital": round(initial_capital, 2),
        "final_capital": round(result.final_capital, 2),
    }


def _empty_metrics(initial_capital: float, final_capital: float) -> Dict[str, Any]:
    """Return a zeroed‑out metrics dict when there are no trades."""
    return {
        "total_pnl": 0.0,
        "total_pnl_pct": 0.0,
        "total_trades": 0,
        "winning_trades": 0,
        "losing_trades": 0,
        "win_rate": 0.0,
        "avg_win": 0.0,
        "avg_loss": 0.0,
        "largest_win": 0.0,
        "largest_loss": 0.0,
        "avg_win_loss_ratio": 0.0,
        "max_drawdown": 0.0,
        "max_drawdown_pct": 0.0,
        "sharpe_ratio": 0.0,
        "profit_factor": 0.0,
        "avg_bars_held": 0.0,
        "total_commission": 0.0,
        "net_pnl": 0.0,
        "expectancy": 0.0,
        "calmar_ratio": 0.0,
        "initial_capital": round(initial_capital, 2),
        "final_capital": round(final_capital, 2),
    }


def _calculate_sharpe(equity_curve: List[Dict]) -> float:
    """Annualised Sharpe ratio from daily equity snapshots.

    Uses daily *returns* (pct change) → std dev → multiply by √252.
    Assumes risk‑free rate = 0 for simplicity.
    """
    if len(equity_curve) < 2:
        return 0.0

    equities = [pt["equity"] for pt in equity_curve]
    daily_returns: List[float] = []
    for i in range(1, len(equities)):
        prev = equities[i - 1]
        if prev == 0:
            continue
        daily_returns.append((equities[i] - prev) / prev)

    if not daily_returns:
        return 0.0

    mean_ret = sum(daily_returns) / len(daily_returns)
    variance = sum((r - mean_ret) ** 2 for r in daily_returns) / len(daily_returns)
    std_ret = math.sqrt(variance)

    if std_ret == 0:
        return 0.0

    return (mean_ret / std_ret) * math.sqrt(_TRADING_DAYS_PER_YEAR)


# ---------------------------------------------------------------------------
# Version comparison
# ---------------------------------------------------------------------------

# Metrics where *higher is better*
_HIGHER_IS_BETTER = {
    "total_pnl", "total_pnl_pct", "win_rate", "avg_win", "avg_win_loss_ratio",
    "sharpe_ratio", "profit_factor", "net_pnl", "expectancy", "calmar_ratio",
    "final_capital", "winning_trades",
}

# Metrics where *lower is better*
_LOWER_IS_BETTER = {
    "max_drawdown", "max_drawdown_pct", "total_commission", "avg_loss",
    "largest_loss", "losing_trades",
}

# Composite score weights for determining overall winner
_COMPOSITE_WEIGHTS = {
    "sharpe_ratio": 0.40,
    "net_pnl": 0.35,
    "max_drawdown_pct": 0.25,
}


def compare_versions(
    result_a,
    result_b,
    metrics_a: Optional[Dict[str, Any]] = None,
    metrics_b: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compare two backtest results side‑by‑side.

    Parameters
    ----------
    result_a, result_b:
        :class:`BacktestResult` instances (version A and B).
    metrics_a, metrics_b:
        Pre‑computed metrics dicts.  If ``None`` they will be calculated.

    Returns
    -------
    dict
        ``{ strategy, version_a, version_b, comparison, winner }``
    """
    if metrics_a is None:
        metrics_a = calculate_metrics(result_a)
    if metrics_b is None:
        metrics_b = calculate_metrics(result_b)

    # Build per‑metric comparison
    comparable_keys = sorted(
        set(metrics_a.keys()) & set(metrics_b.keys()) - {"initial_capital", "final_capital"}
    )
    comparison: Dict[str, Dict[str, Any]] = {}
    for key in comparable_keys:
        val_a = metrics_a[key]
        val_b = metrics_b[key]
        diff = _safe_diff(val_b, val_a)

        if key in _HIGHER_IS_BETTER:
            better = "b" if val_b > val_a else ("a" if val_a > val_b else "tie")
        elif key in _LOWER_IS_BETTER:
            # For negative metrics (avg_loss, largest_loss), "lower" means
            # closer to zero (less negative) which is abs-smaller.
            if key in ("avg_loss", "largest_loss"):
                better = "b" if abs(val_b) < abs(val_a) else ("a" if abs(val_a) < abs(val_b) else "tie")
            else:
                better = "b" if val_b < val_a else ("a" if val_a < val_b else "tie")
        else:
            better = "tie"  # neutral metrics (total_trades, avg_bars_held, etc.)

        comparison[key] = {
            "a": val_a,
            "b": val_b,
            "diff": diff,
            "better": better,
        }

    # Composite winner
    winner = _composite_winner(metrics_a, metrics_b)

    return {
        "strategy": result_a.strategy_name,
        "version_a": {
            "version": result_a.strategy_version,
            "metrics": metrics_a,
        },
        "version_b": {
            "version": result_b.strategy_version,
            "metrics": metrics_b,
        },
        "comparison": comparison,
        "winner": winner,
    }


def _safe_diff(b: Any, a: Any) -> Any:
    """Return b - a, handling inf and non‑numeric gracefully."""
    try:
        if math.isinf(b) or math.isinf(a):
            return "N/A"
        return round(b - a, 4)
    except (TypeError, ValueError):
        return "N/A"


def _composite_winner(metrics_a: Dict[str, Any], metrics_b: Dict[str, Any]) -> str:
    """Determine overall winner via weighted composite score.

    Score components (normalised to [-1, +1] per metric):
      * sharpe_ratio  (40%) – higher is better
      * net_pnl       (35%) – higher is better
      * max_drawdown_pct (25%) – lower is better

    Returns ``"a"``, ``"b"``, or ``"tie"``.
    """
    score_a = 0.0
    score_b = 0.0

    for metric, weight in _COMPOSITE_WEIGHTS.items():
        val_a = metrics_a.get(metric, 0.0)
        val_b = metrics_b.get(metric, 0.0)

        # Handle inf
        try:
            if math.isinf(val_a):
                val_a = 0.0
            if math.isinf(val_b):
                val_b = 0.0
        except TypeError:
            continue

        if metric in _LOWER_IS_BETTER:
            # Lower is better → flip: the one with lower value gets +1
            if val_a < val_b:
                score_a += weight
            elif val_b < val_a:
                score_b += weight
            # else tie: no score added
        else:
            # Higher is better
            if val_a > val_b:
                score_a += weight
            elif val_b > val_a:
                score_b += weight

    if score_a > score_b:
        return "a"
    elif score_b > score_a:
        return "b"
    return "tie"


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def format_metrics_table(metrics: Dict[str, Any]) -> str:
    """Format metrics as a human‑readable table string for console output.

    Example::

        ┌──────────────────────────┬──────────────┐
        │ Metric                   │        Value │
        ├──────────────────────────┼──────────────┤
        │ Total P&L                │    ₹1,234.56 │
        │ ...                      │          ... │
        └──────────────────────────┴──────────────┘
    """
    _LABELS: List[tuple] = [
        ("total_pnl",           "Total P&L",              "₹{:,.2f}"),
        ("total_pnl_pct",       "Total P&L %",            "{:.2f}%"),
        ("net_pnl",             "Net P&L (after comm.)",  "₹{:,.2f}"),
        ("total_trades",        "Total Trades",           "{}"),
        ("winning_trades",      "Winning Trades",         "{}"),
        ("losing_trades",       "Losing Trades",          "{}"),
        ("win_rate",            "Win Rate",               "{:.2f}%"),
        ("avg_win",             "Avg Win",                "₹{:,.2f}"),
        ("avg_loss",            "Avg Loss",               "₹{:,.2f}"),
        ("largest_win",         "Largest Win",            "₹{:,.2f}"),
        ("largest_loss",        "Largest Loss",           "₹{:,.2f}"),
        ("avg_win_loss_ratio",  "Avg Win/Loss Ratio",     "{:.2f}"),
        ("profit_factor",       "Profit Factor",          "{:.2f}"),
        ("expectancy",          "Expectancy",             "₹{:,.2f}"),
        ("max_drawdown",        "Max Drawdown",           "₹{:,.2f}"),
        ("max_drawdown_pct",    "Max Drawdown %",         "{:.2f}%"),
        ("sharpe_ratio",        "Sharpe Ratio",           "{:.4f}"),
        ("calmar_ratio",        "Calmar Ratio",           "{:.4f}"),
        ("avg_bars_held",       "Avg Bars Held",          "{:.1f}"),
        ("total_commission",    "Total Commission",       "₹{:,.2f}"),
        ("initial_capital",     "Initial Capital",        "₹{:,.2f}"),
        ("final_capital",       "Final Capital",          "₹{:,.2f}"),
    ]

    label_width = 26
    value_width = 14

    lines: List[str] = []
    top    = f"┌{'─' * (label_width + 2)}┬{'─' * (value_width + 2)}┐"
    header = f"│ {'Metric':<{label_width}} │ {'Value':>{value_width}} │"
    sep    = f"├{'─' * (label_width + 2)}┼{'─' * (value_width + 2)}┤"
    bottom = f"└{'─' * (label_width + 2)}┴{'─' * (value_width + 2)}┘"

    lines.append(top)
    lines.append(header)
    lines.append(sep)

    for key, label, fmt in _LABELS:
        val = metrics.get(key, "N/A")
        try:
            if isinstance(val, float) and math.isinf(val):
                formatted = "∞"
            else:
                formatted = fmt.format(val)
        except (ValueError, TypeError):
            formatted = str(val)
        lines.append(f"│ {label:<{label_width}} │ {formatted:>{value_width}} │")

    lines.append(bottom)
    return "\n".join(lines)


def format_comparison_table(comparison: Dict[str, Any]) -> str:
    """Format a version comparison as a side‑by‑side table string.

    Parameters
    ----------
    comparison:
        The dict returned by :func:`compare_versions`.
    """
    ver_a = comparison["version_a"]["version"]
    ver_b = comparison["version_b"]["version"]
    winner = comparison["winner"]
    comp = comparison["comparison"]

    _DISPLAY_ORDER: List[tuple] = [
        ("total_pnl",           "Total P&L"),
        ("total_pnl_pct",       "Total P&L %"),
        ("net_pnl",             "Net P&L"),
        ("total_trades",        "Total Trades"),
        ("win_rate",            "Win Rate"),
        ("sharpe_ratio",        "Sharpe Ratio"),
        ("profit_factor",       "Profit Factor"),
        ("max_drawdown",        "Max Drawdown"),
        ("max_drawdown_pct",    "Max Drawdown %"),
        ("expectancy",          "Expectancy"),
        ("calmar_ratio",        "Calmar Ratio"),
        ("avg_win",             "Avg Win"),
        ("avg_loss",            "Avg Loss"),
        ("avg_win_loss_ratio",  "Win/Loss Ratio"),
        ("avg_bars_held",       "Avg Bars Held"),
        ("total_commission",    "Total Commission"),
    ]

    m_w = 20  # metric column width
    v_w = 14  # value column width
    d_w = 12  # diff column width
    b_w = 6   # better column width

    hdr_a = f"v{ver_a}"
    hdr_b = f"v{ver_b}"

    lines: List[str] = []

    # Title
    lines.append(f"  Strategy: {comparison['strategy']}")
    lines.append(f"  Winner:   version {'A (' + ver_a + ')' if winner == 'a' else ('B (' + ver_b + ')' if winner == 'b' else 'TIE')}")
    lines.append("")

    top    = f"┌{'─' * (m_w + 2)}┬{'─' * (v_w + 2)}┬{'─' * (v_w + 2)}┬{'─' * (d_w + 2)}┬{'─' * (b_w + 2)}┐"
    header = (
        f"│ {'Metric':<{m_w}} "
        f"│ {hdr_a:>{v_w}} "
        f"│ {hdr_b:>{v_w}} "
        f"│ {'Diff':>{d_w}} "
        f"│ {'Best':<{b_w}} │"
    )
    sep    = f"├{'─' * (m_w + 2)}┼{'─' * (v_w + 2)}┼{'─' * (v_w + 2)}┼{'─' * (d_w + 2)}┼{'─' * (b_w + 2)}┤"
    bottom = f"└{'─' * (m_w + 2)}┴{'─' * (v_w + 2)}┴{'─' * (v_w + 2)}┴{'─' * (d_w + 2)}┴{'─' * (b_w + 2)}┘"

    lines.append(top)
    lines.append(header)
    lines.append(sep)

    for key, label in _DISPLAY_ORDER:
        if key not in comp:
            continue
        entry = comp[key]
        val_a_str = _fmt_val(entry["a"])
        val_b_str = _fmt_val(entry["b"])
        diff_str = _fmt_val(entry["diff"])
        better = entry["better"].upper() if entry["better"] != "tie" else "—"
        lines.append(
            f"│ {label:<{m_w}} "
            f"│ {val_a_str:>{v_w}} "
            f"│ {val_b_str:>{v_w}} "
            f"│ {diff_str:>{d_w}} "
            f"│ {better:<{b_w}} │"
        )

    lines.append(bottom)
    return "\n".join(lines)


def _fmt_val(v: Any) -> str:
    """Format a single metric value for table display."""
    if v is None or v == "N/A":
        return "N/A"
    if isinstance(v, float):
        if math.isinf(v):
            return "∞"
        if abs(v) >= 1000:
            return f"{v:,.2f}"
        return f"{v:.4f}"
    return str(v)
