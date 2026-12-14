"""The Telegram-facing layer, driven with small fakes instead of a real bot."""
from types import SimpleNamespace

import pytest

from paywall import handlers
from paywall.service import PaymentService, connect

USER = 1001


class Recorder:
    def __init__(self, fail: Exception | None = None) -> None:
        self.calls: list[tuple[tuple, dict]] = []
        self.fail = fail

    async def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        if self.fail:
            raise self.fail


@pytest.fixture()
def service() -> PaymentService:
    return PaymentService(connect())


def query(payload: str, amount: int = 25, user: int = USER, currency: str = "XTR"):
    return SimpleNamespace(from_user=SimpleNamespace(id=user), invoice_payload=payload, currency=currency, total_amount=amount, answer=Recorder())


def paid_message(payload: str, charge: str = "charge-1", amount: int = 25, user: int = USER):
    payment = SimpleNamespace(invoice_payload=payload, currency="XTR", total_amount=amount, telegram_payment_charge_id=charge)
    return SimpleNamespace(from_user=SimpleNamespace(id=user), successful_payment=payment, answer=Recorder())


async def open_invoice(service, product="chapter-2") -> dict:
    send, reply = Recorder(), Recorder()
    await handlers.start_purchase(service, USER, product, send, reply)
    assert not reply.calls
    return send.calls[0][1]


async def test_buy_sends_a_stars_invoice_with_the_catalogue_price(service):
    invoice = await open_invoice(service)
    assert invoice["currency"] == "XTR" and invoice["amount"] == 25 and invoice["title"] == "Chapter 2"
    assert len(invoice["payload"]) >= 24


async def test_buy_of_an_unknown_or_owned_item_sends_no_invoice(service):
    send, reply = Recorder(), Recorder()
    await handlers.start_purchase(service, USER, "nope", send, reply)
    assert not send.calls and reply.calls

    invoice = await open_invoice(service)
    await handlers.on_successful_payment(service, paid_message(invoice["payload"]))
    send, reply = Recorder(), Recorder()
    await handlers.start_purchase(service, USER, "chapter-2", send, reply)
    assert not send.calls and "already own" in reply.calls[0][0][0]


async def test_pre_checkout_is_always_answered(service):
    invoice = await open_invoice(service)
    good, bad = query(invoice["payload"]), query(invoice["payload"], amount=1)
    await handlers.on_pre_checkout(service, good)
    await handlers.on_pre_checkout(service, bad)
    assert good.answer.calls == [((), {"ok": True})]
    assert bad.answer.calls[0][1]["ok"] is False and bad.answer.calls[0][1]["error_message"]


async def test_payment_unlocks_and_a_repeated_update_stays_silent(service):
    invoice = await open_invoice(service)
    first, repeat = paid_message(invoice["payload"]), paid_message(invoice["payload"])
    await handlers.on_successful_payment(service, first)
    await handlers.on_successful_payment(service, repeat)
    assert "unlocked" in first.answer.calls[0][0][0]
    assert repeat.answer.calls == []
    assert service.has_access(USER, "chapter-2")


async def test_unmatched_payment_is_reported_instead_of_granted(service):
    message = paid_message("made-up-payload")
    await handlers.on_successful_payment(service, message)
    assert "could not be matched" in message.answer.calls[0][0][0]
    assert not service.has_access(USER, "chapter-2")


async def test_refund_calls_telegram_first_and_keeps_access_if_telegram_refuses(service):
    invoice = await open_invoice(service)
    await handlers.on_successful_payment(service, paid_message(invoice["payload"], charge="charge-7"))

    refusing, reply = Recorder(fail=RuntimeError("CHARGE_ALREADY_REFUNDED")), Recorder()
    with pytest.raises(RuntimeError):
        await handlers.refund(service, USER, "chapter-2", refusing, reply)
    assert service.has_access(USER, "chapter-2") and not reply.calls

    accepting, reply = Recorder(), Recorder()
    await handlers.refund(service, USER, "chapter-2", accepting, reply)
    assert accepting.calls == [((), {"user_id": USER, "telegram_payment_charge_id": "charge-7"})]
    assert not service.has_access(USER, "chapter-2")


async def test_refund_without_a_purchase_does_not_call_telegram(service):
    call, reply = Recorder(), Recorder()
    await handlers.refund(service, USER, "chapter-2", call, reply)
    assert not call.calls and reply.calls
