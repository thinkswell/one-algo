"""
Manas Arora — Tight Action ORB Strategy
=========================================
User pre-screens stocks showing tight movement (1-2% range) for 2-3 days.
This strategy handles ENTRY, STOP LOSS, POSITION SIZING, and EXITS.

WORKFLOW:
    1. User finds 10 stocks with tight action (1-2% daily range, 2-3 days)
    2. Strategy monitors 5m data for ORB + Relative Volume confirmation
    3. Enter on breakout above first 5-min candle high
    4. Exit same day if going against; else swing-hold and trail with 20 DMA

ENTRY RULES (5m data):
    - Wait for first 5-min candle to form (Opening Range)
    - RVOL Check (must pass ONE):
        a) First 1 bar (5 min):   volume >= 5% of avg daily volume
        b) First 3 bars (15 min): volume >= 10% of avg daily volume
    - ORB Breakout: price closes above first candle high → BUY

STOP LOSS:
    - SL = low of the entry candle
    - If SL distance < 1% AND stock price < ₹1000 → use previous day close
    - Max SL = 4% of entry price (hard cap)

POSITION SIZING:
    - Risk per trade = 0.25% of portfolio
    - Quantity = risk_amount / (entry_price - sl_price)

SAME-DAY EXIT:
    - If current price is significantly below entry price on entry day → exit

TRAILING (Swing / Multi-day):
    - Trail with 20-day MA (computed from daily closes)
    - If stock goes >20% above 20 DMA → close 50%
    - If stock closes below 20 DMA → close full position

V1: Primary (5m ORB + RVOL entry, swing trail with 20 DMA)
V2: Daily version (tight action breakout on daily, same exit rules)
"""

import sys
import math
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from strategies.base import Strategy, Signal
from strategies.risk_manager import RiskManager, RiskConfig
from strategies.indicators import sma, ema, atr
from typing import Dict, Any, Optional, List
from datetime import datetime, date, time


# ═══════════════════════════════════════════════════════════════════════════════
# V1 — ORB + RVOL on 5m (Primary Strategy)
# ═══════════════════════════════════════════════════════════════════════════════

