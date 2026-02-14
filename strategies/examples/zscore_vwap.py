"""
Z-Score VWAP Reversion Strategy
================================
Uses pure statistics — Z-Score of price deviation from VWAP — to identify
when a stock is "mathematically" overextended, then trades the snap back.

99.7% of price action happens within ±3 standard deviations of VWAP.
Moves beyond this are extreme anomalies that almost always revert.

Philosophy:
    - Wait for ±2.5 to ±3.0 sigma events (rare but high-probability)
    - Require confirmation candle (reversal) before entering
    - Target the VWAP line (the mean) for profit
    - Trail the remainder with ATR-based stop
    - Low frequency: ~3-8 trades per month on 5m/15m data

V1 — Standard (5m intraday):
    Entry:  |Z-Score| > 2.5 + confirmation candle back inside the band
    Exit:   Close crosses VWAP | RiskManager exits
    Filter: Volume on signal bar > average

V2 — Strict (5m/15m intraday):
    Entry:  |Z-Score| > 3.0 + confirmation candle + EMA(9) direction agreement
    Exit:   Same with tighter ATR trail
    Filter: Volume > 1.5x average

Works on: 5m (primary), 15m (secondary) — intraday only (VWAP resets daily)
"""

import sys
import math
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from strategies.base import Strategy, Signal
from strategies.risk_manager import RiskManager, RiskConfig
from strategies.indicators import ema, atr, sma, rolling_std
from typing import Dict, Any, Optional
from datetime import datetime, date


