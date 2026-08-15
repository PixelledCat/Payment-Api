"""Fiat conversion rates for BTC/LTC via CoinGecko (free, no API key).

Cached in memory for 5 minutes; on failure returns {} so callers degrade
gracefully (orders still work, just without fiat amounts).
"""

import json
import threading
import time
import urllib.request

_CACHE_TTL = 300  # seconds
_URL = "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin,litecoin&vs_currencies=usd,eur"

_lock = threading.Lock()
_cache = {"ts": 0.0, "rates": {}}


def get_rates(force=False):
    """Return {coin: {usd: float, eur: float}}; {} on any failure."""
    now = time.time()
    with _lock:
        if not force and _cache["rates"] and now - _cache["ts"] < _CACHE_TTL:
            return _cache["rates"]
    try:
        req = urllib.request.Request(_URL, headers={"User-Agent": "stellar-payment-api/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read())
        rates = {
            "BTC": {"usd": float(data["bitcoin"]["usd"]), "eur": float(data["bitcoin"]["eur"])},
            "LTC": {"usd": float(data["litecoin"]["usd"]), "eur": float(data["litecoin"]["eur"])},
        }
        with _lock:
            _cache.update(ts=time.time(), rates=rates)
        return rates
    except Exception:
        return {}