class ManasAroraV1(Strategy):
    """ORB + RVOL Intraday Entry, Swing Trail — 5m candles.

    User provides pre-screened stocks showing tight 1-2% action for 2-3 days.
    This strategy times the precise entry and manages exits.
    """

    # ── Configuration ─────────────────────────────────────────────────────
    ORB_BARS = 1                  # First N 5m bars form the Opening Range

    # RVOL thresholds (% of average daily volume)
    RVOL_FAST_PCT = 5.0           # 5% of daily vol in first bar (5 min)
    RVOL_SLOW_PCT = 10.0          # 10% of daily vol in first 3 bars (15 min)
    RVOL_SLOW_BARS = 3            # 3 bars = 15 minutes

    # Stop Loss
    MAX_SL_PCT = 4.0              # Hard cap: max 4% SL
    SMALL_SL_THRESHOLD_PCT = 1.0  # If SL < 1% on stocks < ₹1000 → widen to prev close
    SMALL_SL_PRICE_CUTOFF = 1000  # Price threshold for small-SL rule

    # Trailing (20 DMA on daily closes)
    TRAIL_DMA_PERIOD = 20
    EXTENSION_SELL_PCT = 20.0     # Close 50% when >20% above 20 DMA
    ATR_PERIOD = 14

    # Same-day adverse exit
    SAME_DAY_ADVERSE_PCT = 1.5    # Exit if down >1.5% from entry same day

    NO_ENTRY_AFTER = time(14, 0)  # No new entries after 2 PM
    MAX_TRADES_PER_DAY = 1        # Best setup only

    @property
    def name(self) -> str:
        return "manas_arora"

    @property
    def version(self) -> str:
        return "1.0.0"

    def get_params(self) -> Dict[str, Any]:
        return {
            "orb_bars": self.ORB_BARS,
            "rvol_fast_pct": self.RVOL_FAST_PCT,
            "rvol_slow_pct": self.RVOL_SLOW_PCT,
            "max_sl_pct": self.MAX_SL_PCT,
            "trail_dma": self.TRAIL_DMA_PERIOD,
            "extension_sell_pct": self.EXTENSION_SELL_PCT,
            "same_day_adverse_pct": self.SAME_DAY_ADVERSE_PCT,
            "risk_per_trade": "0.25%",
        }

    def on_init(self, context: Dict[str, Any]) -> None:
        # Bar data buffers
        self.closes: list = []
        self.highs: list = []
        self.lows: list = []
        self.opens: list = []
        self.volumes: list = []
        self.timestamps: list = []

        # ── Daily tracking ────────────────────────────────────────────────
        self._current_date: Optional[date] = None
        self._prev_day_close: float = 0.0
        self._prev_day_high: float = 0.0
        self._prev_day_low: float = 0.0
        self._prev_day_volume: float = 0.0
        self._day_bar_count: int = 0
        self._day_high: float = 0.0
        self._day_low: float = float('inf')
        self._day_volume: float = 0.0

        # ── Opening Range ─────────────────────────────────────────────────
        self._or_high: float = 0.0
        self._or_low: float = float('inf')
        self._or_established: bool = False

        # ── RVOL tracking ─────────────────────────────────────────────────
        self._first_bar_volume: float = 0.0       # Vol of first 5m bar
        self._first_3_bars_volume: float = 0.0    # Cumulative vol of first 3 bars
        self._rvol_fast_ok: bool = False           # 5% in first bar
        self._rvol_slow_ok: bool = False           # 10% in first 3 bars

        # ── Volume history (daily totals for avg calculation) ─────────────
        self._daily_volumes: list = []

        # ── Trade state ───────────────────────────────────────────────────
        self._trades_today: int = 0
        self._entry_price: float = 0.0
        self._entry_candle_low: float = 0.0       # Low of the breakout candle
        self._sl_price: float = 0.0                # Computed SL
        self._entry_date: Optional[date] = None
        self._sold_half: bool = False

        # ── 20 DMA tracking (from daily closes) ──────────────────────────
        self._daily_closes: list = []              # End-of-day close prices
        self._last_tracked_date: Optional[date] = None

        # ── Risk Manager ──────────────────────────────────────────────────
        self.risk = RiskManager(
            initial_capital=context["capital"],
            config=RiskConfig(
                risk_per_trade_pct=0.25,          # 0.25% portfolio risk
                max_stop_loss_pct=self.MAX_SL_PCT,
                use_trailing_stop=False,          # We trail manually with 20 DMA
                use_breakeven_stop=False,
                use_time_exit=False,              # We handle exits ourselves
            ),
        )

    def _new_day(self, bar_date: date):
        """Handle day transition: archive prev day data, reset intraday state."""
        if self._current_date is not None and self._day_bar_count > 0:
            # Save previous day stats
            last_close = self.closes[-1] if self.closes else 0.0
            self._prev_day_close = last_close
            self._prev_day_high = self._day_high
            self._prev_day_low = self._day_low
            self._prev_day_volume = self._day_volume
            self._daily_volumes.append(self._day_volume)

            # Track daily close for 20 DMA
            if self._last_tracked_date != self._current_date:
                self._daily_closes.append(last_close)
                self._last_tracked_date = self._current_date

        # Reset intraday state
        self._current_date = bar_date
        self._day_high = 0.0
        self._day_low = float('inf')
        self._day_volume = 0.0
        self._day_bar_count = 0

        # Reset OR
        self._or_high = 0.0
        self._or_low = float('inf')
        self._or_established = False

        # Reset RVOL
        self._first_bar_volume = 0.0
        self._first_3_bars_volume = 0.0
        self._rvol_fast_ok = False
        self._rvol_slow_ok = False

        # Reset daily trade counter
        self._trades_today = 0

    def _compute_20dma(self) -> float:
        """Compute 20-day MA from tracked daily closes."""
        if len(self._daily_closes) < self.TRAIL_DMA_PERIOD:
            return float('nan')
        return sum(self._daily_closes[-self.TRAIL_DMA_PERIOD:]) / self.TRAIL_DMA_PERIOD

    def _compute_sl(self, entry_price: float, entry_candle_low: float) -> float:
        """Compute stop loss per rules:
        - SL = low of entry candle
        - If SL < 1% AND stock < ₹1000 → use prev day close
        - Max SL = 4%
        """
        sl_from_candle = entry_candle_low
        sl_distance_pct = (entry_price - sl_from_candle) / entry_price * 100

        # If SL is too tight for cheap stocks, widen to prev day close
        if (sl_distance_pct < self.SMALL_SL_THRESHOLD_PCT
                and entry_price < self.SMALL_SL_PRICE_CUTOFF
                and self._prev_day_close > 0):
            sl_from_candle = self._prev_day_close
            sl_distance_pct = (entry_price - sl_from_candle) / entry_price * 100

        # Cap at max SL %
        max_sl_price = entry_price * (1 - self.MAX_SL_PCT / 100)
        if sl_from_candle < max_sl_price:
            sl_from_candle = max_sl_price

        return round(sl_from_candle, 2)

    def on_bar(self, bar: Dict[str, Any], context: Dict[str, Any]) -> Optional[Signal]:
        c = bar["close"]
        o = bar["open"]
        h = bar["high"]
        l = bar["low"]
        v = bar["volume"]
        ts: datetime = bar["timestamp"]
        idx = context["current_bar_index"]
        pos = context["position"]

        self.closes.append(c)
        self.highs.append(h)
        self.lows.append(l)
        self.opens.append(o)
        self.volumes.append(v)
        self.timestamps.append(ts)

        # ── Day boundary ──────────────────────────────────────────────────
        bar_date = ts.date() if isinstance(ts, datetime) else ts
        if self._current_date is None or bar_date != self._current_date:
            self._new_day(bar_date)

        # Update intraday stats
        self._day_high = max(self._day_high, h)
        self._day_low = min(self._day_low, l)
        self._day_volume += v
        self._day_bar_count += 1

        # ── Track Opening Range + RVOL ────────────────────────────────────
        if self._day_bar_count == 1:
            # First bar: Opening Range
            self._or_high = h
            self._or_low = l
            self._first_bar_volume = v
            self._first_3_bars_volume = v
            self._or_established = True  # OR = first candle

            # Check fast RVOL immediately
            avg_daily_vol = (sum(self._daily_volumes[-20:]) / len(self._daily_volumes[-20:])
                             if self._daily_volumes else 0)
            if avg_daily_vol > 0:
                rvol_fast = (self._first_bar_volume / avg_daily_vol) * 100
                self._rvol_fast_ok = rvol_fast >= self.RVOL_FAST_PCT

            return None  # Don't trade during OR bar itself

        if self._day_bar_count <= self.RVOL_SLOW_BARS:
            # Accumulate volume for first 3 bars (15 min)
            self._first_3_bars_volume += v

            if self._day_bar_count == self.RVOL_SLOW_BARS:
                avg_daily_vol = (sum(self._daily_volumes[-20:]) / len(self._daily_volumes[-20:])
                                 if self._daily_volumes else 0)
                if avg_daily_vol > 0:
                    rvol_slow = (self._first_3_bars_volume / avg_daily_vol) * 100
                    self._rvol_slow_ok = rvol_slow >= self.RVOL_SLOW_PCT

        # Need previous day data to trade
        if self._prev_day_close <= 0 or len(self._daily_volumes) < 3:
            return None

        # ── Indicators ────────────────────────────────────────────────────
        atr_val = (atr(self.highs, self.lows, self.closes, self.ATR_PERIOD)
                   if len(self.closes) > self.ATR_PERIOD else 0.0)
        dma20 = self._compute_20dma()

        self.risk.update_portfolio(context["capital"], context["unrealized_pnl"])
        if atr_val > 0:
            self.risk.update_price(h, l, atr_val)

        # ══════════════════════════════════════════════════════════════════
        # EXIT LOGIC (when in position)
        # ══════════════════════════════════════════════════════════════════
        if pos != 0 and pos > 0:

            # 1. HARD STOP LOSS — dynamic SL set at entry
            if self._sl_price > 0 and c <= self._sl_price:
                self.risk.clear_position()
                self._sold_half = False
                return Signal(
                    action="CLOSE", quantity=abs(pos),
                    reason=(f"stop_loss: SL ₹{self._sl_price:.2f} hit "
                            f"(entry ₹{self._entry_price:.2f})"),
                )

            # 2. SAME-DAY ADVERSE — exit if significantly below entry today
            if self._entry_date == bar_date and self._entry_price > 0:
                drop_pct = (self._entry_price - c) / self._entry_price * 100
                if drop_pct >= self.SAME_DAY_ADVERSE_PCT:
                    self.risk.clear_position()
                    self._sold_half = False
                    return Signal(
                        action="CLOSE", quantity=abs(pos),
                        reason=(f"same_day_adverse: down {drop_pct:.1f}% "
                                f"from entry ₹{self._entry_price:.2f}"),
                    )

            # 3. TRAILING with 20 DMA (only applies after Day 1)
            if not math.isnan(dma20) and dma20 > 0 and self._entry_date != bar_date:
                extension_pct = (c - dma20) / dma20 * 100

                # 3a. If >20% above 20 DMA → close 50% (or full in backtest)
                if extension_pct >= self.EXTENSION_SELL_PCT and not self._sold_half:
                    # In backtest engine partial exits aren't supported,
                    # so we mark half sold and tighten trail
                    self._sold_half = True
                    half_qty = max(1, abs(pos) // 2)
                    self.risk.clear_position()
                    return Signal(
                        action="CLOSE", quantity=half_qty,
                        reason=(f"extension_sell_50%: {extension_pct:.1f}% "
                                f"above 20DMA ₹{dma20:.2f}"),
                    )

                # 3b. If closes below 20 DMA → close full
                #     (check at end-of-day or anytime for safety)
                if c < dma20:
                    self.risk.clear_position()
                    self._sold_half = False
                    return Signal(
                        action="CLOSE", quantity=abs(pos),
                        reason=(f"trail_20dma: close ₹{c:.2f} < "
                                f"20DMA ₹{dma20:.2f}"),
                    )

            return None

        # ══════════════════════════════════════════════════════════════════
        # ENTRY LOGIC (when flat)
        # ══════════════════════════════════════════════════════════════════

        # No entries after cutoff time
        bar_time = ts.time() if isinstance(ts, datetime) else time(0, 0)
        if bar_time >= self.NO_ENTRY_AFTER:
            return None

        # Max 1 trade per day
        if self._trades_today >= self.MAX_TRADES_PER_DAY:
            return None

        # Must have OR established
        if not self._or_established:
            return None

        # ── RVOL CHECK ────────────────────────────────────────────────────
        # Must pass at least one RVOL gate
        # Fast: after 1st bar, check if first bar had 5%+ RVOL
        # Slow: after 3rd bar, check if first 15 min had 10%+ RVOL
        has_rvol = False
        if self._rvol_fast_ok:
            has_rvol = True
        if self._day_bar_count >= self.RVOL_SLOW_BARS and self._rvol_slow_ok:
            has_rvol = True

        if not has_rvol:
            return None

        # ── ORB BREAKOUT ──────────────────────────────────────────────────
        # Price must close above the first candle's high
        if c <= self._or_high:
            return None

        # ENTRY TRIGGERED!
        entry_price = c
        entry_candle_low = l  # Low of THIS breakout candle

        # Compute SL
        sl_price = self._compute_sl(entry_price, entry_candle_low)

        # Sanity: SL must be below entry
        if sl_price >= entry_price:
            return None

        # Position size: 0.25% risk / SL distance
        qty = self.risk.get_entry_quantity(entry_price, sl_price)
        if qty <= 0:
            return None

        # Compute RVOL for logging
        avg_daily_vol = (sum(self._daily_volumes[-20:]) / len(self._daily_volumes[-20:])
                         if self._daily_volumes else 1)
        rvol_pct = (self._first_bar_volume / avg_daily_vol * 100
                    if avg_daily_vol > 0 else 0)

        # Record entry
        self.risk.record_entry(entry_price, qty, "BUY", ts, idx,
                               atr_val if atr_val > 0 else entry_price * 0.02)
        self._trades_today += 1
        self._entry_price = entry_price
        self._entry_candle_low = entry_candle_low
        self._sl_price = sl_price
        self._entry_date = bar_date
        self._sold_half = False

        sl_dist_pct = (entry_price - sl_price) / entry_price * 100

        return Signal(
            action="BUY", quantity=qty, stop_loss=sl_price,
            reason=(f"ORB+RVOL: ORH={self._or_high:.2f} "
                    f"RVOL={rvol_pct:.1f}% "
                    f"SL=₹{sl_price:.2f}({sl_dist_pct:.1f}%) "
                    f"Qty={qty}"),
        )


# ═══════════════════════════════════════════════════════════════════════════════
# V2 — Tight Action Breakout on Daily (same risk/exit rules)
# ═══════════════════════════════════════════════════════════════════════════════

class ManasAroraV2(Strategy):
    """Tight Action Breakout — Daily candles.

    For backtesting on daily data when 5m is unavailable.
    Detects tight range contraction + volume dry-up, then enters on breakout.

    Entry:
        - Uptrend: close > 50 EMA
        - 2+ tight days (range < 2%)
        - Volume drying up (< 70% of 20d avg)
        - Breakout: close above consolidation high + volume > 1.5x avg

    SL:
        - Low of the breakout bar (entry candle low)
        - If < 1% for stocks < ₹1000 → use prev bar close
        - Max 4%

    Position Sizing: 0.25% portfolio risk

    Exits:
        - Trail with 20 MA (close basis)
        - Sell 50% if >20% above 20 MA
        - Close full if closes below 20 MA
        - Same-day adverse: exit if down >1.5% on entry bar
    """

    TIGHT_RANGE_PCT = 2.0         # Max daily range % for "tight" days
    MIN_TIGHT_DAYS = 2            # Minimum consecutive tight days
    VOLUME_DRYUP_MULT = 0.7       # Volume < 70% of avg = "drying up"
    BREAKOUT_VOL_MULT = 1.5       # Breakout volume > 1.5x avg
    TREND_EMA = 50                # Trend filter
    TRAIL_MA_PERIOD = 20          # 20 MA trailing
    MAX_SL_PCT = 4.0              # Max 4% SL
    SMALL_SL_THRESHOLD_PCT = 1.0
    SMALL_SL_PRICE_CUTOFF = 1000
    EXTENSION_SELL_PCT = 20.0     # Sell 50% at 20% above 20 MA
    ATR_PERIOD = 14
    WARMUP = 55

    @property
    def name(self) -> str:
        return "manas_arora"

    @property
    def version(self) -> str:
        return "2.0.0"

    def get_params(self) -> Dict[str, Any]:
        return {
            "tight_range_pct": self.TIGHT_RANGE_PCT,
            "min_tight_days": self.MIN_TIGHT_DAYS,
            "breakout_vol_mult": self.BREAKOUT_VOL_MULT,
            "trail_ma": self.TRAIL_MA_PERIOD,
            "max_sl_pct": self.MAX_SL_PCT,
            "extension_sell_pct": self.EXTENSION_SELL_PCT,
            "risk_per_trade": "0.25%",
        }

    def on_init(self, context: Dict[str, Any]) -> None:
        self.closes: list = []
        self.highs: list = []
        self.lows: list = []
        self.opens: list = []
        self.volumes: list = []

        self._entry_price: float = 0.0
        self._sl_price: float = 0.0
        self._sold_half: bool = False

        self.risk = RiskManager(
            initial_capital=context["capital"],
            config=RiskConfig(
                risk_per_trade_pct=0.25,          # 0.25% portfolio risk
                max_stop_loss_pct=self.MAX_SL_PCT,
                use_trailing_stop=False,
                use_breakeven_stop=False,
                use_time_exit=False,
            ),
        )

    def _compute_sl(self, entry_price: float, bar_low: float,
                    prev_close: float) -> float:
        """Same SL logic as V1."""
        sl = bar_low
        sl_dist_pct = (entry_price - sl) / entry_price * 100

        if (sl_dist_pct < self.SMALL_SL_THRESHOLD_PCT
                and entry_price < self.SMALL_SL_PRICE_CUTOFF
                and prev_close > 0):
            sl = prev_close
            sl_dist_pct = (entry_price - sl) / entry_price * 100

        max_sl = entry_price * (1 - self.MAX_SL_PCT / 100)
        if sl < max_sl:
            sl = max_sl

        return round(sl, 2)

    def on_bar(self, bar: Dict[str, Any], context: Dict[str, Any]) -> Optional[Signal]:
        c = bar["close"]
        o = bar["open"]
        h = bar["high"]
        l = bar["low"]
        v = bar["volume"]
        ts = bar["timestamp"]
        idx = context["current_bar_index"]
        pos = context["position"]

        self.closes.append(c)
        self.highs.append(h)
        self.lows.append(l)
        self.opens.append(o)
        self.volumes.append(v)

        if len(self.closes) < self.WARMUP:
            return None

        # ── Indicators ────────────────────────────────────────────────────
        ema50 = ema(self.closes, self.TREND_EMA)
        ma20 = sma(self.closes, self.TRAIL_MA_PERIOD)
        atr_val = atr(self.highs, self.lows, self.closes, self.ATR_PERIOD)
        vol_avg = sma(self.volumes, 20)

        if math.isnan(ema50) or math.isnan(atr_val):
            return None

        self.risk.update_portfolio(context["capital"], context["unrealized_pnl"])
        self.risk.update_price(h, l, atr_val)

        # ══════════════════════════════════════════════════════════════════
        # EXIT LOGIC
        # ══════════════════════════════════════════════════════════════════
        if pos != 0 and pos > 0:

            # 1. Hard stop loss
            if self._sl_price > 0 and c <= self._sl_price:
                self.risk.clear_position()
                self._sold_half = False
                return Signal(
                    action="CLOSE", quantity=abs(pos),
                    reason=f"stop_loss: SL ₹{self._sl_price:.2f} hit",
                )

            # 2. Trail with 20 MA
            if not math.isnan(ma20) and ma20 > 0:
                extension_pct = (c - ma20) / ma20 * 100

                # Sell 50% at >20% extension
                if extension_pct >= self.EXTENSION_SELL_PCT and not self._sold_half:
                    self._sold_half = True
                    half_qty = max(1, abs(pos) // 2)
                    self.risk.clear_position()
                    return Signal(
                        action="CLOSE", quantity=half_qty,
                        reason=(f"extension_sell_50%: {extension_pct:.1f}% "
                                f"above 20MA ₹{ma20:.2f}"),
                    )

                # Close full below 20 MA
                if c < ma20:
                    self.risk.clear_position()
                    self._sold_half = False
                    return Signal(
                        action="CLOSE", quantity=abs(pos),
                        reason=f"trail_20ma: close ₹{c:.2f} < 20MA ₹{ma20:.2f}",
                    )

            return None

        # ══════════════════════════════════════════════════════════════════
        # ENTRY LOGIC
        # ══════════════════════════════════════════════════════════════════

        # Must be in uptrend
        if c <= ema50:
            return None

        # Count consecutive tight days BEFORE current bar
        prev_tight = 0
        for i in range(len(self.highs) - 2,
                       max(0, len(self.highs) - 12) - 1, -1):
            if self.highs[i] <= 0 or self.lows[i] <= 0:
                break
            day_range_pct = (self.highs[i] - self.lows[i]) / self.lows[i] * 100
            if day_range_pct <= self.TIGHT_RANGE_PCT:
                prev_tight += 1
            else:
                break

        if prev_tight < self.MIN_TIGHT_DAYS:
            return None

        # Consolidation range from tight days
        cons_start = max(0, len(self.highs) - 1 - prev_tight)
        cons_high = max(self.highs[cons_start:-1])
        cons_low = min(self.lows[cons_start:-1])

        # Volume dry-up during tight days
        tight_vols = self.volumes[cons_start:-1]
        avg_tight_vol = sum(tight_vols) / len(tight_vols) if tight_vols else 0
        if not math.isnan(vol_avg) and vol_avg > 0:
            if avg_tight_vol >= vol_avg * self.VOLUME_DRYUP_MULT:
                return None  # Volume not drying up

        # BREAKOUT: close above consolidation high + volume surge
        if c <= cons_high:
            return None
        if math.isnan(vol_avg) or vol_avg <= 0 or v <= vol_avg * self.BREAKOUT_VOL_MULT:
            return None

        # ENTRY!
        entry_price = c
        prev_close = self.closes[-2] if len(self.closes) >= 2 else 0
        sl_price = self._compute_sl(entry_price, l, prev_close)

        if sl_price >= entry_price:
            return None

        qty = self.risk.get_entry_quantity(entry_price, sl_price)
        if qty <= 0:
            return None

        self.risk.record_entry(entry_price, qty, "BUY", ts, idx, atr_val)
        self._entry_price = entry_price
        self._sl_price = sl_price
        self._sold_half = False

        sl_dist_pct = (entry_price - sl_price) / entry_price * 100

        return Signal(
            action="BUY", quantity=qty, stop_loss=sl_price,
            reason=(f"tight_breakout: {prev_tight}d tight, "
                    f"vol={v/vol_avg:.1f}x, "
                    f"SL=₹{sl_price:.2f}({sl_dist_pct:.1f}%)"),
        )
