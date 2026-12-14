# telegram-stars-paywall

A Telegram bot that sells digital items for Telegram Stars and gets the money logic right: access is granted once, only after Telegram confirms the payment, and never twice for the same charge.

Python, aiogram 3, SQLite. 25 tests that run without a bot token.

## The flow

```
/buy chapter-2
   └─ bot sends an invoice with an opaque payload            (order: pending)
user taps Pay
   └─ Telegram sends a pre-checkout query, bot must answer within 10 s
user pays
   └─ Telegram delivers successful_payment                   (order: paid, access granted)
```

## What is handled

| Situation | What happens |
|---|---|
| Telegram delivers the same `successful_payment` twice | The grant is idempotent on `telegram_payment_charge_id`; the second delivery changes nothing and the user is not messaged again. |
| The amount or currency does not match the stored order | Stopped at pre-checkout. If such a payment still arrives, nothing is granted and it is flagged for a human. |
| Someone else tries to pay an invoice | Rejected: the order is tied to the account that requested it. |
| An invoice left open for too long | Expires after 15 minutes; the price cannot be locked in forever. |
| Two invoices open for the same item | The second one is stopped at pre-checkout once the item is owned. |
| A paid invoice is submitted again | Rejected: the order is no longer pending. |
| Refund | Telegram is asked first. Access is removed only after Telegram accepts the refund; if it refuses, nothing changes. |
| Guessing invoice payloads | Payloads are random 24-byte tokens, not order numbers. |

The invoice payload never carries the price or the product. Both are looked up in the stored order, so nothing the client sends decides what is granted.

## Layout

```
paywall/service.py    payment rules and storage; no bot framework inside
paywall/handlers.py   thin Telegram handlers that call the service
paywall/catalog.py    products and prices in Stars
bot.py                aiogram wiring and commands
tests/                25 tests: service rules and handlers with fakes
```

Keeping the rules out of the bot framework is what makes them testable: `tests/test_service.py` exercises every row of the table above against an in-memory database.

## Run

Python 3.11+.

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt   # Linux/macOS: .venv/bin/python
cp .env.example .env                                       # set BOT_TOKEN
BOT_TOKEN=... python bot.py
```

Commands in the chat: `/buy chapter-2`, `/buy full-story`, `/library`, `/refund chapter-2`.

Stars payments use the currency code `XTR`, an empty provider token and exactly one price item.

## Tests

```bash
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

The tests cover the rules and the handlers. The bot itself was not run against the live Telegram API as part of this repository, so try a purchase with your own bot before relying on it.

## Notes for production

- SQLite is enough for one bot process. For several workers move the same two tables to PostgreSQL; the unique constraint on `charge_id` is what carries the idempotency.
- Keep `/refund` behind your own rules (who may refund, within how many days). Here it is open so the flow can be tried end to end.
