"""Backtest engine – runs a Strategy against historical OHLCV data."""

from __future__ import annotations

import json
import logging
import sys
from dataclasses import dataclass, field, asdict
from datetime import datetime, time
from pathlib import Path
from typing import List, Dict, Any, Optional

import pandas as pd

# ---------------------------------------------------------------------------
# Ensure project root is importable
# ---------------------------------------------------------------------------
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import (
    DEFAULT_INITIAL_CAPITAL,
    DEFAULT_COMMISSION_PCT,
    DEFAULT_SLIPPAGE_PCT,
    MARKET_OPEN_HOUR,
    MARKET_OPEN_MINUTE,
    MARKET_CLOSE_HOUR,
    MARKET_CLOSE_MINUTE,
    BACKTESTS_DIR,
)

logger = logging.getLogger(__name__)

# IST squareoff time: 15:15 (15‑minute buffer before 15:30 close)
_SQUAREOFF_TIME = time(15, 15)


# ── Data classes ──────────────────────────────────────────────────────────────


@dataclass
class Trade:
    """Record of a single completed (or force‑closed) trade."""

    entry_time: datetime
    exit_time: Optional[datetime]
    symbol: str
    action: str  # "BUY" or "SELL" (entry side)
    quantity: int
    entry_price: float
    exit_price: Optional[float]
    pnl: Optional[float]
    pnl_pct: Optional[float]
    commission: float
    slippage: float
    reason_entry: str
    reason_exit: str
    bars_held: int


@dataclass
class BacktestResult:
    """Complete result of a backtest run."""

    strategy_name: str
    strategy_version: str
    strategy_params: Dict[str, Any]
    symbol: str
    exchange: str
    interval: str
    start_date: str
    end_date: str
    initial_capital: float
    final_capital: float
    trades: List[Trade]
    equity_curve: List[Dict]  # [{timestamp, equity, drawdown}]
    run_timestamp: str

    def to_dict(self) -> dict:
        """Serialize to dict for JSON storage."""
        d = asdict(self)
        for t in d["trades"]:
            t["entry_time"] = str(t["entry_time"])
            t["exit_time"] = str(t["exit_time"]) if t["exit_time"] else None
        for pt in d["equity_curve"]:
            pt["timestamp"] = str(pt["timestamp"])
        return d


# ── Engine ────────────────────────────────────────────────────────────────────


