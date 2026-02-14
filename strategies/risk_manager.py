"""
Universal Risk Manager & Position Sizer
========================================
Applies consistent risk management rules across all strategies:
- 0.25% portfolio risk per trade
- 5% max stop-loss from entry
- Dynamic position sizing
- Same-day adverse exit logic
- Pyramiding support
- ATR-based trailing stop (adapts to volatility)
- Breakeven stop (risk-free after initial profit)
- Time-based exit (cut stalled trades)
"""

import math
from dataclasses import dataclass, field
from typing import Optional, Dict, Any, List
from datetime import datetime, date


@dataclass
class RiskConfig:
    """Configuration for risk management."""
    risk_per_trade_pct: float = 0.25      # % of portfolio to risk per trade
    max_stop_loss_pct: float = 5.0        # Max stop loss as % of entry price
    max_positions: int = 10               # Max simultaneous pyramid levels

    # ── Trailing stop ─────────────────────────────────────────────────────
    use_trailing_stop: bool = False       # Enable trailing stop
    trailing_stop_pct: float = 3.0        # Fixed % trailing stop (fallback)
    use_atr_trail: bool = True            # Use ATR-based trailing instead of fixed %
    atr_trail_multiplier: float = 1.5     # Trail = highest - ATR * multiplier

    # ── Breakeven stop ────────────────────────────────────────────────────
    use_breakeven_stop: bool = True       # Move SL to entry after profit
    breakeven_atr_trigger: float = 1.0    # Profit of N*ATR triggers breakeven

    # ── Time-based exit ───────────────────────────────────────────────────
    use_time_exit: bool = True            # Exit if trade stalls
    time_exit_bars: int = 10              # Max bars without required profit
    time_exit_min_profit_pct: float = 0.5 # Must be up this % to avoid time exit


class PositionSizer:
    """Calculate position size based on risk rules.

    Formula:
        risk_amount = portfolio_value * (risk_per_trade_pct / 100)
        stop_distance = entry_price * (max_stop_loss_pct / 100)
        quantity = floor(risk_amount / stop_distance)

    Example:
        Portfolio = 1,00,000 | Risk = 0.25% = 250 | Entry = 500
        SL distance = 5% = 25 | Qty = 250 / 25 = 10 shares
    """

    def __init__(self, config: RiskConfig = None):
        self.config = config or RiskConfig()

    def calculate_quantity(self, portfolio_value: float, entry_price: float,
                           stop_loss_price: Optional[float] = None) -> int:
        if entry_price <= 0 or portfolio_value <= 0:
            return 0

        risk_amount = portfolio_value * (self.config.risk_per_trade_pct / 100)

        if stop_loss_price is not None and stop_loss_price > 0:
            stop_distance = abs(entry_price - stop_loss_price)
        else:
            stop_distance = entry_price * (self.config.max_stop_loss_pct / 100)

        if stop_distance <= 0:
            return 0

        qty = math.floor(risk_amount / stop_distance)

        # Ensure we can afford it
        max_affordable = math.floor(portfolio_value * 0.95 / entry_price)
        qty = min(qty, max_affordable)

        return max(qty, 0)

    def calculate_stop_loss(self, entry_price: float, direction: str = "BUY") -> float:
        sl_distance = entry_price * (self.config.max_stop_loss_pct / 100)
        if direction == "BUY":
            return round(entry_price - sl_distance, 2)
        else:
            return round(entry_price + sl_distance, 2)

    def can_pyramid(self, current_positions: int) -> bool:
        return current_positions < self.config.max_positions


