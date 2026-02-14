"""
Portfolio Manager — Persistent Position Tracker
=================================================
Tracks all open and closed positions across days.

Day 1: You enter TATAELXSI from your watchlist.
Day 2: You find 10 new stocks, enter POLYCAB.
Day 3: Portfolio manager monitors BOTH:
    - TATAELXSI (checking 20 DMA trail, extension sell, SL)
    - POLYCAB (checking same-day adverse, then trailing)

Persistence: JSON file on disk, survives restarts.

Usage:
    from portfolio.manager import PortfolioManager

    pm = PortfolioManager()
    pm.add_position("TATAELXSI", "NSE", 6550, 6480, 38, "ORB+RVOL")
    pm.check_all_exits()  # Fetches live data, checks exit conditions
    pm.summary()
"""

import json
import math
import sys
from pathlib import Path
from dataclasses import dataclass, field, asdict
from datetime import datetime, date, timedelta
from typing import Dict, Any, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import DATA_STORE_DIR
from strategies.indicators import sma, ema


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

PORTFOLIO_DIR = DATA_STORE_DIR / "portfolio"
PORTFOLIO_DIR.mkdir(parents=True, exist_ok=True)
PORTFOLIO_FILE = PORTFOLIO_DIR / "positions.json"
TRADE_LOG_FILE = PORTFOLIO_DIR / "trade_log.json"

DEFAULT_PORTFOLIO_VALUE = 1_000_000  # ₹10L
RISK_PER_TRADE_PCT = 0.25
MAX_SL_PCT = 4.0
TRAIL_DMA_PERIOD = 20
EXTENSION_SELL_PCT = 20.0
SAME_DAY_ADVERSE_PCT = 1.5


# ═══════════════════════════════════════════════════════════════════════════════
# POSITION DATA STRUCTURE
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class Position:
    """A single tracked position."""
    # Identity
    symbol: str
    exchange: str = "NSE"
    position_id: str = ""  # auto-generated

    # Entry
    entry_price: float = 0.0
    entry_date: str = ""           # YYYY-MM-DD
    entry_time: str = ""           # HH:MM:SS
    entry_reason: str = ""
    quantity: int = 0
    sl_price: float = 0.0         # Current stop loss
    original_sl: float = 0.0      # Initial SL (never changes)

    # State
    status: str = "open"          # open, closed, partial
    sold_half: bool = False       # Whether 50% was sold at extension

    # Tracking
    highest_since_entry: float = 0.0
    current_price: float = 0.0
    current_pnl: float = 0.0
    current_pnl_pct: float = 0.0
    last_checked: str = ""        # ISO timestamp of last check
    days_held: int = 0

    # Exit
    exit_price: float = 0.0
    exit_date: str = ""
    exit_reason: str = ""
    realized_pnl: float = 0.0

    def __post_init__(self):
        if not self.position_id:
            self.position_id = f"{self.symbol}_{self.entry_date}_{id(self) % 10000:04d}"
        if not self.entry_date:
            self.entry_date = datetime.now().strftime("%Y-%m-%d")
        if not self.entry_time:
            self.entry_time = datetime.now().strftime("%H:%M:%S")
        if self.highest_since_entry == 0:
            self.highest_since_entry = self.entry_price
        if self.original_sl == 0:
            self.original_sl = self.sl_price


@dataclass
class ExitSignal:
    """Signal from exit check."""
    should_exit: bool = False
    reason: str = ""
    exit_type: str = ""        # sl, same_day_adverse, trail_20dma, extension_sell
    quantity_pct: float = 100  # % of position to close (100 = full, 50 = half)
    current_price: float = 0.0
    dma_20: float = 0.0
    extension_pct: float = 0.0


# ═══════════════════════════════════════════════════════════════════════════════
# PORTFOLIO MANAGER
# ═══════════════════════════════════════════════════════════════════════════════

