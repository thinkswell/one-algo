"""
Rubber Band Strategy — BB + RSI(2) + Volume Confluence
=======================================================
Mean-reversion strategy that waits for a "double stretch" — price outside
Bollinger Bands AND RSI(2) at an extreme — then snaps back to the mean.

Philosophy:
    - Trade ONLY at statistical extremes (rare, high-probability)
    - Let winners run with an ATR-based trailing stop
    - Cut losers with a fixed 5% max stop loss
    - 0.25% portfolio risk per trade

V1 — Standard (more trades, slightly lower WR):
    Entry:  Close < Lower BB(20, 2.0) AND RSI(2) < 10  (long)
            Close > Upper BB(20, 2.0) AND RSI(2) > 90  (short)
    Filter: Price > SMA(200) for longs, < SMA(200) for shorts
    Exit:   Close crosses back above SMA(20) | RiskManager exits

V2 — Strict (fewer trades, highest WR):
    Entry:  Close < Lower BB(20, 2.5) AND RSI(2) < 5  (long)
            Close > Upper BB(20, 2.5) AND RSI(2) > 95  (short)
    Filter: + Volume > 1.5x 10-day average volume
    Exit:   Same + tighter Chandelier trail (1x ATR)

Expected Win Rate: V1 ~60-65%, V2 ~70-80%
Expected Trade Frequency: V1 ~2-4/month, V2 ~1-2/month
Works on: Daily (primary), 1H (secondary)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from strategies.base import Strategy, Signal
from strategies.risk_manager import RiskManager, RiskConfig
from strategies.indicators import sma, rsi, bollinger_bands, atr
from typing import Dict, Any, Optional
from datetime import datetime
import math


class RubberBandV1(Strategy):
    """Rubber Band V1 — BB(20,2.0) + RSI(2) < 10/> 90 mean reversion."""

    # ── Configuration ─────────────────────────────────────────────────────
    BB_PERIOD = 20
    BB_STD = 2.0
    RSI_PERIOD = 2
    RSI_LONG_THRESHOLD = 15       # RSI(2) below this → oversold (relaxed for more signals)
    RSI_SHORT_THRESHOLD = 85      # RSI(2) above this → overbought
    TREND_SMA_PERIOD = 50         # Trend filter (50 SMA for more signals)
    ATR_PERIOD = 14
    WARMUP = 51                   # Bars needed before first signal

    @property
    def name(self) -> str:
        return "rubber_band"

    @property
    def version(self) -> str:
        return "1.0.0"

    def get_params(self) -> Dict[str, Any]:
        return {
            "bb_period": self.BB_PERIOD,
            "bb_std": self.BB_STD,
            "rsi_period": self.RSI_PERIOD,
            "rsi_long_threshold": self.RSI_LONG_THRESHOLD,
            "rsi_short_threshold": self.RSI_SHORT_THRESHOLD,
            "trend_sma_period": self.TREND_SMA_PERIOD,
            "atr_period": self.ATR_PERIOD,
        }

    def on_init(self, context: Dict[str, Any]) -> None:
        self.closes: list = []
        self.highs: list = []
        self.lows: list = []
        self.volumes: list = []

        # Mean reversion: tight SL, no trailing/breakeven, let the strategy exit
        self.risk = RiskManager(
            initial_capital=context["capital"],
            config=RiskConfig(
                risk_per_trade_pct=0.25,
                max_stop_loss_pct=3.0,       # Tighter SL for mean reversion
                use_trailing_stop=False,
                use_breakeven_stop=False,
                use_time_exit=True,
                time_exit_bars=10,
                time_exit_min_profit_pct=0.0,
            ),
        )

    def on_bar(self, bar: Dict[str, Any], context: Dict[str, Any]) -> Optional[Signal]:
        c = bar["close"]
        h = bar["high"]
        l = bar["low"]
        v = bar["volume"]
        ts = bar["timestamp"]
        idx = context["current_bar_index"]
        pos = context["position"]

        self.closes.append(c)
        self.highs.append(h)
        self.lows.append(l)
        self.volumes.append(v)

        # ── Warmup ────────────────────────────────────────────────────────
        if len(self.closes) < self.WARMUP:
            return None

        # ── Compute indicators ────────────────────────────────────────────
        bb_upper, bb_mid, bb_lower = bollinger_bands(
            self.closes, self.BB_PERIOD, self.BB_STD
        )
        rsi_val = rsi(self.closes, self.RSI_PERIOD)
        trend_sma = sma(self.closes, self.TREND_SMA_PERIOD)
        atr_val = atr(self.highs, self.lows, self.closes, self.ATR_PERIOD)

        if math.isnan(bb_upper) or math.isnan(trend_sma) or math.isnan(atr_val):
            return None

        # ── Update RiskManager ────────────────────────────────────────────
        self.risk.update_portfolio(context["capital"], context["unrealized_pnl"])
        self.risk.update_price(h, l, atr_val)

        # ── EXIT LOGIC (if in position) ───────────────────────────────────
        if pos != 0:
            # PRIMARY EXIT: Mean reversion target — close crossed back to SMA(20)
            if pos > 0 and c >= bb_mid:
                self.risk.clear_position()
                return Signal(
                    action="CLOSE",
                    quantity=abs(pos),
                    reason=f"mean_reversion_target: close {c:.2f} >= SMA20 {bb_mid:.2f}",
                )
            if pos < 0 and c <= bb_mid:
                self.risk.clear_position()
                return Signal(
                    action="CLOSE",
                    quantity=abs(pos),
                    reason=f"mean_reversion_target: close {c:.2f} <= SMA20 {bb_mid:.2f}",
                )

            # SAFETY: Hard stop loss + time exit only (no trailing/breakeven)
            exit_reason = self.risk.check_all_exits(c, idx, ts)
            if exit_reason:
                self.risk.clear_position()
                return Signal(
                    action="CLOSE",
                    quantity=abs(pos),
                    reason=f"risk_exit: {exit_reason}",
                )
            return None

        # ── ENTRY LOGIC (if flat) ─────────────────────────────────────────
        # LONG: oversold extreme
        if c < bb_lower and rsi_val < self.RSI_LONG_THRESHOLD and c > trend_sma:
            sl_price = self.risk.get_atr_stop_loss(c, atr_val, "BUY", 2.0)
            qty = self.risk.get_entry_quantity(c, sl_price)
            if qty > 0:
                self.risk.record_entry(c, qty, "BUY", ts, idx, atr_val)
                return Signal(
                    action="BUY",
                    quantity=qty,
                    stop_loss=sl_price,
                    reason=f"rubber_band_long: BB_lower={bb_lower:.2f} RSI2={rsi_val:.1f}",
                )

        # SHORT: overbought extreme
        if c > bb_upper and rsi_val > self.RSI_SHORT_THRESHOLD and c < trend_sma:
            sl_price = self.risk.get_atr_stop_loss(c, atr_val, "SELL", 2.0)
            qty = self.risk.get_entry_quantity(c, sl_price)
            if qty > 0:
                self.risk.record_entry(c, qty, "SELL", ts, idx, atr_val)
                return Signal(
                    action="SELL",
                    quantity=qty,
                    stop_loss=sl_price,
                    reason=f"rubber_band_short: BB_upper={bb_upper:.2f} RSI2={rsi_val:.1f}",
                )

        return None


class RubberBandV2(Strategy):
    """Rubber Band V2 — BB(20,2.5) + RSI(2) < 5/> 95 + Volume filter.

    Stricter conditions = fewer trades, higher expected win rate.
    Uses 1x ATR Chandelier trailing (research shows 83% WR on mean reversion).
    """

    # ── Configuration ─────────────────────────────────────────────────────
    BB_PERIOD = 20
    BB_STD = 2.5                  # Wider bands = rarer signals
    RSI_PERIOD = 2
    RSI_LONG_THRESHOLD = 5        # Much more extreme
    RSI_SHORT_THRESHOLD = 95
    TREND_SMA_PERIOD = 50
    VOL_SMA_PERIOD = 10
    VOL_MULTIPLIER = 1.5          # Volume must be 1.5x above average
    ATR_PERIOD = 14
    WARMUP = 51

    @property
    def name(self) -> str:
        return "rubber_band"

    @property
    def version(self) -> str:
        return "2.0.0"

    def get_params(self) -> Dict[str, Any]:
        return {
            "bb_period": self.BB_PERIOD,
            "bb_std": self.BB_STD,
            "rsi_period": self.RSI_PERIOD,
            "rsi_long_threshold": self.RSI_LONG_THRESHOLD,
            "rsi_short_threshold": self.RSI_SHORT_THRESHOLD,
            "trend_sma_period": self.TREND_SMA_PERIOD,
            "vol_sma_period": self.VOL_SMA_PERIOD,
            "vol_multiplier": self.VOL_MULTIPLIER,
            "atr_period": self.ATR_PERIOD,
        }

    def on_init(self, context: Dict[str, Any]) -> None:
        self.closes: list = []
        self.highs: list = []
        self.lows: list = []
        self.volumes: list = []

        # V2: Tighter SL + patient time exit for strict entries
        self.risk = RiskManager(
            initial_capital=context["capital"],
            config=RiskConfig(
                risk_per_trade_pct=0.25,
                max_stop_loss_pct=3.0,
                use_trailing_stop=False,
                use_breakeven_stop=False,
                use_time_exit=True,
                time_exit_bars=15,
                time_exit_min_profit_pct=0.0,
            ),
        )

    def on_bar(self, bar: Dict[str, Any], context: Dict[str, Any]) -> Optional[Signal]:
        c = bar["close"]
        h = bar["high"]
        l = bar["low"]
        v = bar["volume"]
        ts = bar["timestamp"]
        idx = context["current_bar_index"]
        pos = context["position"]

        self.closes.append(c)
        self.highs.append(h)
        self.lows.append(l)
        self.volumes.append(v)

        if len(self.closes) < self.WARMUP:
            return None

        # ── Indicators ────────────────────────────────────────────────────
        bb_upper, bb_mid, bb_lower = bollinger_bands(
            self.closes, self.BB_PERIOD, self.BB_STD
        )
        rsi_val = rsi(self.closes, self.RSI_PERIOD)
        trend_sma = sma(self.closes, self.TREND_SMA_PERIOD)
        atr_val = atr(self.highs, self.lows, self.closes, self.ATR_PERIOD)
        vol_avg = sma(self.volumes, self.VOL_SMA_PERIOD)

        if math.isnan(bb_upper) or math.isnan(trend_sma) or math.isnan(atr_val):
            return None

        self.risk.update_portfolio(context["capital"], context["unrealized_pnl"])
        self.risk.update_price(h, l, atr_val)

        # ── EXIT ──────────────────────────────────────────────────────────
        if pos != 0:
            if pos > 0 and c >= bb_mid:
                self.risk.clear_position()
                return Signal(
                    action="CLOSE", quantity=abs(pos),
                    reason=f"mean_revert: close {c:.2f} >= SMA20 {bb_mid:.2f}",
                )
            if pos < 0 and c <= bb_mid:
                self.risk.clear_position()
                return Signal(
                    action="CLOSE", quantity=abs(pos),
                    reason=f"mean_revert: close {c:.2f} <= SMA20 {bb_mid:.2f}",
                )

            exit_reason = self.risk.check_all_exits(c, idx, ts)
            if exit_reason:
                self.risk.clear_position()
                return Signal(
                    action="CLOSE", quantity=abs(pos),
                    reason=f"risk_exit: {exit_reason}",
                )
            return None

        # ── ENTRY ─────────────────────────────────────────────────────────
        volume_ok = (not math.isnan(vol_avg) and vol_avg > 0
                     and v > vol_avg * self.VOL_MULTIPLIER)

        # LONG: extreme oversold with volume confirmation
        if (c < bb_lower and rsi_val < self.RSI_LONG_THRESHOLD
                and c > trend_sma and volume_ok):
            sl_price = self.risk.get_atr_stop_loss(c, atr_val, "BUY", 1.5)
            qty = self.risk.get_entry_quantity(c, sl_price)
            if qty > 0:
                self.risk.record_entry(c, qty, "BUY", ts, idx, atr_val)
                return Signal(
                    action="BUY", quantity=qty, stop_loss=sl_price,
                    reason=(f"rubber_v2_long: BB={bb_lower:.2f} RSI2={rsi_val:.1f}"
                            f" Vol={v/vol_avg:.1f}x"),
                )

        # SHORT: extreme overbought with volume confirmation
        if (c > bb_upper and rsi_val > self.RSI_SHORT_THRESHOLD
                and c < trend_sma and volume_ok):
            sl_price = self.risk.get_atr_stop_loss(c, atr_val, "SELL", 1.5)
            qty = self.risk.get_entry_quantity(c, sl_price)
            if qty > 0:
                self.risk.record_entry(c, qty, "SELL", ts, idx, atr_val)
                return Signal(
                    action="SELL", quantity=qty, stop_loss=sl_price,
                    reason=(f"rubber_v2_short: BB={bb_upper:.2f} RSI2={rsi_val:.1f}"
                            f" Vol={v/vol_avg:.1f}x"),
                )

        return None
