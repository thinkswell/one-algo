"""
Chartink Scanner — Auto-fetch Tight Action Stock Candidates
============================================================
Fetches stocks matching tight-action criteria from Chartink.com.

Chartink is India's most popular stock screener. It exposes a
POST endpoint that returns matching stocks for any scan query.

This module provides:
    1. Pre-built scan queries for Manas Arora tight action criteria
    2. Custom scan URL support (paste your own Chartink screener URL)
    3. Result parsing into a clean watchlist format

SCAN CRITERIA (Tight Action):
    - Close > ₹30 (avoid sick companies)
    - Close > 50 EMA (uptrend)
    - Daily range < 2% today AND yesterday (tight action 2+ days)
    - Volume today < average volume (volume drying up)

HOW TO USE:
    Option A: Use the pre-built scan (no setup needed)
        scanner = ChartinkScanner()
        stocks = scanner.scan_tight_action()

    Option B: Use YOUR saved Chartink scan URL
        scanner = ChartinkScanner()
        stocks = scanner.scan_from_url("https://chartink.com/screener/your-scan-name")

    Option C: Use a custom scan clause
        scanner = ChartinkScanner()
        stocks = scanner.scan_custom("( {cash} ( latest close > 30 ) )")

NOTE: Chartink may require you to be logged in for some scans.
      If you get empty results, try Option B with a saved scan URL.
"""

import sys
import re
from pathlib import Path
from typing import Dict, Any, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    import requests
    from bs4 import BeautifulSoup
    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False


# ═══════════════════════════════════════════════════════════════════════════════
# PRE-BUILT SCAN QUERIES
# ═══════════════════════════════════════════════════════════════════════════════

# Manas Arora Tight Action Scan
# - Cash segment only
# - Close > ₹30
# - In uptrend (close > 50 EMA)
# - Today's range < 2% AND yesterday's range < 2% (tight action)
# - Today's volume < 20-day avg volume (volume drying up)
TIGHT_ACTION_SCAN = (
    "( {cash} ( latest close > 30 ) AND "
    "( latest close > latest ema( close,50 ) ) AND "
    "( ( ( latest high - latest low ) / latest close * 100 ) < 2 ) AND "
    "( ( ( 1 day ago high - 1 day ago low ) / 1 day ago close * 100 ) < 2 ) AND "
    "( latest volume < latest sma( volume,20 ) ) )"
)

# Tighter version: 3 days of tight action, stronger uptrend
TIGHT_ACTION_STRICT_SCAN = (
    "( {cash} ( latest close > 50 ) AND "
    "( latest close > latest ema( close,50 ) ) AND "
    "( latest close > latest ema( close,200 ) ) AND "
    "( ( ( latest high - latest low ) / latest close * 100 ) < 1.5 ) AND "
    "( ( ( 1 day ago high - 1 day ago low ) / 1 day ago close * 100 ) < 1.5 ) AND "
    "( ( ( 2 days ago high - 2 days ago low ) / 2 days ago close * 100 ) < 2 ) AND "
    "( latest volume < latest sma( volume,20 ) * 0.7 ) )"
)

# Breakout candidates: tight action + today showing volume surge
BREAKOUT_READY_SCAN = (
    "( {cash} ( latest close > 30 ) AND "
    "( latest close > latest ema( close,50 ) ) AND "
    "( ( ( 1 day ago high - 1 day ago low ) / 1 day ago close * 100 ) < 2 ) AND "
    "( ( ( 2 days ago high - 2 days ago low ) / 2 days ago close * 100 ) < 2 ) AND "
    "( latest volume > latest sma( volume,20 ) * 1.5 ) AND "
    "( latest close > 1 day ago high ) )"
)


# ═══════════════════════════════════════════════════════════════════════════════
# CHARTINK SCANNER
# ═══════════════════════════════════════════════════════════════════════════════