class ZScoreVwapV1(Strategy):
    """Z-Score VWAP V1 — |Z| > 2.5 with confirmation candle."""

    ZSCORE_THRESHOLD = 2.5
    ZSCORE_STD_PERIOD = 50    # Rolling window for Z-Score std dev
    ATR_PERIOD = 14
    VOL_SMA_PERIOD = 20
    # Minimum bars into the day before trading (avoid noisy open)
    MIN_DAY_BARS = 12         # ~1 hour on 5m data

    @property
    def name(self) -> str:
        return "zscore_vwap"

    @property
    def version(self) -> str:
        return "1.0.0"

    def get_params(self) -> Dict[str, Any]:
        return {
            "zscore_threshold": self.ZSCORE_THRESHOLD,
            "zscore_std_period": self.ZSCORE_STD_PERIOD,
            "atr_period": self.ATR_PERIOD,
            "vol_sma_period": self.VOL_SMA_PERIOD,
            "min_day_bars": self.MIN_DAY_BARS,
        }

    def on_init(self, context: Dict[str, Any]) -> None:
        self.closes: list = []
        self.highs: list = []
        self.lows: list = []
        self.volumes: list = []

        # Intraday VWAP state (resets each day)
        self._vwap_cum_tp_vol = 0.0
        self._vwap_cum_vol = 0.0
        self._current_date: Optional[date] = None
        self._day_bar_count = 0

        # Z-Score tracking
        self._deviations: list = []  # close - vwap history

        # Previous bar for confirmation candle detection
        self._prev_zscore = 0.0
        self._prev_close = 0.0
        self._prev_open = 0.0

        self.risk = RiskManager(
            initial_capital=context["capital"],
            config=RiskConfig(
                risk_per_trade_pct=0.25,
                max_stop_loss_pct=5.0,
                use_trailing_stop=True,
                use_atr_trail=True,
                atr_trail_multiplier=1.5,
                use_breakeven_stop=True,
                breakeven_atr_trigger=1.0,
                use_time_exit=True,
                time_exit_bars=20,          # ~100 minutes on 5m
                time_exit_min_profit_pct=0.2,
            ),
        )

    def _reset_vwap(self):
        """Reset VWAP accumulators at start of new trading day."""
        self._vwap_cum_tp_vol = 0.0
        self._vwap_cum_vol = 0.0
        self._day_bar_count = 0

    def _update_vwap(self, h: float, l: float, c: float, v: float) -> float:
        """Update cumulative VWAP and return current value."""
        tp = (h + l + c) / 3.0
        self._vwap_cum_tp_vol += tp * v
        self._vwap_cum_vol += v
        self._day_bar_count += 1

        if self._vwap_cum_vol == 0:
            return c  # fallback
        return self._vwap_cum_tp_vol / self._vwap_cum_vol

    def on_bar(self, bar: Dict[str, Any], context: Dict[str, Any]) -> Optional[Signal]:
        c = bar["close"]
        o = bar["open"]
        h = bar["high"]
        l = bar["low"]
        v = bar["volume"]
        ts: datetime = bar["timestamp"]
        idx = context["current_bar_index"]
        pos = context["position"]

        # ── Day boundary detection & VWAP reset ──────────────────────────
        bar_date = ts.date() if isinstance(ts, datetime) else ts
        if self._current_date is None or bar_date != self._current_date:
            self._current_date = bar_date
            self._reset_vwap()

        # ── Update VWAP ──────────────────────────────────────────────────
        current_vwap = self._update_vwap(h, l, c, v)

        # ── Accumulate price data ────────────────────────────────────────
        self.closes.append(c)
        self.highs.append(h)
        self.lows.append(l)
        self.volumes.append(v)

        # ── Track deviation from VWAP ────────────────────────────────────
        deviation = c - current_vwap
        self._deviations.append(deviation)

        # ── Compute Z-Score ──────────────────────────────────────────────
        if len(self._deviations) < self.ZSCORE_STD_PERIOD:
            self._prev_zscore = 0.0
            self._prev_close = c
            self._prev_open = o
            return None

        dev_std = rolling_std(self._deviations, self.ZSCORE_STD_PERIOD)
        if math.isnan(dev_std) or dev_std == 0:
            self._prev_zscore = 0.0
            self._prev_close = c
            self._prev_open = o
            return None

        z = deviation / dev_std

        # ── ATR ──────────────────────────────────────────────────────────
        atr_val = atr(self.highs, self.lows, self.closes, self.ATR_PERIOD)
        if math.isnan(atr_val):
            atr_val = 0.0

        # ── Update RiskManager ───────────────────────────────────────────
        self.risk.update_portfolio(context["capital"], context["unrealized_pnl"])
        if atr_val > 0:
            self.risk.update_price(h, l, atr_val)

        # ── EXIT LOGIC ───────────────────────────────────────────────────
        if pos != 0:
            # Mean reversion target: price crosses back to VWAP
            if pos > 0 and c >= current_vwap:
                self.risk.clear_position()
                self._prev_zscore = z
                self._prev_close = c
                self._prev_open = o
                return Signal(
                    action="CLOSE", quantity=abs(pos),
                    reason=f"vwap_target: close {c:.2f} >= VWAP {current_vwap:.2f}",
                )
            if pos < 0 and c <= current_vwap:
                self.risk.clear_position()
                self._prev_zscore = z
                self._prev_close = c
                self._prev_open = o
                return Signal(
                    action="CLOSE", quantity=abs(pos),
                    reason=f"vwap_target: close {c:.2f} <= VWAP {current_vwap:.2f}",
                )

            # RiskManager exits
            exit_reason = self.risk.check_all_exits(c, idx, ts)
            if exit_reason:
                self.risk.clear_position()
                self._prev_zscore = z
                self._prev_close = c
                self._prev_open = o
                return Signal(
                    action="CLOSE", quantity=abs(pos),
                    reason=f"risk_exit: {exit_reason}",
                )

            self._prev_zscore = z
            self._prev_close = c
            self._prev_open = o
            return None

        # ── ENTRY LOGIC (flat) ───────────────────────────────────────────
        # Wait for enough bars into the day
        if self._day_bar_count < self.MIN_DAY_BARS:
            self._prev_zscore = z
            self._prev_close = c
            self._prev_open = o
            return None

        # LONG: Z was below -threshold, now confirmation candle (bullish close)
        if (self._prev_zscore < -self.ZSCORE_THRESHOLD
                and z > -self.ZSCORE_THRESHOLD
                and c > o):  # green candle = confirmation
            sl_price = self.risk.get_atr_stop_loss(c, atr_val, "BUY", 2.0) if atr_val > 0 else self.risk.get_stop_loss(c, "BUY")
            qty = self.risk.get_entry_quantity(c, sl_price)
            if qty > 0 and atr_val > 0:
                self.risk.record_entry(c, qty, "BUY", ts, idx, atr_val)
                self._prev_zscore = z
                self._prev_close = c
                self._prev_open = o
                return Signal(
                    action="BUY", quantity=qty, stop_loss=sl_price,
                    reason=f"zscore_long: Z={self._prev_zscore:.2f}→{z:.2f} VWAP={current_vwap:.2f}",
                )

        # SHORT: Z was above +threshold, now confirmation candle (bearish close)
        if (self._prev_zscore > self.ZSCORE_THRESHOLD
                and z < self.ZSCORE_THRESHOLD
                and c < o):  # red candle = confirmation
            sl_price = self.risk.get_atr_stop_loss(c, atr_val, "SELL", 2.0) if atr_val > 0 else self.risk.get_stop_loss(c, "SELL")
            qty = self.risk.get_entry_quantity(c, sl_price)
            if qty > 0 and atr_val > 0:
                self.risk.record_entry(c, qty, "SELL", ts, idx, atr_val)
                self._prev_zscore = z
                self._prev_close = c
                self._prev_open = o
                return Signal(
                    action="SELL", quantity=qty, stop_loss=sl_price,
                    reason=f"zscore_short: Z={self._prev_zscore:.2f}→{z:.2f} VWAP={current_vwap:.2f}",
                )

        self._prev_zscore = z
        self._prev_close = c
        self._prev_open = o
        return None