class BacktestEngine:
    """Runs a strategy against historical data bar‑by‑bar.

    Features
    --------
    * Processes OHLCV bars sequentially.
    * Tracks position state (long / short / flat).
    * Applies commission and slippage on every fill.
    * Records all trades and an equity curve.
    * Respects IST market hours for intraday strategies.
    * Auto‑squareoff at 15:15 IST for intraday (MIS) mode.
    """

    def __init__(
        self,
        initial_capital: float = DEFAULT_INITIAL_CAPITAL,
        commission_pct: float = DEFAULT_COMMISSION_PCT,
        slippage_pct: float = DEFAULT_SLIPPAGE_PCT,
        intraday: bool = True,
    ) -> None:
        self.initial_capital = initial_capital
        self.commission_pct = commission_pct
        self.slippage_pct = slippage_pct
        self.intraday = intraday

    # ── Public API ────────────────────────────────────────────────────────

    def run(
        self,
        strategy,
        data: pd.DataFrame,
        symbol: str = "",
        exchange: str = "",
        interval: str = "",
    ) -> BacktestResult:
        """Execute a full backtest.

        Parameters
        ----------
        strategy:
            An instance of :class:`strategies.base.Strategy`.
        data:
            DataFrame with columns ``[timestamp, open, high, low, close, volume, oi]``.
            ``timestamp`` must be ``datetime`` or convertible via ``pd.to_datetime``.
        symbol:
            Instrument symbol for record‑keeping.
        exchange:
            Exchange name for record‑keeping.
        interval:
            Bar interval string (e.g. ``"5m"``, ``"15m"``).

        Returns
        -------
        BacktestResult
        """
        # ── 0. Validate input ─────────────────────────────────────────────
        required_cols = {"timestamp", "open", "high", "low", "close", "volume"}
        missing = required_cols - set(data.columns)
        if missing:
            raise ValueError(f"Data is missing required columns: {missing}")

        data = data.copy().reset_index(drop=True)
        data["timestamp"] = pd.to_datetime(data["timestamp"])
        if "oi" not in data.columns:
            data["oi"] = 0

        if data.empty:
            raise ValueError("Data DataFrame is empty – nothing to backtest.")

        # ── 1. State initialisation ───────────────────────────────────────
        capital: float = self.initial_capital
        position: int = 0  # +ve = long, -ve = short, 0 = flat
        entry_price: float = 0.0
        entry_time: Optional[datetime] = None
        entry_reason: str = ""
        entry_bar_idx: int = 0
        entry_quantity: int = 0

        realized_pnl: float = 0.0
        trade_count: int = 0
        trades: List[Trade] = []
        equity_curve: List[Dict] = []
        peak_equity: float = self.initial_capital

        # ── Helper: close current position ────────────────────────────────
        def _close_position(
            exit_price_raw: float,
            exit_ts: datetime,
            reason_exit: str,
            bar_index: int,
        ) -> None:
            nonlocal capital, position, entry_price, entry_time
            nonlocal entry_reason, entry_bar_idx, entry_quantity
            nonlocal realized_pnl, trade_count

            close_action = "SELL" if position > 0 else "BUY"
            qty = abs(position)
            exec_price = self._apply_slippage(exit_price_raw, close_action)
            commission = self._calculate_commission(exec_price, qty)

            # P&L
            if position > 0:
                pnl = (exec_price - entry_price) * qty
            else:
                pnl = (entry_price - exec_price) * qty
            pnl -= commission  # net of exit commission
            pnl_pct = (pnl / (entry_price * qty)) * 100 if entry_price else 0.0

            # Slippage component
            if close_action == "BUY":
                slippage_amount = (exec_price - exit_price_raw) * qty
            else:
                slippage_amount = (exit_price_raw - exec_price) * qty

            capital += pnl + (entry_price * qty)  # return invested capital + pnl
            realized_pnl += pnl
            trade_count += 1

            trade = Trade(
                entry_time=entry_time,  # type: ignore[arg-type]
                exit_time=exit_ts,
                symbol=symbol,
                action="BUY" if position > 0 else "SELL",
                quantity=qty,
                entry_price=entry_price,
                exit_price=exec_price,
                pnl=round(pnl, 2),
                pnl_pct=round(pnl_pct, 4),
                commission=round(commission, 2),
                slippage=round(abs(slippage_amount), 2),
                reason_entry=entry_reason,
                reason_exit=reason_exit,
                bars_held=bar_index - entry_bar_idx,
            )
            trades.append(trade)
            logger.debug(
                "Closed %s %d @ %.2f | PnL=%.2f (%.2f%%)",
                trade.action, qty, exec_price, pnl, pnl_pct,
            )

            # Reset position state
            position = 0
            entry_price = 0.0
            entry_time = None
            entry_reason = ""
            entry_bar_idx = 0
            entry_quantity = 0

        # ── Helper: open a new position ───────────────────────────────────
        def _open_position(
            action: str,
            price_raw: float,
            qty: int,
            ts: datetime,
            reason: str,
            bar_index: int,
        ) -> None:
            nonlocal capital, position, entry_price, entry_time
            nonlocal entry_reason, entry_bar_idx, entry_quantity

            exec_price = self._apply_slippage(price_raw, action)
            commission = self._calculate_commission(exec_price, qty)

            capital -= (exec_price * qty) + commission  # invest capital
            position = qty if action == "BUY" else -qty
            entry_price = exec_price
            entry_time = ts
            entry_reason = reason
            entry_bar_idx = bar_index
            entry_quantity = qty

            logger.debug(
                "Opened %s %d @ %.2f | Commission=%.2f",
                action, qty, exec_price, commission,
            )

        # ── 2. Strategy init ──────────────────────────────────────────────
        init_context: Dict[str, Any] = {
            "capital": self.initial_capital,
            "symbol": symbol,
            "exchange": exchange,
            "interval": interval,
            "data": data,
        }
        strategy.on_init(init_context)

        # ── 3. Main bar loop ──────────────────────────────────────────────
        num_bars = len(data)
        for i in range(num_bars):
            row = data.iloc[i]
            bar_ts: datetime = row["timestamp"].to_pydatetime()  # type: ignore[union-attr]
            bar: Dict[str, Any] = {
                "timestamp": bar_ts,
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
                "oi": float(row.get("oi", 0)),
            }

            # Unrealised P&L before processing
            if position > 0:
                unrealized_pnl = (bar["close"] - entry_price) * abs(position)
            elif position < 0:
                unrealized_pnl = (entry_price - bar["close"]) * abs(position)
            else:
                unrealized_pnl = 0.0

            # Build context for strategy
            context: Dict[str, Any] = {
                "capital": capital,
                "position": position,
                "entry_price": entry_price,
                "unrealized_pnl": unrealized_pnl,
                "realized_pnl": realized_pnl,
                "trade_count": trade_count,
                "bars_processed": i,
                "current_bar_index": i,
                "data": data,
            }

            # ── 3c. Intraday auto‑squareoff at 15:15 IST ─────────────────
            if self.intraday and position != 0:
                bar_time = bar_ts.time()
                if bar_time >= _SQUAREOFF_TIME:
                    _close_position(
                        exit_price_raw=bar["close"],
                        exit_ts=bar_ts,
                        reason_exit="auto_squareoff_1515",
                        bar_index=i,
                    )
                    # Recalculate unrealised after squareoff
                    unrealized_pnl = 0.0

            # ── 3d. Strategy signal ───────────────────────────────────────
            signal = strategy.on_bar(bar, context)

            if signal is not None and signal.action not in ("HOLD",):
                qty = signal.quantity if signal.quantity > 0 else 1
                reason = signal.reason or signal.action

                if signal.action == "CLOSE" and position != 0:
                    # CLOSE: just close the current position, don't open a new one
                    _close_position(
                        exit_price_raw=bar["close"],
                        exit_ts=bar_ts,
                        reason_exit=reason,
                        bar_index=i,
                    )

                elif signal.action == "BUY" and position <= 0:
                    # Close short first, if any
                    if position < 0:
                        _close_position(
                            exit_price_raw=bar["close"],
                            exit_ts=bar_ts,
                            reason_exit=f"reverse_to_long: {reason}",
                            bar_index=i,
                        )
                    # Open long
                    _open_position("BUY", bar["close"], qty, bar_ts, reason, i)

                elif signal.action == "SELL" and position >= 0:
                    # Close long first, if any
                    if position > 0:
                        _close_position(
                            exit_price_raw=bar["close"],
                            exit_ts=bar_ts,
                            reason_exit=f"reverse_to_short: {reason}",
                            bar_index=i,
                        )
                    # Open short
                    _open_position("SELL", bar["close"], qty, bar_ts, reason, i)

            # ── 3f. Recalculate unrealised P&L after signal processing ────
            if position > 0:
                unrealized_pnl = (bar["close"] - entry_price) * abs(position)
            elif position < 0:
                unrealized_pnl = (entry_price - bar["close"]) * abs(position)
            else:
                unrealized_pnl = 0.0

            # ── 3g. Equity curve ──────────────────────────────────────────
            equity = capital + (entry_price * abs(position)) + unrealized_pnl
            peak_equity = max(peak_equity, equity)
            drawdown = peak_equity - equity
            drawdown_pct = (drawdown / peak_equity * 100) if peak_equity > 0 else 0.0

            equity_curve.append({
                "timestamp": bar_ts,
                "equity": round(equity, 2),
                "drawdown": round(drawdown, 2),
                "drawdown_pct": round(drawdown_pct, 4),
            })

        # ── 4. Force‑close open position at end ──────────────────────────
        if position != 0:
            last_row = data.iloc[-1]
            last_ts = last_row["timestamp"].to_pydatetime()
            _close_position(
                exit_price_raw=float(last_row["close"]),
                exit_ts=last_ts,
                reason_exit="end_of_data",
                bar_index=num_bars - 1,
            )

        # ── 5. Strategy exit hook ─────────────────────────────────────────
        exit_context: Dict[str, Any] = {
            "capital": capital,
            "position": position,
            "entry_price": entry_price,
            "unrealized_pnl": 0.0,
            "realized_pnl": realized_pnl,
            "trade_count": trade_count,
            "bars_processed": num_bars,
            "current_bar_index": num_bars - 1,
            "data": data,
        }
        strategy.on_exit(exit_context)

        # ── 6. Build result ───────────────────────────────────────────────
        final_capital = capital  # all positions closed, so equity == capital
        run_ts = datetime.now().isoformat()

        result = BacktestResult(
            strategy_name=strategy.name,
            strategy_version=strategy.version,
            strategy_params=strategy.get_params(),
            symbol=symbol,
            exchange=exchange,
            interval=interval,
            start_date=str(data.iloc[0]["timestamp"]),
            end_date=str(data.iloc[-1]["timestamp"]),
            initial_capital=self.initial_capital,
            final_capital=round(final_capital, 2),
            trades=trades,
            equity_curve=equity_curve,
            run_timestamp=run_ts,
        )

        logger.info(
            "Backtest complete: %s v%s | %d trades | PnL=%.2f | Final=%.2f",
            strategy.name, strategy.version, len(trades),
            realized_pnl, final_capital,
        )
        return result

    # ── Execution helpers ─────────────────────────────────────────────────

    def _apply_slippage(self, price: float, action: str) -> float:
        """Apply slippage to execution price.

        BUY gets a worse (higher) price; SELL gets a worse (lower) price.
        """
        if action == "BUY":
            return price * (1 + self.slippage_pct / 100)
        return price * (1 - self.slippage_pct / 100)

    def _calculate_commission(self, price: float, quantity: int) -> float:
        """Calculate commission for a single fill."""
        return price * quantity * self.commission_pct / 100

    # ── Persistence ───────────────────────────────────────────────────────

    def save_result(self, result: BacktestResult, store=None) -> Path:
        """Save backtest result to disk as JSON.

        File layout::

            BACKTESTS_DIR / {strategy_name} / {version}_{symbol}_{timestamp}.json

        Parameters
        ----------
        result:
            The :class:`BacktestResult` to persist.
        store:
            Unused – reserved for future pluggable storage backends.

        Returns
        -------
        Path to the saved JSON file.
        """
        safe_ts = result.run_timestamp.replace(":", "-").replace(".", "-")
        safe_symbol = (result.symbol or "UNKNOWN").replace(":", "_")
        dir_path = BACKTESTS_DIR / result.strategy_name
        dir_path.mkdir(parents=True, exist_ok=True)

        filename = f"{result.strategy_version}_{safe_symbol}_{safe_ts}.json"
        file_path = dir_path / filename

        with open(file_path, "w", encoding="utf-8") as fh:
            json.dump(result.to_dict(), fh, indent=2, default=str)

        logger.info("Saved backtest result → %s", file_path)
        return file_path