class ChartinkScanner:
    """Fetch stock candidates from Chartink screener.

    Chartink.com uses a CSRF-protected POST endpoint.
    We create a session, grab the CSRF token, then query.
    """

    BASE_URL = "https://chartink.com"
    SCAN_URL = f"{BASE_URL}/screener/process"

    def __init__(self):
        if not HAS_DEPS:
            raise ImportError(
                "Chartink scanner requires 'requests' and 'beautifulsoup4'. "
                "Install with: pip install requests beautifulsoup4"
            )
        self.session = requests.Session()
        self._csrf_token: Optional[str] = None

    def _get_csrf_token(self) -> str:
        """Fetch CSRF token from Chartink homepage."""
        if self._csrf_token:
            return self._csrf_token

        try:
            resp = self.session.get(
                f"{self.BASE_URL}/screener",
                timeout=15,
                headers={
                    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                                   "AppleWebKit/537.36 (KHTML, like Gecko) "
                                   "Chrome/120.0.0.0 Safari/537.36"),
                },
            )
            resp.raise_for_status()
        except Exception as e:
            raise ConnectionError(f"Cannot connect to Chartink: {e}")

        soup = BeautifulSoup(resp.text, "html.parser")
        meta = soup.find("meta", attrs={"name": "csrf-token"})
        if meta and meta.get("content"):
            self._csrf_token = meta["content"]
            return self._csrf_token

        # Fallback: try finding in input fields
        inp = soup.find("input", attrs={"name": "_token"})
        if inp and inp.get("value"):
            self._csrf_token = inp["value"]
            return self._csrf_token

        raise ValueError("Could not find CSRF token on Chartink. Site may have changed.")

    def _run_scan(self, scan_clause: str) -> List[Dict[str, Any]]:
        """Execute a scan query and return parsed results."""
        csrf = self._get_csrf_token()

        headers = {
            "X-CSRF-TOKEN": csrf,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "X-Requested-With": "XMLHttpRequest",
            "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/120.0.0.0 Safari/537.36"),
            "Referer": f"{self.BASE_URL}/screener",
        }

        data = {
            "scan_clause": scan_clause,
            "with_page": 1,
        }

        try:
            resp = self.session.post(
                self.SCAN_URL, data=data, headers=headers, timeout=30,
            )
            resp.raise_for_status()
        except Exception as e:
            raise ConnectionError(f"Chartink scan failed: {e}")

        result = resp.json()
        return self._parse_results(result)

    def _parse_results(self, raw: Dict) -> List[Dict[str, Any]]:
        """Parse Chartink JSON response into clean stock list."""
        stocks = []

        # Chartink returns {"data": [[nsecode, bsecode, name, close, %, vol, ...], ...]}
        data_list = raw.get("data", [])

        for row in data_list:
            if not row or len(row) < 4:
                continue

            # Extract fields (Chartink column order varies by scan)
            # Typical: [nsecode, bsecode, per_chg, close, volume, ...]
            stock = {
                "nsecode": str(row[0]).strip() if row[0] else "",
                "bsecode": str(row[1]).strip() if len(row) > 1 else "",
                "name": "",
                "close": 0.0,
                "per_chg": 0.0,
                "volume": 0,
            }

            # Try to extract numeric fields
            for i, val in enumerate(row[2:], start=2):
                try:
                    num = float(str(val).replace(",", ""))
                    if i == 2:
                        stock["per_chg"] = num
                    elif i == 3:
                        stock["close"] = num
                    elif i == 4:
                        stock["volume"] = int(num)
                except (ValueError, TypeError):
                    if isinstance(val, str) and len(val) > 2:
                        stock["name"] = val

            if stock["nsecode"]:
                stocks.append(stock)

        return stocks

    # ── Public scan methods ───────────────────────────────────────────────

    def scan_tight_action(self, strict: bool = False) -> List[Dict[str, Any]]:
        """Scan for Manas Arora tight-action stocks.

        Args:
            strict: If True, use the stricter 3-day tight action scan.

        Returns:
            List of stock dicts: [{nsecode, close, per_chg, volume}, ...]
        """
        clause = TIGHT_ACTION_STRICT_SCAN if strict else TIGHT_ACTION_SCAN
        return self._run_scan(clause)

    def scan_breakout_ready(self) -> List[Dict[str, Any]]:
        """Scan for stocks that had tight action and are now breaking out.

        These are stocks that were tight for 2 days and TODAY have:
        - Volume surge (>1.5x average)
        - Close above previous day's high
        """
        return self._run_scan(BREAKOUT_READY_SCAN)

    def scan_custom(self, scan_clause: str) -> List[Dict[str, Any]]:
        """Run a custom Chartink scan clause.

        Use Chartink's scan builder to create your query, then paste it here.
        """
        return self._run_scan(scan_clause)

    def scan_from_url(self, url: str) -> List[Dict[str, Any]]:
        """Scan using a saved Chartink screener URL.

        Example: scan_from_url("https://chartink.com/screener/tight-action-vcp")
        """
        # Extract scan name from URL
        match = re.search(r'/screener/(.+?)(?:\?|$)', url)
        if not match:
            raise ValueError(f"Invalid Chartink URL: {url}")

        scan_name = match.group(1)

        # Fetch the scan page to get the clause
        csrf = self._get_csrf_token()
        try:
            resp = self.session.get(
                f"{self.BASE_URL}/screener/{scan_name}",
                timeout=15,
                headers={
                    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                                   "AppleWebKit/537.36"),
                },
            )
            resp.raise_for_status()
        except Exception as e:
            raise ConnectionError(f"Cannot fetch scan page: {e}")

        # Extract scan clause from the page
        soup = BeautifulSoup(resp.text, "html.parser")

        # Chartink stores the clause in a hidden input or JS variable
        # Try hidden input first
        clause_input = soup.find("input", attrs={"id": "scan_clause"})
        if clause_input and clause_input.get("value"):
            return self._run_scan(clause_input["value"])

        # Try textarea
        clause_ta = soup.find("textarea", attrs={"id": "scan_clause"})
        if clause_ta and clause_ta.string:
            return self._run_scan(clause_ta.string.strip())

        # Try extracting from JS
        scripts = soup.find_all("script")
        for script in scripts:
            if script.string and "scan_clause" in (script.string or ""):
                match = re.search(r'scan_clause["\s:=]+(["\'])(.+?)\1', script.string)
                if match:
                    return self._run_scan(match.group(2))

        raise ValueError(
            f"Could not extract scan clause from {url}. "
            "Try using scan_custom() with the clause directly."
        )

    # ── Helpers ───────────────────────────────────────────────────────────

    def to_watchlist(self, stocks: List[Dict]) -> List[Dict[str, Any]]:
        """Convert Chartink results to watchlist format for the monitor.

        Returns list suitable for watchlist_monitor.py or daily_workflow.py.
        """
        watchlist = []
        for s in stocks:
            if not s.get("nsecode"):
                continue
            watchlist.append({
                "symbol": s["nsecode"],
                "exchange": "NSE",
                "range_low": 0,
                "range_high": float('inf'),
                "close": s.get("close", 0),
                "per_chg": s.get("per_chg", 0),
                "volume": s.get("volume", 0),
                "source": "chartink",
            })
        return watchlist
