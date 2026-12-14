"""Thin Telegram handlers. They translate updates into calls to PaymentService and say nothing else.

The functions take plain objects with the attributes they need, so they are tested with small fakes
and registered on an aiogram router in bot.py.
"""
from __future__ import annotations

from typing import Any, Protocol

from .catalog import CATALOG
from .service import CURRENCY, PaymentService


class InvoiceSender(Protocol):
    async def __call__(self, *, title: str, description: str, payload: str, currency: str, amount: int) -> Any: ...


async def start_purchase(service: PaymentService, user_id: int, product_id: str, send_invoice: InvoiceSender, reply) -> None:
    if product_id not in CATALOG:
        await reply("There is no such item.")
        return
    try:
        invoice = service.create_invoice(user_id, product_id)
    except ValueError:
        await reply("You already own this item.")
        return
    await send_invoice(
        title=invoice.product.title,
        description=invoice.product.description,
        payload=invoice.payload,
        currency=CURRENCY,
        amount=invoice.product.price_stars,
    )


async def on_pre_checkout(service: PaymentService, query) -> None:
    """Must answer every pre-checkout query, otherwise Telegram cancels the payment after 10 seconds."""
    decision = service.check_pre_checkout(
        user_id=query.from_user.id,
        payload=query.invoice_payload,
        currency=query.currency,
        total_amount=query.total_amount,
    )
    if decision.ok:
        await query.answer(ok=True)
    else:
        await query.answer(ok=False, error_message=decision.reason)


async def on_successful_payment(service: PaymentService, message) -> None:
    payment = message.successful_payment
    result = service.record_payment(
        user_id=message.from_user.id,
        payload=payment.invoice_payload,
        currency=payment.currency,
        total_amount=payment.total_amount,
        charge_id=payment.telegram_payment_charge_id,
    )
    if result.granted:
        await message.answer(f"Payment received. “{CATALOG[result.product_id].title}” is unlocked.")
    elif result.reason == "duplicate delivery":
        return  # the user was already told the first time
    else:
        await message.answer("Your payment arrived, but it could not be matched to an order. Support will contact you.")


async def refund(service: PaymentService, user_id: int, product_id: str, refund_star_payment, reply) -> None:
    """Refunds the user's purchase of a product. Access is removed only after Telegram accepts the refund."""
    charge_id = service.last_charge(user_id, product_id)
    if charge_id is None:
        await reply("There is nothing to refund.")
        return
    await refund_star_payment(user_id=user_id, telegram_payment_charge_id=charge_id)
    service.record_refund(charge_id)
    await reply("Refunded. The Stars are back on your balance.")