class RiskManager:
    """Manages risk for an active strategy session.

    Tracks:
    - Current portfolio value
    - Active position pyramids
    - Stop losses (fixed, trailing, breakeven)
    - Same-day exit logic
    - ATR-based adaptive trailing
    - Time-based stall detection
    """

    def __init__(self, initial_capital: float, config: RiskConfig = None):
        self.config = config or RiskConfig()
        self.sizer = PositionSizer(self.config)
        self.initial_capital = initial_capital
        self.portfolio_value = initial_capital

        # Pyramid tracking
        self.pyramid_entries: List[Dict[str, Any]] = []
        self.total_quantity: int = 0
        self.avg_entry_price: float = 0.0
        self.direction: Optional[str] = None

        # Date tracking for same-day exit
        self.entry_date: Optional[date] = None
        self.highest_since_entry: float = 0.0
        self.lowest_since_entry: float = float('inf')

        # ── New: advanced exit state ──────────────────────────────────────
        self.entry_bar_index: int = 0          # Bar index at entry
        self.current_atr: float = 0.0          # Latest ATR value (set by strategy)
        self._breakeven_activated: bool = False # Whether SL has been moved to BE
        self._trailing_stop_level: float = 0.0 # Current trailing stop price

    # ── Portfolio / Sizing ────────────────────────────────────────────────

    def update_portfolio(self, capital: float, unrealized_pnl: float = 0.0):
        self.portfolio_value = capital + unrealized_pnl

    def get_entry_quantity(self, entry_price: float,
                           stop_loss_price: Optional[float] = None) -> int:
        return self.sizer.calculate_quantity(
            self.portfolio_value, entry_price, stop_loss_price
        )

    def get_stop_loss(self, entry_price: float, direction: str = "BUY") -> float:
        return self.sizer.calculate_stop_loss(entry_price, direction)

    def get_atr_stop_loss(self, entry_price: float, atr: float,
                          direction: str = "BUY", multiplier: float = 2.0) -> float:
        """SL at entry - multiplier * ATR.  Capped at max_stop_loss_pct."""
        atr_sl_dist = atr * multiplier
        pct_sl_dist = entry_price * (self.config.max_stop_loss_pct / 100)
        sl_dist = min(atr_sl_dist, pct_sl_dist)  # tighter of the two
        if direction == "BUY":
            return round(entry_price - sl_dist, 2)
        else:
            return round(entry_price + sl_dist, 2)

    # ── Entry / Exit bookkeeping ──────────────────────────────────────────

    def record_entry(self, price: float, qty: int, direction: str,
                     timestamp: datetime, bar_index: int = 0,
                     atr: float = 0.0):
        """Record a new entry or pyramid addition."""
        sl = self.get_stop_loss(price, direction)
        self.pyramid_entries.append({
            "price": price, "qty": qty,
            "date": timestamp.date() if isinstance(timestamp, datetime) else timestamp,
            "sl": sl,
        })

        old_total = self.total_quantity
        self.total_quantity += qty
        if self.total_quantity > 0:
            self.avg_entry_price = (
                (self.avg_entry_price * old_total + price * qty) / self.total_quantity
            )
        else:
            self.avg_entry_price = price

        self.direction = direction
        self.entry_date = timestamp.date() if isinstance(timestamp, datetime) else timestamp
        self.highest_since_entry = max(self.highest_since_entry, price)
        self.lowest_since_entry = min(self.lowest_since_entry, price)

        # Advanced state
        self.entry_bar_index = bar_index
        self.current_atr = atr
        self._breakeven_activated = False
        self._trailing_stop_level = 0.0

    def clear_position(self):
        self.pyramid_entries = []
        self.total_quantity = 0
        self.avg_entry_price = 0.0
        self.direction = None
        self.entry_date = None
        self.highest_since_entry = 0.0
        self.lowest_since_entry = float('inf')
        self.entry_bar_index = 0
        self.current_atr = 0.0
        self._breakeven_activated = False
        self._trailing_stop_level = 0.0

    def update_price(self, high: float, low: float, atr: float = 0.0):
        """Update high/low tracking and ATR for trailing stops."""
        self.highest_since_entry = max(self.highest_since_entry, high)
        self.lowest_since_entry = min(self.lowest_since_entry, low)
        if atr > 0:
            self.current_atr = atr

    # ── Exit checks ───────────────────────────────────────────────────────

    def check_stop_loss(self, current_price: float) -> bool:
        """Fixed % stop loss from avg entry."""
        if not self.pyramid_entries or self.direction is None:
            return False
        sl = self.get_stop_loss(self.avg_entry_price, self.direction)
        if self.direction == "BUY":
            return current_price <= sl
        else:
            return current_price >= sl

    def check_same_day_adverse(self, current_price: float,
                                bar_timestamp: datetime) -> bool:
        if self.entry_date is None or self.direction is None:
            return False
        current_date = (bar_timestamp.date()
                        if isinstance(bar_timestamp, datetime) else bar_timestamp)
        if current_date != self.entry_date:
            return False
        if self.direction == "BUY":
            return current_price < self.avg_entry_price
        else:
            return current_price > self.avg_entry_price

    # ── NEW: ATR trailing stop ────────────────────────────────────────────

    def check_atr_trailing_stop(self, current_price: float) -> bool:
        """ATR-adaptive trailing stop.

        Trail = highest_since_entry - ATR * multiplier  (for longs).
        Only moves UP (never down).  Returns True if stop is hit.
        """
        if self.direction is None or self.current_atr <= 0:
            return False
        if not (self.config.use_trailing_stop and self.config.use_atr_trail):
            return False

        mult = self.config.atr_trail_multiplier

        if self.direction == "BUY":
            new_stop = self.highest_since_entry - self.current_atr * mult
            # Only ratchet up
            self._trailing_stop_level = max(self._trailing_stop_level, new_stop)
            return current_price <= self._trailing_stop_level
        else:
            new_stop = self.lowest_since_entry + self.current_atr * mult
            if self._trailing_stop_level == 0:
                self._trailing_stop_level = new_stop
            else:
                self._trailing_stop_level = min(self._trailing_stop_level, new_stop)
            return current_price >= self._trailing_stop_level

    def check_trailing_stop(self, current_price: float) -> bool:
        """Fixed-% trailing stop (fallback when ATR trail is off)."""
        if not self.config.use_trailing_stop or self.direction is None:
            return False
        if self.config.use_atr_trail:
            return self.check_atr_trailing_stop(current_price)

        trail_pct = self.config.trailing_stop_pct / 100
        if self.direction == "BUY":
            trail_stop = self.highest_since_entry * (1 - trail_pct)
            return current_price <= trail_stop
        else:
            trail_stop = self.lowest_since_entry * (1 + trail_pct)
            return current_price >= trail_stop

    @property
    def trailing_stop_price(self) -> float:
        """Current trailing stop price for logging."""
        return round(self._trailing_stop_level, 2)

    # ── NEW: Breakeven stop ───────────────────────────────────────────────

    def check_breakeven_stop(self, current_price: float) -> bool:
        """Move SL to breakeven once profit exceeds breakeven_atr_trigger * ATR.

        Returns True if price has come back to entry after BE was activated.
        """
        if not self.config.use_breakeven_stop or self.direction is None:
            return False
        if self.current_atr <= 0 or self.avg_entry_price <= 0:
            return False

        trigger_dist = self.current_atr * self.config.breakeven_atr_trigger

        if not self._breakeven_activated:
            # Check if we've moved enough to activate
            if self.direction == "BUY":
                if self.highest_since_entry >= self.avg_entry_price + trigger_dist:
                    self._breakeven_activated = True
            else:
                if self.lowest_since_entry <= self.avg_entry_price - trigger_dist:
                    self._breakeven_activated = True

        if self._breakeven_activated:
            if self.direction == "BUY":
                return current_price <= self.avg_entry_price
            else:
                return current_price >= self.avg_entry_price

        return False

    @property
    def breakeven_active(self) -> bool:
        return self._breakeven_activated

    # ── NEW: Time-based exit ──────────────────────────────────────────────

    def check_time_exit(self, current_price: float, current_bar_index: int) -> bool:
        """Exit if trade hasn't moved enough after N bars.

        If after `time_exit_bars`, the trade isn't up by
        `time_exit_min_profit_pct`, the setup has failed → exit.
        """
        if not self.config.use_time_exit or self.direction is None:
            return False

        bars_held = current_bar_index - self.entry_bar_index
        if bars_held < self.config.time_exit_bars:
            return False

        min_pct = self.config.time_exit_min_profit_pct / 100
        if self.avg_entry_price <= 0:
            return False

        if self.direction == "BUY":
            profit_pct = (current_price - self.avg_entry_price) / self.avg_entry_price
            return profit_pct < min_pct
        else:
            profit_pct = (self.avg_entry_price - current_price) / self.avg_entry_price
            return profit_pct < min_pct

    # ── Convenience: run all exit checks ──────────────────────────────────

    def check_all_exits(self, current_price: float, current_bar_index: int,
                        bar_timestamp: Optional[datetime] = None) -> Optional[str]:
        """Run all exit checks in priority order.

        Returns a reason string if an exit is triggered, else None.
        Priority:
            1. Fixed SL
            2. Breakeven stop
            3. ATR / % trailing stop
            4. Time exit
        (Same-day adverse is NOT included here; strategies call it separately.)
        """
        if self.direction is None:
            return None

        # 1. Hard stop loss (always first)
        if self.check_stop_loss(current_price):
            return "stop_loss"

        # 2. Breakeven stop
        if self.check_breakeven_stop(current_price):
            return "breakeven_stop"

        # 3. Trailing stop (ATR or %)
        if self.check_trailing_stop(current_price):
            return "trailing_stop"

        # 4. Time-based exit
        if self.check_time_exit(current_price, current_bar_index):
            return "time_exit"

        return None

    # ── Pyramiding ────────────────────────────────────────────────────────

    def can_add_pyramid(self) -> bool:
        return self.sizer.can_pyramid(len(self.pyramid_entries))

    @property
    def has_position(self) -> bool:
        return self.total_quantity > 0

    @property
    def num_pyramids(self) -> int:
        return len(self.pyramid_entries)
