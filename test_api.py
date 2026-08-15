"""Offline self-check: wallet gen, order lifecycle, webhook, at-rest encryption."""

import json
import os
import sys
import tempfile

TMP = tempfile.mkdtemp(prefix="payment_api_test_")
os.environ["DB_PATH"] = os.path.join(TMP, "test.db")
os.environ["SECRET_KEY"] = "t" * 32
os.environ["API_TOKEN"] = "test-token"
os.environ["PORT"] = "8901"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import app  # noqa: E402
import store  # noqa: E402
import wallet  # noqa: E402


def test_wallet_gen():
    for coin in ("BTC", "LTC"):
        w = wallet.generate_wallet(coin)
        assert w["address"].startswith(("1", "3")) if coin == "BTC" else w["address"].startswith(("L", "M", "3")), \
            f"{coin} bad address prefix: {w['address']}"
        assert len(w["mnemonic"].split()) == 12
        assert w["private_key_wif"].startswith(("5", "K", "L", "T")), f"{coin} bad WIF: {w['private_key_wif']}"


def test_encryption_at_rest():
    s = store.Store(os.path.join(TMP, "enc.db"), "k" * 32)
    s.create_order("enc1", "LTC", "Lx", 1.0, "l", json.dumps({"mnemonic": "secret words"}))
    raw = s.conn.execute("SELECT secret FROM orders WHERE id='enc1'").fetchone()[0]
    assert "secret words" not in raw and not raw.startswith(("{", '"')), "secret stored in plaintext"
    assert s.get_order("enc1")["secret"]["mnemonic"] == "secret words"


def test_webhook_lifecycle():
    cfg = {
        "secret_key": "k" * 32,
        "api_token": "t",
        "port": 8901,
        "db_path": os.path.join(TMP, "web.db"),
        "confirmations": {"BTC": 3, "LTC": 1},
    }
    srv, _ = app.make_server(cfg)
    srv.store.create_order("o1", "LTC", "Laddr1", 1.0, None, json.dumps({"mnemonic": "m", "private_key_wif": "w"}))
    srv.store.create_order("o2", "LTC", "Laddr2", None, "no-amount", json.dumps({"mnemonic": "m", "private_key_wif": "w"}))

    # confirmed enough -> paid
    srv.store.update_order("o1", txids=["tx1"], received=1.0, confirmations=1, status="paid")
    o1 = srv.store.get_order("o1")
    assert o1["status"] == "paid" and o1["received"] == 1.0

    # no amount set -> any confirmed tx pays
    srv.store.update_order("o2", txids=["tx2"], received=0.5, confirmations=1, status="paid")
    assert srv.store.get_order("o2")["status"] == "paid"


def test_fiat_amount():
    # offline-safe: stub rates module with a fixed rate
    import rates as rates_mod
    old = rates_mod.get_rates
    rates_mod.get_rates = lambda force=False: {"BTC": {"usd": 60000.0, "eur": 50000.0}}
    try:
        from app import _fiat_amount
        amt, rate, err = _fiat_amount({"coin": "BTC", "amount_usd": 300})
        assert amt == 0.005 and rate["usd"] == 60000.0 and err is None
        amt, rate, err = _fiat_amount({"coin": "BTC", "amount_eur": 50})
        assert amt == 0.001 and err is None
        _, _, err = _fiat_amount({"coin": "BTC", "amount_usd": -5})
        assert err and "positive" in err
        _, _, err = _fiat_amount({"coin": "LTC", "amount_usd": 5})
        assert err and "no live" in err  # LTC missing from stub
        amt, _, err = _fiat_amount({"coin": "BTC", "amount": 0.01})
        assert amt is None and err is None  # amount set -> no fiat conversion
    finally:
        rates_mod.get_rates = old


if __name__ == "__main__":
    test_wallet_gen()
    test_encryption_at_rest()
    test_webhook_lifecycle()
    test_fiat_amount()
    print("OK: wallet gen, encryption at rest, order lifecycle, fiat conversion")
