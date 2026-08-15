"""Deposit polling thread. Mirrors src/payments/monitor.js poll loop:
scan address feed, sum outputs to our address, dedupe by txid, mark paid at
required confirmations (BTC 3, LTC 1).
"""

import logging
import threading
import time

log = logging.getLogger("monitor")


class Monitor:
    def __init__(self, store, chain, confirmations):
        self.store = store
        self.chain = chain
        self.confirmations = confirmations  # {coin: int}
        self.interval = 30.0  # seconds between passes
        self._stop = threading.Event()

    def start(self):
        t = threading.Thread(target=self._run, daemon=True, name="monitor")
        t.start()
        return t

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            try:
                self._check_pending()
            except Exception as err:
                log.exception("pass failed")
            self._stop.wait(self.interval)

    def _check_pending(self):
        for order in self.store.list_orders(status="pending"):
            try:
                self._check_order(order)
            except Exception as err:
                log.exception("order=%s check failed", order["id"])

    def _check_order(self, order):
        txs = self.chain.address_full(order["coin"], order["address"])
        need_conf = self.confirmations.get(order["coin"], 1)
        processed = set(order["txids"])
        received = order["received"]
        best_conf = order["confirmations"]

        for tx in txs:
            txid = tx["hash"]
            if txid in processed:
                continue
            mine = [o for o in tx.get("outputs", []) if order["address"] in o.get("addresses", [])]
            if not mine:
                continue
            amount = sum(o["value"] for o in mine) / 1e8
            conf = tx.get("confirmations", 0)
            if conf < need_conf:
                continue
            processed.add(txid)
            received += amount
            best_conf = max(best_conf, conf)

        if not processed:
            return
        status = "paid" if received >= (order["amount"] or 0) else "underpaid"
        self.store.update_order(
            order["id"],
            status=status,
            txids=list(processed),
            received=round(received, 8),
            confirmations=best_conf,
        )
        if status != "pending":
            log.info("order=%s %s %s: received %s of %s (label=%s)",
                     order["id"], order["coin"], status, received, order["amount"], order["label"])