class PortfolioManager:
    """Manages all positions with persistent JSON storage.

    Typical daily workflow:
        pm = PortfolioManager()
        pm.load()

        # Check exits on all open positions
        exits = pm.check_all_exits()

        # Add new entries from today's scan
        pm.add_position("TATAELXSI", "NSE", 6550, 6480, 38, "ORB+RVOL")

        # Save state
        pm.save()
        pm.summary()
    """

    def __init__(self, portfolio_value: float = DEFAULT_PORTFOLIO_VALUE):
        self.portfolio_value = portfolio_value
        self.positions: List[Position] = []
        self.closed_positions: List[Position] = []
        self.trade_log: List[Dict] = []
        self._loaded = False

    # ── Persistence ───────────────────────────────────────────────────────

    def load(self) -> "PortfolioManager":
        """Load positions from disk."""
        if PORTFOLIO_FILE.exists():
            with open(PORTFOLIO_FILE, "r") as f:
                data = json.load(f)

            self.portfolio_value = data.get("portfolio_value", self.portfolio_value)
            self.positions = [Position(**p) for p in data.get("open_positions", [])]
            self.closed_positions = [Position(**p) for p in data.get("closed_positions", [])]

        if TRADE_LOG_FILE.exists():
            with open(TRADE_LOG_FILE, "r") as f:
                self.trade_log = json.load(f)

        self._loaded = True
        return self

    def save(self) -> None:
        """Persist positions to disk."""
        data = {
            "portfolio_value": self.portfolio_value,
            "last_saved": datetime.now().isoformat(),
            "open_positions": [asdict(p) for p in self.positions],
            "closed_positions": [asdict(p) for p in self.closed_positions[-100:]],  # Keep last 100
        }
        with open(PORTFOLIO_FILE, "w") as f:
            json.dump(data, f, indent=2, default=str)

        with open(TRADE_LOG_FILE, "w") as f:
            json.dump(self.trade_log[-500:], f, indent=2, default=str)  # Keep last 500

    # ── Position Management ───────────────────────────────────────────────

    def add_position(
        self,
        symbol: str,
        exchange: str,
        entry_price: float,
        sl_price: float,
        quantity: int,
        reason: str = "",
        entry_date: str = "",
        entry_time: str = "",
    ) -> Position:
        """Add a new open position."""
        pos = Position(
            symbol=symbol,
            exchange=exchange,
            entry_price=entry_price,
            sl_price=sl_price,
            original_sl=sl_price,
            quantity=quantity,
            entry_reason=reason,
            entry_date=entry_date or datetime.now().strftime("%Y-%m-%d"),
            entry_time=entry_time or datetime.now().strftime("%H:%M:%S"),
            status="open",
            highest_since_entry=entry_price,
            current_price=entry_price,
        )
        pos.position_id = f"{symbol}_{pos.entry_date}_{len(self.positions):04d}"
        self.positions.append(pos)

        self._log_event("ENTRY", pos, {
            "entry_price": entry_price,
            "sl_price": sl_price,
            "quantity": quantity,
            "reason": reason,
        })

        return pos

    def close_position(
        self,
        position_id: str,
        exit_price: float,
        reason: str = "",
        quantity_pct: float = 100,
    ) -> Optional[Position]:
        """Close a position (full or partial)."""
        pos = self._find_position(position_id)
        if not pos:
            return None

        if quantity_pct >= 100:
            # Full close
            pos.status = "closed"
            pos.exit_price = exit_price
            pos.exit_date = datetime.now().strftime("%Y-%m-%d")
            pos.exit_reason = reason
            pos.realized_pnl = (exit_price - pos.entry_price) * pos.quantity

            self._log_event("EXIT", pos, {
                "exit_price": exit_price,
                "reason": reason,
                "pnl": pos.realized_pnl,
                "pnl_pct": (exit_price - pos.entry_price) / pos.entry_price * 100,
            })

            self.closed_positions.append(pos)
            self.positions = [p for p in self.positions if p.position_id != position_id]
        else:
            # Partial close (sell half)
            sell_qty = max(1, int(pos.quantity * quantity_pct / 100))
            partial_pnl = (exit_price - pos.entry_price) * sell_qty
            pos.quantity -= sell_qty
            pos.sold_half = True

            self._log_event("PARTIAL_EXIT", pos, {
                "exit_price": exit_price,
                "reason": reason,
                "qty_sold": sell_qty,
                "qty_remaining": pos.quantity,
                "partial_pnl": partial_pnl,
            })

        return pos

    def _find_position(self, position_id: str) -> Optional[Position]:
        """Find open position by ID."""
        for p in self.positions:
            if p.position_id == position_id:
                return p
        return None

    def get_open_positions(self) -> List[Position]:
        """Get all open positions."""
        return [p for p in self.positions if p.status == "open"]

    def get_position_by_symbol(self, symbol: str) -> Optional[Position]:
        """Find open position by symbol."""
        for p in self.positions:
            if p.symbol == symbol and p.status == "open":
                return p
        return None

    # ── Exit Checking ─────────────────────────────────────────────────────

    def check_exit(self, pos: Position, current_price: float,
                   daily_closes: Optional[List[float]] = None) -> ExitSignal:
        """Check all exit conditions for a single position.

        Args:
            pos: The position to check
            current_price: Latest price
            daily_closes: List of daily close prices for computing 20 DMA.
                          If None, only SL and same-day adverse are checked.

        Returns:
            ExitSignal with should_exit=True if any condition triggers.
        """
        signal = ExitSignal(current_price=current_price)

        if pos.status != "open":
            return signal

        # Update tracking
        pos.current_price = current_price
        pos.highest_since_entry = max(pos.highest_since_entry, current_price)
        pos.current_pnl = (current_price - pos.entry_price) * pos.quantity
        pos.current_pnl_pct = (current_price - pos.entry_price) / pos.entry_price * 100
        pos.last_checked = datetime.now().isoformat()

        # Days held
        try:
            entry_dt = datetime.strptime(pos.entry_date, "%Y-%m-%d")
            pos.days_held = (datetime.now() - entry_dt).days
        except (ValueError, TypeError):
            pass

        # ── 1. HARD STOP LOSS ────────────────────────────────────────────
        if current_price <= pos.sl_price:
            signal.should_exit = True
            signal.reason = f"STOP LOSS hit at ₹{pos.sl_price:.2f}"
            signal.exit_type = "sl"
            signal.quantity_pct = 100
            return signal

        # ── 2. SAME-DAY ADVERSE (only on entry day) ─────────────────────
        today = datetime.now().strftime("%Y-%m-%d")
        if pos.entry_date == today:
            drop_pct = (pos.entry_price - current_price) / pos.entry_price * 100
            if drop_pct >= SAME_DAY_ADVERSE_PCT:
                signal.should_exit = True
                signal.reason = (f"SAME DAY ADVERSE: down {drop_pct:.1f}% "
                                 f"from entry ₹{pos.entry_price:.2f}")
                signal.exit_type = "same_day_adverse"
                signal.quantity_pct = 100
                return signal

        # ── 3. TRAILING with 20 DMA (after Day 1) ───────────────────────
        if daily_closes and len(daily_closes) >= TRAIL_DMA_PERIOD:
            dma_20 = sum(daily_closes[-TRAIL_DMA_PERIOD:]) / TRAIL_DMA_PERIOD
            signal.dma_20 = dma_20

            if dma_20 > 0:
                extension_pct = (current_price - dma_20) / dma_20 * 100
                signal.extension_pct = extension_pct

                # 3a. Extension sell: >20% above 20 DMA → close 50%
                if (extension_pct >= EXTENSION_SELL_PCT
                        and not pos.sold_half
                        and pos.days_held > 0):
                    signal.should_exit = True
                    signal.reason = (f"EXTENSION SELL: {extension_pct:.1f}% above "
                                     f"20DMA ₹{dma_20:.2f} → sell 50%")
                    signal.exit_type = "extension_sell"
                    signal.quantity_pct = 50
                    return signal

                # 3b. Close below 20 DMA → close full
                if current_price < dma_20 and pos.days_held > 0:
                    signal.should_exit = True
                    signal.reason = (f"TRAIL 20DMA: close ₹{current_price:.2f} < "
                                     f"20DMA ₹{dma_20:.2f}")
                    signal.exit_type = "trail_20dma"
                    signal.quantity_pct = 100
                    return signal

        return signal

    def check_all_exits(self, price_data: Optional[Dict[str, Dict]] = None
                        ) -> List[Dict]:
        """Check exits for ALL open positions.

        Args:
            price_data: Dict of {symbol: {"price": float, "daily_closes": [...]}}
                        If None, you must call update_prices() first.

        Returns:
            List of exit signal dicts for positions that should be exited.
        """
        exits = []
        for pos in self.get_open_positions():
            if price_data and pos.symbol in price_data:
                data = price_data[pos.symbol]
                signal = self.check_exit(
                    pos,
                    data.get("price", pos.current_price),
                    data.get("daily_closes"),
                )
            else:
                signal = self.check_exit(pos, pos.current_price)

            if signal.should_exit:
                exits.append({
                    "position_id": pos.position_id,
                    "symbol": pos.symbol,
                    "signal": signal,
                    "entry_price": pos.entry_price,
                    "current_price": signal.current_price,
                    "quantity": pos.quantity,
                    "pnl": (signal.current_price - pos.entry_price) * pos.quantity,
                    "days_held": pos.days_held,
                })

        return exits

    # ── Position Sizing ───────────────────────────────────────────────────

    def calculate_position_size(self, entry_price: float,
                                sl_price: float) -> Dict[str, Any]:
        """Calculate position size based on 0.25% risk rule.

        Returns dict with quantity, risk_amount, sl_distance, etc.
        """
        if entry_price <= 0 or sl_price >= entry_price:
            return {"quantity": 0, "error": "Invalid prices"}

        risk_amount = self.portfolio_value * (RISK_PER_TRADE_PCT / 100)
        sl_distance = entry_price - sl_price
        sl_pct = sl_distance / entry_price * 100

        # Cap SL at max
        if sl_pct > MAX_SL_PCT:
            sl_price = entry_price * (1 - MAX_SL_PCT / 100)
            sl_distance = entry_price - sl_price
            sl_pct = MAX_SL_PCT

        quantity = math.floor(risk_amount / sl_distance) if sl_distance > 0 else 0

        # Ensure affordable
        max_position_value = self.portfolio_value * 0.30  # Max 30% in one stock
        max_qty = math.floor(max_position_value / entry_price)
        quantity = min(quantity, max_qty)

        return {
            "quantity": quantity,
            "risk_amount": round(risk_amount, 2),
            "sl_price": round(sl_price, 2),
            "sl_pct": round(sl_pct, 2),
            "sl_distance": round(sl_distance, 2),
            "position_value": round(entry_price * quantity, 2),
            "position_pct": round(entry_price * quantity / self.portfolio_value * 100, 2),
        }

    # ── Reporting ─────────────────────────────────────────────────────────

    def summary(self) -> str:
        """Generate a formatted portfolio summary."""
        open_pos = self.get_open_positions()
        lines = []
        lines.append("")
        lines.append("=" * 80)
        lines.append("  PORTFOLIO SUMMARY")
        lines.append(f"  Portfolio Value: ₹{self.portfolio_value:,.2f}")
        lines.append(f"  Open Positions: {len(open_pos)}")
        lines.append("=" * 80)

        if not open_pos:
            lines.append("  No open positions.")
        else:
            total_pnl = 0
            total_risk = 0
            lines.append("")
            lines.append(f"  {'Symbol':<12} {'Entry':>8} {'Current':>8} {'SL':>8} "
                         f"{'P&L':>10} {'P&L%':>7} {'Qty':>5} {'Days':>4} {'Status':<10}")
            lines.append(f"  {'─' * 78}")

            for pos in open_pos:
                pnl = (pos.current_price - pos.entry_price) * pos.quantity
                pnl_pct = (pos.current_price - pos.entry_price) / pos.entry_price * 100 if pos.entry_price > 0 else 0
                total_pnl += pnl
                risk = (pos.entry_price - pos.sl_price) * pos.quantity
                total_risk += risk
                status = "HALF-SOLD" if pos.sold_half else "OPEN"

                pnl_str = f"₹{pnl:>+,.0f}"
                lines.append(
                    f"  {pos.symbol:<12} ₹{pos.entry_price:>7,.0f} ₹{pos.current_price:>7,.0f} "
                    f"₹{pos.sl_price:>7,.0f} {pnl_str:>10} {pnl_pct:>+6.1f}% "
                    f"{pos.quantity:>5} {pos.days_held:>4}d {status:<10}"
                )

            lines.append(f"  {'─' * 78}")
            lines.append(f"  Total Unrealized P&L: ₹{total_pnl:,.2f}")
            lines.append(f"  Total Open Risk:      ₹{total_risk:,.2f} "
                         f"({total_risk/self.portfolio_value*100:.2f}% of portfolio)")

        # Recent closed trades
        recent_closed = self.closed_positions[-5:]
        if recent_closed:
            lines.append("")
            lines.append(f"  Last {len(recent_closed)} Closed Trades:")
            for pos in reversed(recent_closed):
                pnl_pct = (pos.exit_price - pos.entry_price) / pos.entry_price * 100 if pos.entry_price > 0 else 0
                emoji = "W" if pos.realized_pnl > 0 else "L"
                lines.append(
                    f"    [{emoji}] {pos.symbol:<12} ₹{pos.realized_pnl:>+,.0f} "
                    f"({pnl_pct:>+.1f}%) {pos.exit_reason[:30]}"
                )

        lines.append("")
        return "\n".join(lines)

    def open_risk_summary(self) -> Dict[str, float]:
        """Calculate total open risk across all positions."""
        total_risk = 0
        for pos in self.get_open_positions():
            risk = (pos.entry_price - pos.sl_price) * pos.quantity
            total_risk += risk

        return {
            "total_open_risk": round(total_risk, 2),
            "risk_pct": round(total_risk / self.portfolio_value * 100, 2),
            "positions": len(self.get_open_positions()),
            "max_allowed_risk_pct": 5.0,  # Manas Arora: max 5% open risk
            "can_add_more": (total_risk / self.portfolio_value * 100) < 5.0,
        }

    # ── Logging ───────────────────────────────────────────────────────────

    def _log_event(self, event_type: str, pos: Position,
                   details: Dict[str, Any]):
        """Log a trade event."""
        self.trade_log.append({
            "timestamp": datetime.now().isoformat(),
            "event": event_type,
            "position_id": pos.position_id,
            "symbol": pos.symbol,
            **details,
        })
