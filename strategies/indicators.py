"""
Shared Technical Indicator Functions
=====================================
Pure Python + minimal numpy indicators used across all strategies.
Each function takes raw price/volume arrays (lists or numpy arrays)
and returns scalar values or tuples.
"""

import math
from typing import List, Tuple, Optional


def sma(values: list, period: int) -> float:
    """Simple Moving Average of the last `period` values."""
    if len(values) < period or period <= 0:
        return float('nan')
    return sum(values[-period:]) / period


def ema(values: list, period: int) -> float:
    """Exponential Moving Average using Wilder-style smoothing."""
    if len(values) < period or period <= 0:
        return float('nan')
    k = 2.0 / (period + 1)
    ema_val = sum(values[:period]) / period  # seed with SMA
    for v in values[period:]:
        ema_val = v * k + ema_val * (1 - k)
    return ema_val


def rsi(closes: list, period: int = 14) -> float:
    """Relative Strength Index (Wilder smoothing).

    Returns 50.0 if insufficient data.
    """
    if len(closes) < period + 1:
        return 50.0

    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]

    # Seed: simple average of first `period` changes
    gains = [max(d, 0) for d in deltas[:period]]
    losses = [max(-d, 0) for d in deltas[:period]]
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period

    # Wilder smoothing for remaining
    for d in deltas[period:]:
        avg_gain = (avg_gain * (period - 1) + max(d, 0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-d, 0)) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def bollinger_bands(closes: list, period: int = 20,
                    num_std: float = 2.0) -> Tuple[float, float, float]:
    """Bollinger Bands: (upper, middle, lower).

    Returns (nan, nan, nan) if insufficient data.
    """
    if len(closes) < period:
        return (float('nan'), float('nan'), float('nan'))

    window = closes[-period:]
    middle = sum(window) / period
    variance = sum((c - middle) ** 2 for c in window) / period
    std = math.sqrt(variance)
    upper = middle + num_std * std
    lower = middle - num_std * std
    return (upper, middle, lower)


def atr(highs: list, lows: list, closes: list, period: int = 14) -> float:
    """Average True Range (SMA of True Range).

    Returns nan if insufficient data.
    """
    n = len(closes)
    if n < period + 1:
        return float('nan')

    true_ranges = []
    for i in range(1, n):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        true_ranges.append(tr)

    if len(true_ranges) < period:
        return float('nan')

    return sum(true_ranges[-period:]) / period


def vwap_intraday(highs: list, lows: list, closes: list,
                  volumes: list) -> float:
    """Cumulative VWAP from the beginning of the given series.

    Intended to be called with data from market open to current bar.
    Returns nan if no volume.
    """
    cum_tp_vol = 0.0
    cum_vol = 0.0
    for h, l, c, v in zip(highs, lows, closes, volumes):
        tp = (h + l + c) / 3.0
        cum_tp_vol += tp * v
        cum_vol += v

    if cum_vol == 0:
        return float('nan')
    return cum_tp_vol / cum_vol


def rolling_std(values: list, period: int) -> float:
    """Rolling standard deviation of the last `period` values."""
    if len(values) < period or period <= 0:
        return float('nan')
    window = values[-period:]
    mean = sum(window) / period
    variance = sum((v - mean) ** 2 for v in window) / period
    return math.sqrt(variance)


def zscore(value: float, values: list, period: int) -> float:
    """Z-Score of `value` relative to rolling mean/std of `values`.

    Z = (value - mean) / std
    """
    if len(values) < period:
        return 0.0
    window = values[-period:]
    mean = sum(window) / period
    variance = sum((v - mean) ** 2 for v in window) / period
    std = math.sqrt(variance)
    if std == 0:
        return 0.0
    return (value - mean) / std


def adx(highs: list, lows: list, closes: list, period: int = 14) -> float:
    """Average Directional Index (ADX).

    Returns 0.0 if insufficient data.
    """
    n = len(closes)
    if n < period * 2 + 1:
        return 0.0

    plus_dm = []
    minus_dm = []
    tr_list = []

    for i in range(1, n):
        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]

        pdm = up_move if (up_move > down_move and up_move > 0) else 0.0
        mdm = down_move if (down_move > up_move and down_move > 0) else 0.0
        plus_dm.append(pdm)
        minus_dm.append(mdm)

        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        tr_list.append(tr)

    if len(tr_list) < period:
        return 0.0

    # Wilder smoothing
    atr_val = sum(tr_list[:period]) / period
    plus_di_smooth = sum(plus_dm[:period]) / period
    minus_di_smooth = sum(minus_dm[:period]) / period

    dx_list = []
    for i in range(period, len(tr_list)):
        atr_val = (atr_val * (period - 1) + tr_list[i]) / period
        plus_di_smooth = (plus_di_smooth * (period - 1) + plus_dm[i]) / period
        minus_di_smooth = (minus_di_smooth * (period - 1) + minus_dm[i]) / period

        if atr_val == 0:
            continue
        plus_di = 100.0 * plus_di_smooth / atr_val
        minus_di = 100.0 * minus_di_smooth / atr_val

        di_sum = plus_di + minus_di
        if di_sum == 0:
            dx_list.append(0.0)
        else:
            dx_list.append(100.0 * abs(plus_di - minus_di) / di_sum)

    if len(dx_list) < period:
        return 0.0

    # ADX = smoothed DX
    adx_val = sum(dx_list[:period]) / period
    for dx in dx_list[period:]:
        adx_val = (adx_val * (period - 1) + dx) / period

    return adx_val
