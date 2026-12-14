"""Payment logic for Telegram Stars, kept free of any bot framework so it can be tested on its own.

The flow Telegram runs for a Stars purchase:

1. the bot sends an invoice with an opaque `payload`;
2. Telegram asks the bot to confirm with a pre-checkout query, which must be answered within 10 seconds;
3. after the user pays, Telegram delivers a `successful_payment` message.

Access is granted in step 3 and nowhere else. Telegram can deliver the same update more than once,
so the grant is idempotent on `telegram_payment_charge_id`.
"""
from __future__ import annotations

import secrets
import sqlite3
import time
from dataclasses import dataclass
from typing import Callable

from .catalog import CATALOG, Product

CURRENCY = "XTR"
ORDER_TTL_SECONDS = 15 * 60

SCHEMA = """
create table if not exists orders (
    payload      text primary key,
    user_id      integer not null,
    product_id   text    not null,
    amount       integer not null,
    status       text    not null default 'pending',   -- pending | paid | refunded
    created_at   real    not null,
    charge_id    text unique,
    paid_at      real
);
create table if not exists access (
    user_id    integer not null,
    product_id text    not null,
    charge_id  text    not null,
    primary key (user_id, product_id)
);
"""


@dataclass(frozen=True)
class Invoice:
    payload: str
    product: Product
    currency: str = CURRENCY


@dataclass(frozen=True)
class Decision:
    ok: bool
    reason: str = ""


@dataclass(frozen=True)
class GrantResult:
    granted: bool
    """True only the first time a payment is recorded. False for a repeated delivery of the same update."""
    product_id: str | None = None
    reason: str = ""


class PaymentService:
    def __init__(self, connection: sqlite3.Connection, now: Callable[[], float] = time.time) -> None:
        self.db = connection
        self.now = now
        self.db.executescript(SCHEMA)

    # ---- step 1: invoice -------------------------------------------------------------------

    def create_invoice(self, user_id: int, product_id: str) -> Invoice:
        product = CATALOG.get(product_id)
        if product is None:
            raise KeyError(f"unknown product: {product_id}")
        if self.has_access(user_id, product_id):
            raise ValueError("already purchased")
        payload = secrets.token_urlsafe(24)
        with self.db:
            self.db.execute(
                "insert into orders(payload, user_id, product_id, amount, created_at) values (?, ?, ?, ?, ?)",
                (payload, user_id, product_id, product.price_stars, self.now()),
            )
        return Invoice(payload=payload, product=product)

    # ---- step 2: pre-checkout --------------------------------------------------------------

    def check_pre_checkout(self, user_id: int, payload: str, currency: str, total_amount: int) -> Decision:
        """Last chance to stop a payment. Everything is re-checked against the stored order, not the client."""
        order = self._order(payload)
        if order is None:
            return Decision(False, "This invoice is no longer valid. Please start again.")
        if order["user_id"] != user_id:
            return Decision(False, "This invoice belongs to another account.")
        if order["status"] != "pending":
            return Decision(False, "This invoice has already been paid.")
        if currency != CURRENCY or total_amount != order["amount"]:
            return Decision(False, "The price has changed. Please start again.")
        if self.now() - order["created_at"] > ORDER_TTL_SECONDS:
            return Decision(False, "This invoice has expired. Please start again.")
        if self.has_access(user_id, order["product_id"]):
            return Decision(False, "You already own this item.")
        return Decision(True)

    # ---- step 3: successful payment --------------------------------------------------------

    def record_payment(self, user_id: int, payload: str, currency: str, total_amount: int, charge_id: str) -> GrantResult:
        """Grants access exactly once per Telegram charge, however many times the update arrives."""
        with self.db:
            already = self.db.execute("select product_id from orders where charge_id = ?", (charge_id,)).fetchone()
            if already is not None:
                return GrantResult(False, already["product_id"], "duplicate delivery")

            order = self._order(payload)
            if order is None or order["user_id"] != user_id:
                return GrantResult(False, None, "unknown order")
            if currency != CURRENCY or total_amount != order["amount"]:
                # Money arrived for something that does not match the order: do not grant, leave it for a human.
                return GrantResult(False, order["product_id"], "amount mismatch")
            if order["status"] != "pending":
                return GrantResult(False, order["product_id"], "order is not pending")

            self.db.execute(
                "update orders set status = 'paid', charge_id = ?, paid_at = ? where payload = ?",
                (charge_id, self.now(), payload),
            )
            self.db.execute(
                "insert or ignore into access(user_id, product_id, charge_id) values (?, ?, ?)",
                (user_id, order["product_id"], charge_id),
            )
        return GrantResult(True, order["product_id"])

    # ---- refunds ---------------------------------------------------------------------------

    def record_refund(self, charge_id: str) -> GrantResult:
        """Call after Telegram confirms the refund. Access bought with this charge is removed."""
        with self.db:
            order = self.db.execute("select * from orders where charge_id = ?", (charge_id,)).fetchone()
            if order is None:
                return GrantResult(False, None, "unknown charge")
            if order["status"] == "refunded":
                return GrantResult(False, order["product_id"], "already refunded")
            self.db.execute("update orders set status = 'refunded' where charge_id = ?", (charge_id,))
            self.db.execute("delete from access where charge_id = ?", (charge_id,))
        return GrantResult(True, order["product_id"])

    # ---- queries ---------------------------------------------------------------------------

    def has_access(self, user_id: int, product_id: str) -> bool:
        row = self.db.execute(
            "select 1 from access where user_id = ? and product_id = ?", (user_id, product_id)
        ).fetchone()
        return row is not None

    def last_charge(self, user_id: int, product_id: str) -> str | None:
        row = self.db.execute(
            "select charge_id from access where user_id = ? and product_id = ?", (user_id, product_id)
        ).fetchone()
        return row["charge_id"] if row else None

    def _order(self, payload: str) -> sqlite3.Row | None:
        return self.db.execute("select * from orders where payload = ?", (payload,)).fetchone()


def connect(path: str = ":memory:") -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    return connection
