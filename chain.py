"""BlockCypher client for address feeds (deposit detection).

Mirrors src/services/blockcypherService.js in StellarMM.
"""

import time
import urllib.parse
import urllib.request

_BASE = "https://api.blockcypher.com/v1/{coin}/main"
_COIN = {"BTC": "btc", "LTC": "ltc"}

_RETRY_WAIT = 1.0
_RETRIES = 4


class ChainError(RuntimeError):
    """Raised when a chain query fails after retries."""


def _get(path, token, params=None, retries=_RETRIES):
    url = path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    headers = {"User-Agent": "stellar-payment-api/1.0"}
    if token:
        headers["Token"] = token
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read()
        except Exception as err:  # network or 4xx/5xx
            last_err = err
            time.sleep(_RETRY_WAIT * (attempt + 1))
    raise ChainError(f"GET {url} failed: {last_err}")


class BlockCypher:
    def __init__(self, token=""):
        self.token = token

    def address_full(self, coin, address):
        """Return tx list for an address: [{hash, confirmations, outputs:[{addresses, value}]}]."""
        data = _get(f"{_BASE.format(coin=_COIN[coin.upper()])}/addrs/{address}/full", self.token)
        return json_loads(data).get("txs", [])


def json_loads(data):
    import json
    return json.loads(data)
