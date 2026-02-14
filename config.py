"""
Central configuration for the algo trading backtest system.
All modules reference this for paths, API settings, and defaults.
"""
import os
from pathlib import Path

# ── Paths ──────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent
DATA_STORE_DIR = BASE_DIR / "data_store"
CACHE_DIR = DATA_STORE_DIR / "cache"
BACKTESTS_DIR = DATA_STORE_DIR / "backtests"
STRATEGIES_DIR = DATA_STORE_DIR / "strategies"

# Ensure directories exist
for d in [CACHE_DIR, BACKTESTS_DIR, STRATEGIES_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# ── OpenAlgo API ───────────────────────────────────────────────────────────
OPENALGO_API_KEY = os.getenv(
    "OPENALGO_API_KEY",
    "bd90d55ac8332cc9d3b48e5b72b98de1e46a06ccdf68810e921df84d2d63dfb0",
)
OPENALGO_HOST = os.getenv("OPENALGO_HOST", "http://127.0.0.1:5001")

# ── Backtest Defaults ──────────────────────────────────────────────────────
DEFAULT_INITIAL_CAPITAL = 100_000.0       # ₹1 Lakh default capital
DEFAULT_COMMISSION_PCT = 0.03             # 0.03% per trade (brokerage + charges)
DEFAULT_SLIPPAGE_PCT = 0.05              # 0.05% slippage assumption
MARKET_OPEN_HOUR = 9                      # IST 9:15 AM
MARKET_OPEN_MINUTE = 15
MARKET_CLOSE_HOUR = 15                    # IST 3:30 PM
MARKET_CLOSE_MINUTE = 30

# ── History API intervals (OpenAlgo format) ────────────────────────────────
VALID_INTERVALS = [
    "1m", "2m", "3m", "5m", "10m", "15m", "20m", "30m",
    "1h", "2h", "3h", "4h", "D", "W", "M",
]
