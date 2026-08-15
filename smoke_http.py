"""HTTP smoke test against a running server on 127.0.0.1:8000."""
import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8000"
TOKEN = "localhost"


def req(method, path, body=None, token=TOKEN):
    headers = {"Authorization": f"Bearer {token}"}
    data = json.dumps(body).encode() if body is not None else None
    if data:
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def main():
    # no auth -> 401
    try:
        urllib.request.urlopen(BASE + "/orders")
        raise SystemExit("FAIL: no-auth request accepted")
    except urllib.error.HTTPError as e:
        assert e.code == 401, e.code

    # bad coin -> 400
    status, body = req("POST", "/orders", {"coin": "DOGE"})
    assert status == 400 and "error" in body, body

    # create -> pending
    status, o = req("POST", "/orders", {"coin": "BTC", "amount": 0.01, "label": "smoke-btc"})
    assert status == 201 and o["status"] == "pending" and o["address"].startswith("1"), o

    # public view has no secret
    status, fetched = req("GET", f"/orders/{o['id']}")
    assert status == 200 and "secret" not in fetched, fetched

    # secret endpoint has mnemonic + wif
    status, secret = req("GET", f"/orders/{o['id']}/secret")
    assert status == 200 and "mnemonic" in secret and "private_key_wif" in secret, secret

    # webhook marks paid, dedupes
    status, _ = req("POST", "/webhooks/BTC", {"address": o["address"], "hash": "abc", "value": 0.01, "confirmations": 3})
    assert status == 200
    status, paid = req("GET", f"/orders/{o['id']}")
    assert paid["status"] == "paid" and paid["received"] == 0.01 and paid["txids"] == ["abc"], paid
    req("POST", "/webhooks/BTC", {"address": o["address"], "hash": "abc", "value": 0.01})
    status, again = req("GET", f"/orders/{o['id']}")
    assert again["txids"] == ["abc"] and again["received"] == 0.01, again

    # unknown address -> 404
    status, body = req("POST", "/webhooks/BTC", {"address": "1notreal", "hash": "x", "value": 1})
    assert status == 404, body

    # list filter
    status, orders = req("GET", "/orders?status=paid")
    assert status == 200 and o["id"] in [x["id"] for x in orders], orders

    # recovery by label / address
    status, found = req("GET", f"/orders?label=smoke-btc")
    assert status == 200 and o["id"] in [x["id"] for x in found], found
    status, found = req("GET", f"/orders?address={o['address']}")
    assert status == 200 and o["id"] in [x["id"] for x in found], found

    print("SMOKE OK: auth, validation, create, secret, webhook, dedupe, list, recovery")


if __name__ == "__main__":
    main()
