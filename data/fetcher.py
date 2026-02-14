"""Historical data fetcher – calls OpenAlgo /api/v1/history endpoint and caches results locally."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Union

import pandas as pd
import requests

# Import project-wide config
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import OPENALGO_API_KEY, OPENALGO_HOST, CACHE_DIR, VALID_INTERVALS

logger = logging.getLogger(__name__)

# Column schema for the returned DataFrame
_OHLCV_COLUMNS = ["timestamp", "open", "high", "low", "close", "volume", "oi"]


class FetcherError(Exception):
    """Raised when a data-fetch operation fails."""


class HistoricalDataFetcher:
    """Fetches OHLCV data from OpenAlgo's ``/api/v1/history`` endpoint.

    Results are cached as CSV files so repeated requests for the same
    (symbol, exchange, interval, date-range) are served from disk.

    Parameters
    ----------
    api_key : str, optional
        OpenAlgo API key.  Falls back to ``config.OPENALGO_API_KEY``.
    host : str, optional
        OpenAlgo server URL.  Falls back to ``config.OPENALGO_HOST``.
    cache_dir : Path | str, optional
        Directory for cached CSV files.  Falls back to ``config.CACHE_DIR``.
    timeout : int
        HTTP request timeout in seconds (default 30).
    """

    _HISTORY_ENDPOINT = "/api/v1/history"

    def __init__(
        self,
        api_key: Optional[str] = None,
        host: Optional[str] = None,
        cache_dir: Optional[Union[str, Path]] = None,
        timeout: int = 30,
    ) -> None:
        self.api_key = api_key or OPENALGO_API_KEY
        self.host = (host or OPENALGO_HOST).rstrip("/")
        self.cache_dir = Path(cache_dir or CACHE_DIR).resolve()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.timeout = timeout

    # ── public API ─────────────────────────────────────────────────────────

    def fetch(
        self,
        symbol: str,
        exchange: str,
        interval: str,
        start_date: str,
        end_date: str,
        use_cache: bool = True,
    ) -> pd.DataFrame:
        """Fetch OHLCV data for a symbol.

        Parameters
        ----------
        symbol : str
            Trading symbol, e.g. ``"SBIN"``.
        exchange : str
            Exchange code, e.g. ``"NSE"``.
        interval : str
            Candle interval – must be one of :pydata:`config.VALID_INTERVALS`.
        start_date : str
            Start date in ``YYYY-MM-DD`` format.
        end_date : str
            End date in ``YYYY-MM-DD`` format.
        use_cache : bool
            If ``True`` (default), return cached data when available and
            write new fetches to cache.

        Returns
        -------
        pd.DataFrame
            Columns: ``[timestamp, open, high, low, close, volume, oi]``.
            ``timestamp`` is a timezone-aware UTC :class:`~datetime.datetime`;
            the rest are ``float64``.

        Raises
        ------
        ValueError
            If *interval* is invalid or dates are malformed.
        FetcherError
            If the API call fails or returns an error status.
        """
        # 1. Validate inputs
        self._validate_interval(interval)
        self._validate_dates(start_date, end_date)

        # 2. Build cache key
        cache_key = self._cache_key(symbol, exchange, interval, start_date, end_date)
        cache_path = self.cache_dir / f"{cache_key}.csv"

        # 3. Try cache
        if use_cache and cache_path.is_file():
            logger.info("Cache hit: %s", cache_path.name)
            return self._read_cache(cache_path)

        # 4. Call API
        logger.info(
            "Fetching %s:%s interval=%s from %s to %s",
            exchange, symbol, interval, start_date, end_date,
        )
        df = self._call_api(symbol, exchange, interval, start_date, end_date)

        # 5. Write to cache
        if use_cache and not df.empty:
            df.to_csv(cache_path, index=False, encoding="utf-8")
            logger.info("Cached %d rows → %s", len(df), cache_path.name)

        return df

    def clear_cache(self, symbol: Optional[str] = None) -> int:
        """Remove cached CSV files.

        Parameters
        ----------
        symbol : str, optional
            If provided, only files whose name contains this symbol are removed.
            Otherwise **all** cache files are deleted.

        Returns
        -------
        int
            Number of files deleted.
        """
        count = 0
        for path in self.cache_dir.glob("*.csv"):
            if symbol is None or f"_{symbol}_" in path.stem or path.stem.startswith(f"{symbol}_"):
                path.unlink()
                logger.debug("Deleted cache file %s", path.name)
                count += 1
        logger.info("Cleared %d cache file(s)%s", count, f" for {symbol}" if symbol else "")
        return count

    def list_cached(self) -> List[str]:
        """Return a sorted list of cached file stems (without ``.csv`` extension)."""
        return sorted(p.stem for p in self.cache_dir.glob("*.csv") if p.is_file())

    # ── private helpers ────────────────────────────────────────────────────

    @staticmethod
    def _cache_key(
        symbol: str, exchange: str, interval: str, start_date: str, end_date: str
    ) -> str:
        """Build a human-readable, filesystem-safe cache filename (no extension)."""
        return f"{exchange}_{symbol}_{interval}_{start_date}_to_{end_date}"

    @staticmethod
    def _validate_interval(interval: str) -> None:
        if interval not in VALID_INTERVALS:
            raise ValueError(
                f"Invalid interval '{interval}'. Must be one of {VALID_INTERVALS}"
            )

    @staticmethod
    def _validate_dates(start_date: str, end_date: str) -> None:
        """Ensure dates are valid ``YYYY-MM-DD`` and start <= end."""
        try:
            sd = datetime.strptime(start_date, "%Y-%m-%d")
            ed = datetime.strptime(end_date, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError(
                f"Dates must be in YYYY-MM-DD format. Got start='{start_date}', end='{end_date}'"
            ) from exc
        if sd > ed:
            raise ValueError(
                f"start_date ({start_date}) is after end_date ({end_date})"
            )

    def _call_api(
        self,
        symbol: str,
        exchange: str,
        interval: str,
        start_date: str,
        end_date: str,
    ) -> pd.DataFrame:
        """Make the HTTP POST to OpenAlgo and return a cleaned DataFrame."""
        url = f"{self.host}{self._HISTORY_ENDPOINT}"
        payload = {
            "apikey": self.api_key,
            "symbol": symbol,
            "exchange": exchange,
            "interval": interval,
            "start_date": start_date,
            "end_date": end_date,
        }

        try:
            resp = requests.post(url, json=payload, timeout=self.timeout)
            resp.raise_for_status()
        except requests.ConnectionError as exc:
            raise FetcherError(
                f"Cannot connect to OpenAlgo at {self.host}. Is the server running?"
            ) from exc
        except requests.Timeout as exc:
            raise FetcherError(
                f"Request to {url} timed out after {self.timeout}s."
            ) from exc
        except requests.HTTPError as exc:
            raise FetcherError(
                f"HTTP {resp.status_code} from {url}: {resp.text[:500]}"
            ) from exc

        body = resp.json()

        # OpenAlgo wraps data under {"status": "success", "data": [...]}
        status = body.get("status", "")
        if status != "success":
            msg = body.get("message", body.get("error", "Unknown API error"))
            raise FetcherError(f"OpenAlgo API error (status={status}): {msg}")

        raw_data = body.get("data")
        if not raw_data:
            logger.warning("API returned empty data for %s:%s", exchange, symbol)
            return pd.DataFrame(columns=_OHLCV_COLUMNS)

        return self._parse_response(raw_data)

    @staticmethod
    def _parse_response(raw_data: list) -> pd.DataFrame:
        """Convert the raw list-of-dicts API response into a typed DataFrame."""
        df = pd.DataFrame(raw_data, columns=_OHLCV_COLUMNS)

        # Convert epoch seconds → datetime (UTC)
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="s", utc=True)

        # Ensure numeric types
        for col in ("open", "high", "low", "close", "volume", "oi"):
            df[col] = pd.to_numeric(df[col], errors="coerce")

        # Sort chronologically
        df.sort_values("timestamp", inplace=True)
        df.reset_index(drop=True, inplace=True)

        return df

    @staticmethod
    def _read_cache(path: Path) -> pd.DataFrame:
        """Read a previously cached CSV and restore dtypes."""
        df = pd.read_csv(path, encoding="utf-8")
        if "timestamp" in df.columns:
            df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        for col in ("open", "high", "low", "close", "volume", "oi"):
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")
        return df

    def __repr__(self) -> str:
        return (
            f"HistoricalDataFetcher(host={self.host!r}, "
            f"cache_dir={self.cache_dir!r})"
        )