class ZScoreVwapV2(Strategy):
    """Z-Score VWAP V2 — |Z| > 3.0 with EMA confirmation + tighter trail.

    Only trades true 3-sigma events (99.7% of all price action is within this).
    Adds EMA(9) direction filter for additional confirmation.
    Uses 1x ATR Chandelier trail for tighter risk management.
    """

    ZSCORE_THRESHOLD = 3.0
    ZSCORE_STD_PERIOD = 50
    EMA_PERIOD = 9
    ATR_PERIOD = 14
    VOL_SMA_PERIOD = 20
    VOL_MULTIPLIER = 1.5
    MIN_DAY_BARS = 12

    @property
    def name(self) -> str:
        return "zscore_vwap"

    @property
    def version(self) -> str:
        return "2.0.0"

    def get_params(self) -> Dict[str, Any]:
        return {
            "zscore_threshold": self.ZSCORE_THRESHOLD,
            "zscore_std_period": self.ZSCORE_STD_PERIOD,
            "ema_period": self.EMA_PERIOD,
            "atr_period": self.ATR_PERIOD,
            "vol_sma_period": self.VOL_SMA_PERIOD,
            "vol_multiplier": self.VOL_MULTIPLIER,
            "min_day_bars": self.MIN_DAY_BARS,
        }

    def on_init(self, context: Dict[str, Any]) -> None:
        self.closes: list = []
        self.highs: list = []
        self.lows: list = []
        self.volumes: list = []

        self._vwap_cum_tp_vol = 0.0
        self._vwap_cum_vol = 0.0
        self._current_date: Optional[date] = None
        self._day_bar_count = 0
        self._deviations: list = []

        self._prev_zscore = 0.0
        self._prev_close = 0.0
        self._prev_open = 0.0

        self.risk = RiskManager(
            initial_capital=context["capital"],
            config=RiskConfig(
                risk_per_trade_pct=0.25,
                max_stop_loss_pct=5.0,
                use_trailing_stop=True,
                use_atr_trail=True,
                atr_trail_multiplier=1.0,   # Tight 1x ATR Chandelier
                use_breakeven_stop=True,
                breakeven_atr_trigger=0.8,
                use_time_exit=True,
                time_exit_bars=25,
                time_exit_min_profit_pct=0.15,
            ),
        )

    def _reset_vwap(self):
        self._vwap_cum_tp_vol = 0.0
        self._vwap_cum_vol = 0.0
        self._day_bar_count = 0

    def _update_vwap(self, h: float, l: float, c: float, v: float) -> float:
        tp = (h + l + c) / 3.0
        self._vwap_cum_tp_vol += tp * v
        self._vwap_cum_vol += v
        self._day_bar_count += 1
        if self._vwap_cum_vol == 0:
            return c
        return self._vwap_cum_tp_vol / self._vwap_cum_vol

    def on_bar(self, bar: Dict[str, Any], context: Dict[str, Any]) -> Optional[Signal]:
        c = bar["close"]
        o = bar["open"]
        h = bar["high"]
        l = bar["low"]
        v = bar["volume"]
        ts: datetime = bar["timestamp"]
        idx = context["current_bar_index"]
        pos = context["position"]

        # Day boundary
        bar_date = ts.date() if isinstance(ts, datetime) else ts
        if self._current_date is None or bar_date != self._current_date:
            self._current_date = bar_date
            self._reset_vwap()

        current_vwap = self._update_vwap(h, l, c, v)

        self.closes.append(c)
        self.highs.append(h)
        self.lows.append(l)
        self.volumes.append(v)

        deviation = c - current_vwap
        self._deviations.append(deviation)

        if len(self._deviations) < self.ZSCORE_STD_PERIOD:
            self._prev_zscore = 0.0
            self._prev_close = c
            self._prev_open = o
            return None

        dev_std = rolling_std(self._deviations, self.ZSCORE_STD_PERIOD)
        if math.isnan(dev_std) or dev_std == 0:
            self._prev_zscore = 0.0
            self._prev_close = c
            self._prev_open = o
            return None

        z = deviation / dev_std

        atr_val = atr(self.highs, self.lows, self.closes, self.ATR_PERIOD)
        if math.isnan(atr_val):
            atr_val = 0.0

        ema9 = ema(self.closes, self.EMA_PERIOD)
        vol_avg = sma(self.volumes, self.VOL_SMA_PERIOD)

        self.risk.update_portfolio(context["capital"], context["unrealized_pnl"])
        if atr_val > 0:
            self.risk.update_price(h, l, atr_val)

        # ── EXIT ──────────────────────────────────────────────────────────
        if pos != 0:
            if pos > 0 and c >= current_vwap:
                self.risk.clear_position()
                self._prev_zscore = z
                self._prev_close = c
                self._prev_open = o
                return Signal(action="CLOSE", quantity=abs(pos),
                              reason=f"vwap_target: Z={z:.2f}")
            if pos < 0 and c <= current_vwap:
                self.risk.clear_position()
                self._prev_zscore = z
                self._prev_close = c
                self._prev_open = o
                return Signal(action="CLOSE", quantity=abs(pos),
                              reason=f"vwap_target: Z={z:.2f}")

            exit_reason = self.risk.check_all_exits(c, idx, ts)
            if exit_reason:
                self.risk.clear_position()
                self._prev_zscore = z
                self._prev_close = c
                self._prev_open = o
                return Signal(action="CLOSE", quantity=abs(pos),
                              reason=f"risk_exit: {exit_reason}")

            self._prev_zscore = z
            self._prev_close = c
            self._prev_open = o
            return None

        # ── ENTRY ─────────────────────────────────────────────────────────
        if self._day_bar_count < self.MIN_DAY_BARS:
            self._prev_zscore = z
            self._prev_close = c
            self._prev_open = o
            return None

        volume_ok = (not math.isnan(vol_avg) and vol_avg > 0
                     and v > vol_avg * self.VOL_MULTIPLIER)

        # LONG: 3-sigma oversold, confirmation candle, EMA agreement
        if (self._prev_zscore < -self.ZSCORE_THRESHOLD
                and z > -self.ZSCORE_THRESHOLD
                and c > o                          # green confirmation
                and not math.isnan(ema9)
                and c > ema9                       # EMA9 turning up
                and volume_ok):
            sl_price = (self.risk.get_atr_stop_loss(c, atr_val, "BUY", 1.5)
                        if atr_val > 0
                        else self.risk.get_stop_loss(c, "BUY"))
            qty = self.risk.get_entry_quantity(c, sl_price)
            if qty > 0 and atr_val > 0:
                self.risk.record_entry(c, qty, "BUY", ts, idx, atr_val)
                self._prev_zscore = z
                self._prev_close = c
                self._prev_open = o
                return Signal(
                    action="BUY", quantity=qty, stop_loss=sl_price,
                    reason=f"zscore_v2_long: Z={self._prev_zscore:.2f}→{z:.2f}",
                )

        # SHORT: 3-sigma overbought, confirmation candle, EMA agreement
        if (self._prev_zscore > self.ZSCORE_THRESHOLD
                and z < self.ZSCORE_THRESHOLD
                and c < o                          # red confirmation
                and not math.isnan(ema9)
                and c < ema9                       # EMA9 turning down
                and volume_ok):
            sl_price = (self.risk.get_atr_stop_loss(c, atr_val, "SELL", 1.5)
                        if atr_val > 0
                        else self.risk.get_stop_loss(c, "SELL"))
            qty = self.risk.get_entry_quantity(c, sl_price)
            if qty > 0 and atr_val > 0:
                self.risk.record_entry(c, qty, "SELL", ts, idx, atr_val)
                self._prev_zscore = z
                self._prev_close = c
                self._prev_open = o
                return Signal(
                    action="SELL", quantity=qty, stop_loss=sl_price,
                    reason=f"zscore_v2_short: Z={self._prev_zscore:.2f}→{z:.2f}",
                )

        self._prev_zscore = z
        self._prev_close = c
        self._prev_open = o
        return None
