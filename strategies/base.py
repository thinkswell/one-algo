"""Strategy base class and Signal dataclass for the backtesting system."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field, asdict
from typing import Optional, Dict, Any, List
from datetime import datetime
import json


@dataclass
class Signal:
    """Trading signal emitted by a strategy.

    Attributes:
        action:    "BUY", "SELL", or "HOLD".
        quantity:  Number of units to trade (default 1).
        price:     Limit price.  None → market order.
        stop_loss: Stop-loss price.  None → no SL.
        target:    Target / take-profit price.  None → no target.
        reason:    Human-readable reason for the signal.
    """

    action: str  # "BUY", "SELL", or "HOLD"
    quantity: int = 1
    price: Optional[float] = None  # None = market order
    stop_loss: Optional[float] = None
    target: Optional[float] = None
    reason: str = ""

    def __post_init__(self) -> None:
        valid_actions = {"BUY", "SELL", "HOLD", "CLOSE"}
        if self.action not in valid_actions:
            raise ValueError(
                f"Invalid action '{self.action}'. Must be one of {valid_actions}."
            )
        if self.quantity < 0:
            raise ValueError(f"Quantity must be non-negative, got {self.quantity}.")

    def to_dict(self) -> dict:
        """Serialize the signal to a plain dict."""
        return asdict(self)

    def __repr__(self) -> str:
        parts = [f"action={self.action!r}", f"qty={self.quantity}"]
        if self.price is not None:
            parts.append(f"price={self.price}")
        if self.stop_loss is not None:
            parts.append(f"sl={self.stop_loss}")
        if self.target is not None:
            parts.append(f"tp={self.target}")
        if self.reason:
            parts.append(f"reason={self.reason!r}")
        return f"Signal({', '.join(parts)})"


class Strategy(ABC):
    """Abstract base class for all trading strategies.

    Every concrete strategy must define:
        - name       (property): unique strategy name
        - version    (property): semantic version string (e.g. "1.0.0")
        - get_params(): return dict of configurable parameters
        - on_init(context): called once before the backtest starts
        - on_bar(bar, context): called for each OHLCV bar; returns Signal or None
        - on_exit(context): called once after the backtest ends (optional)
    """

    # ── Abstract interface ────────────────────────────────────────────────

    @property
    @abstractmethod
    def name(self) -> str:
        """Unique strategy identifier (e.g. 'sma_cross')."""
        ...

    @property
    @abstractmethod
    def version(self) -> str:
        """Semantic version string (e.g. '1.0.0')."""
        ...

    @abstractmethod
    def get_params(self) -> Dict[str, Any]:
        """Return a dict of the strategy's configurable parameters and their current values."""
        ...

    @abstractmethod
    def on_init(self, context: Dict[str, Any]) -> None:
        """Called once before the backtest loop.

        Use to initialise indicators, internal state, look-back buffers, etc.

        ``context`` contains:
            - 'capital':   initial capital
            - 'symbol':    symbol being traded
            - 'exchange':  exchange name
            - 'interval':  data interval / timeframe
        """
        ...

    @abstractmethod
    def on_bar(self, bar: Dict[str, Any], context: Dict[str, Any]) -> Optional[Signal]:
        """Called for each OHLCV bar.  Return a Signal to trade, or None to skip.

        ``bar`` contains:
            timestamp (datetime), open, high, low, close, volume, oi

        ``context`` contains:
            capital, position (int: +ve=long, -ve=short, 0=flat),
            entry_price, unrealized_pnl, realized_pnl, trade_count,
            bars_processed, current_bar_index, data (full DataFrame)
        """
        ...

    # ── Optional hook ─────────────────────────────────────────────────────

    def on_exit(self, context: Dict[str, Any]) -> None:
        """Called once after the backtest loop ends.  Optional cleanup / summary."""
        pass

    # ── Serialisation helpers ─────────────────────────────────────────────

    def to_dict(self) -> dict:
        """Serialize strategy metadata to a plain dict."""
        return {
            "name": self.name,
            "version": self.version,
            "params": self.get_params(),
        }

    def to_json(self) -> str:
        """Serialize strategy metadata to a JSON string."""
        return json.dumps(self.to_dict(), indent=2, default=str)

    # ── Dunder helpers ────────────────────────────────────────────────────

    def __repr__(self) -> str:
        return f"<Strategy: {self.name} v{self.version}>"

    def __str__(self) -> str:
        return f"{self.name} v{self.version}"
