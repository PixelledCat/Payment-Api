# Stellar Payment API

Self-hosted crypto payment platform for your own projects. Creates a fresh
BTC/LTC wallet per order, watches it for incoming transactions (BlockCypher
polling), and tells you when a payment clears. Port of StellarMM's
`src/wallets/*` + `src/payments/monitor.js` logic — same BIP39 -> BIP44 P2PKH
wallets, same address-per-order mapping, same confirmation thresholds.

**Full API reference and usage guide: open [`docs/index.html`](docs/index.html).**

## Setup

```
cd payment-api
pip install -r requirements.txt
cp .env.example .env        # fill SECRET_KEY + API_TOKEN
python app.py
```

- `SECRET_KEY`: `python -c "import secrets; print(secrets.token_hex(32))"`
- `API_TOKEN`: any long random string; send it as `Authorization: Bearer <token>`
- No `BLOCKCYPHER_TOKEN`? Works, rate limits are lower (3 req/s).

## API

All routes except `/health` need `Authorization: Bearer <API_TOKEN>`.

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/orders` | `{coin: "BTC"\|"LTC", amount?, label?}` | order (address to show customer) |
| GET | `/orders` | `?status=pending\|paid\|underpaid` | list of orders |
| GET | `/orders/{id}` | — | one order |
| GET | `/orders/{id}/secret` | — | mnemonic + WIF private key |
| POST | `/webhooks/{coin}` | `{address, hash, value, confirmations?}` | `{ok: true}` |
| GET | `/health` | — | `{ok: true, uptime}` |

Orders:

```json
{
  "id": "8f3a2c1d9b0e4a77",
  "coin": "LTC",
  "address": "LdU...",          // give this to the customer
  "amount": 5.0,                // optional expected amount
  "label": "order-42",
  "status": "pending",          // pending | paid | underpaid
  "received": 0.0,
  "confirmations": 0,
  "txids": []
}
```

`status` becomes `paid` once received >= amount (or on any confirmed tx when
no amount is set); `underpaid` if it never reaches amount.

Private keys live in SQLite, AES-256-GCM encrypted with `SECRET_KEY`. The
`/secret` endpoint is your escape hatch — keep it behind the API token, and
use the webhook/status flow for normal payment tracking.

## Webhooks

The poll loop checks every 30s. Push into it for instant delivery: sign up
for a BlockCypher websocket or any address-notification service, and POST the
confirmed tx to `/webhooks/{coin}`. Idempotent by txid — duplicate webhooks
are ignored.

## Tests

```
python test_api.py
```

Runs offline: creates orders (real BTC+LTC addresses), simulates payments,
checks status transitions and encryption at rest.
