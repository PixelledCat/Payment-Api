"""Self-hosted crypto payment API (BTC, LTC).

POST /orders                       {coin, amount?, label?}   -> create order, fresh address
GET  /orders                       ?status=                  -> list (secrets never returned)
GET  /orders/{id}                                            -> order status
GET  /orders/{id}/secret                                     -> private key + mnemonic (your key)
POST /webhooks/{coin}              {address, hash, value}    -> notify a confirmed payment
GET  /health                                                 -> {ok}

Auth: Authorization: Bearer <API_TOKEN> on every request except /health.
"""

import json
import hmac
import logging
import logging.handlers
import os
import secrets
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import chain
import monitor
import rates
import store
import wallet

COINS = ("BTC", "LTC")
MAX_BODY_BYTES = 64 * 1024

log = logging.getLogger("api")


def setup_logging():
    """Timestamped logs to console + rotating file (logs/payment-api.log)."""
    log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
    os.makedirs(log_dir, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    fh = logging.handlers.RotatingFileHandler(
        os.path.join(log_dir, "payment-api.log"), maxBytes=5 * 1024 * 1024, backupCount=5
    )
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(fh)
    root.addHandler(sh)


def public_order(o):
    return {
        "id": o["id"],
        "coin": o["coin"],
        "address": o["address"],
        "amount": o["amount"],
        "label": o["label"],
        "status": o["status"],
        "received": o["received"],
        "confirmations": o["confirmations"],
        "txids": o["txids"],
        "created_at": o["created_at"],
        "updated_at": o["updated_at"],
        "rates": o.get("rates") or {},
    }


def _fiat_amount(body):
    """amount_usd/amount_eur -> coin amount via live rate. Returns (amount, rate) or error msg."""
    coin = (body.get("coin") or "").upper()
    for fiat in ("usd", "eur"):
        raw = body.get(f"amount_{fiat}")
        if raw is None:
            continue
        try:
            fiat_val = float(raw)
        except (TypeError, ValueError):
            return None, None, "amount_%s must be a number" % fiat
        if fiat_val <= 0:
            return None, None, "amount_%s must be positive" % fiat
        r = rates.get_rates().get(coin, {})
        if fiat not in r:
            return None, None, "no live %s rate for %s, retry in a minute" % (fiat.upper(), coin)
        return round(fiat_val / r[fiat], 8), r, None
    return None, None, None


class Handler(BaseHTTPRequestHandler):
    server_version = "PaymentAPI/1.0"

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
        self._log("%s %s -> %d", self.command, self.path, code)

    def _error(self, code, msg):
        self._send(code, {"error": msg})

    def _order_id(self):
        cur = getattr(self.server, "current_order", None)
        if cur:
            return cur
        parts = urllib.parse.urlparse(self.path).path.split("/")
        if len(parts) >= 3 and parts[1] == "orders":
            return parts[2]
        return "-"

    def _log(self, msg, *args, order_id=None):
        log.info("order=%s %s", order_id or self._order_id(), msg % args if args else msg)

    def _authed(self):
        auth = self.headers.get("Authorization", "")
        token = self.server.config["api_token"]
        return hmac.compare_digest(auth, f"Bearer {token}")

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > MAX_BODY_BYTES:
            self._error(413, "request body too large")
            return None
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def do_GET(self):
        if self.path == "/health":
            self._send(200, {"ok": True, "uptime": time.time() - self.server.started})
            return
        if not self._authed():
            self._error(401, "invalid token")
            return
        url = urllib.parse.urlparse(self.path)
        store_ = self.server.store
        if url.path == "/orders":
            q = urllib.parse.parse_qs(url.query)
            status = q.get("status", [""])[0] or None
            label = q.get("label", [""])[0] or None
            address = q.get("address", [""])[0] or None
            self._send(200, [public_order(o) for o in store_.list_orders(status, label, address)])
            return
        prefix = "/orders/"
        if url.path.startswith(prefix):
            parts = url.path[len(prefix):].split("/")
            order = store_.get_order(parts[0])
            if not order:
                self._error(404, "order not found")
                return
            self.server.current_order = order["id"]
            if len(parts) > 1 and parts[1] == "secret":
                self._send(200, order["secret"])
                return
            self._send(200, public_order(order))
            return
        self._error(404, "not found")

    def do_POST(self):
        if not self._authed():
            self._error(401, "invalid token")
            return
        url = urllib.parse.urlparse(self.path)
        store_ = self.server.store
        if url.path == "/orders":
            body = self._read_json()
            if body is None:
                return
            coin = (body.get("coin") or "").upper()
            if coin not in COINS:
                self._error(400, "coin must be BTC or LTC")
                return
            amount = body.get("amount")
            if amount is not None:
                try:
                    amount = float(amount)
                except (TypeError, ValueError):
                    self._error(400, "amount must be a number")
                    return
            rate = {}
            if amount is None:
                fiat_amount, rate, err = _fiat_amount(body)
                if err:
                    self._error(400, err)
                    return
                amount = fiat_amount
            label = (body.get("label") or "")[:200]
            w = wallet.generate_wallet(coin)
            order_id = secrets.token_hex(8)
            secret = {"mnemonic": w["mnemonic"], "private_key_wif": w["private_key_wif"]}
            store_.create_order(order_id, coin, w["address"], amount, label, json.dumps(secret), json.dumps(rate))
            self._log("created %s order amount=%s label=%r address=%s", coin, amount, label, w["address"])
            self._send(201, {
                "id": order_id,
                "coin": coin,
                "address": w["address"],
                "amount": amount,
                "label": label,
                "status": "pending",
                "received": 0.0,
                "confirmations": 0,
                "txids": [],
                "created_at": time.time(),
                "updated_at": time.time(),
                "rates": rate,
            })
            return
        prefix = "/webhooks/"
        if url.path.startswith(prefix):
            coin = url.path[len(prefix):].split("/")[0].upper()
            if coin not in COINS:
                self._error(400, "coin must be BTC or LTC")
                return
            body = self._read_json()
            if body is None:
                return
            order = store_.order_by_address(body.get("address", ""))
            if not order:
                self._error(404, "unknown address")
                return
            self.server.current_order = order["id"]
            txid = body.get("hash")
            if not isinstance(txid, str) or not txid.strip():
                self._error(400, "hash is required")
                return
            try:
                amount = float(body.get("value") or 0)
                confirmations = int(body.get("confirmations") or 0)
            except (TypeError, ValueError):
                self._error(400, "value and confirmations must be numbers")
                return
            if amount <= 0:
                self._error(400, "value must be positive")
                return
            if txid not in order["txids"]:
                txids = order["txids"] + [txid]
                status = "paid" if order["received"] + amount >= (order["amount"] or 0) else "underpaid"
                store_.update_order(
                    order["id"],
                    status=status,
                    txids=txids,
                    received=round(order["received"] + amount, 8),
                    confirmations=max(order["confirmations"], confirmations),
                )
                self._log("webhook %s: tx %s %s (%s)", coin, txid, amount, status)
            self._send(200, {"ok": True})
            return
        self._error(404, "not found")


def make_server(cfg):
    store_ = store.Store(cfg["db_path"], cfg["secret_key"])
    mon = monitor.Monitor(store_, chain.BlockCypher(cfg.get("blockcypher_token", "")), cfg["confirmations"])
    srv = ThreadingHTTPServer((cfg.get("host", "127.0.0.1"), cfg["port"]), Handler)
    srv.config = cfg
    srv.store = store_
    srv.monitor = mon
    srv.started = time.time()
    return srv, mon


def main():
    setup_logging()
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass

    def env(key, default=None):
        return os.environ.get(key, default)

    cfg = {
        "secret_key": env("SECRET_KEY", ""),
        "api_token": env("API_TOKEN", ""),
        "blockcypher_token": env("BLOCKCYPHER_TOKEN", ""),
        "port": int(env("PORT", "8000")),
        "db_path": env("DB_PATH", "payments.db"),
        "confirmations": {
            "BTC": int(env("BTC_CONFIRMATIONS", "3")),
            "LTC": int(env("LTC_CONFIRMATIONS", "1")),
        },
    }
    if not cfg["secret_key"] or not cfg["api_token"]:
        raise SystemExit("SECRET_KEY and API_TOKEN are required (copy .env.example to .env)")
    if len(cfg["secret_key"]) < 16:
        raise SystemExit("SECRET_KEY must be at least 16 chars")

    srv, mon = make_server(cfg)
    mon.start()
    host, port = srv.server_address
    log.info("listening on http://%s:%s (BTC conf %s, LTC conf %s)",
             host, port, cfg["confirmations"]["BTC"], cfg["confirmations"]["LTC"])
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        mon.stop()


if __name__ == "__main__":
    main()
