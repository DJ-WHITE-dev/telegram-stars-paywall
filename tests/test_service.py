"""The rules that protect money: what is granted, when, and how many times."""
import pytest

from paywall.service import ORDER_TTL_SECONDS, PaymentService, connect

USER, OTHER = 1001, 2002


class Clock:
    def __init__(self) -> None:
        self.t = 1_000_000.0

    def __call__(self) -> float:
        return self.t


@pytest.fixture()
def clock() -> Clock:
    return Clock()


@pytest.fixture()
def service(clock: Clock) -> PaymentService:
    return PaymentService(connect(), now=clock)


def pay(service: PaymentService, payload: str, *, user=USER, amount=25, currency="XTR", charge="charge-1"):
    return service.record_payment(user, payload, currency, amount, charge)


def test_invoice_carries_an_unguessable_payload_and_the_catalogue_price(service):
    a = service.create_invoice(USER, "chapter-2")
    b = service.create_invoice(USER, "chapter-2")
    assert a.product.price_stars == 25 and a.currency == "XTR"
    assert a.payload != b.payload and len(a.payload) >= 24


def test_unknown_product_cannot_be_invoiced(service):
    with pytest.raises(KeyError):
        service.create_invoice(USER, "free-everything")


def test_pre_checkout_accepts_the_matching_order(service):
    invoice = service.create_invoice(USER, "chapter-2")
    assert service.check_pre_checkout(USER, invoice.payload, "XTR", 25).ok


@pytest.mark.parametrize(
    "user, currency, amount",
    [(OTHER, "XTR", 25), (USER, "XTR", 1), (USER, "XTR", 26), (USER, "USD", 25)],
    ids=["another account", "underpaid", "overpaid", "wrong currency"],
)
def test_pre_checkout_rejects_anything_that_differs_from_the_stored_order(service, user, currency, amount):
    invoice = service.create_invoice(USER, "chapter-2")
    decision = service.check_pre_checkout(user, invoice.payload, currency, amount)
    assert not decision.ok and decision.reason


def test_pre_checkout_rejects_an_unknown_payload(service):
    assert not service.check_pre_checkout(USER, "made-up-payload", "XTR", 25).ok


def test_pre_checkout_rejects_an_expired_invoice(service, clock):
    invoice = service.create_invoice(USER, "chapter-2")
    clock.t += ORDER_TTL_SECONDS + 1
    assert not service.check_pre_checkout(USER, invoice.payload, "XTR", 25).ok


def test_nothing_is_granted_before_the_payment_arrives(service):
    invoice = service.create_invoice(USER, "chapter-2")
    service.check_pre_checkout(USER, invoice.payload, "XTR", 25)
    assert not service.has_access(USER, "chapter-2")


def test_successful_payment_grants_access_to_the_buyer_only(service):
    invoice = service.create_invoice(USER, "chapter-2")
    result = pay(service, invoice.payload)
    assert result.granted and result.product_id == "chapter-2"
    assert service.has_access(USER, "chapter-2")
    assert not service.has_access(OTHER, "chapter-2")
    assert not service.has_access(USER, "full-story")


def test_the_same_payment_delivered_twice_is_granted_once(service):
    invoice = service.create_invoice(USER, "chapter-2")
    first = pay(service, invoice.payload)
    second = pay(service, invoice.payload)
    assert first.granted and not second.granted
    assert second.reason == "duplicate delivery"
    assert service.db.execute("select count(*) from access").fetchone()[0] == 1


def test_a_paid_invoice_cannot_be_paid_again_with_a_new_charge(service):
    invoice = service.create_invoice(USER, "chapter-2")
    pay(service, invoice.payload, charge="charge-1")
    again = pay(service, invoice.payload, charge="charge-2")
    assert not again.granted and again.reason == "order is not pending"
    assert not service.check_pre_checkout(USER, invoice.payload, "XTR", 25).ok


def test_payment_with_a_wrong_amount_or_from_another_account_grants_nothing(service):
    invoice = service.create_invoice(USER, "full-story")
    assert pay(service, invoice.payload, amount=1).reason == "amount mismatch"
    assert pay(service, invoice.payload, user=OTHER, amount=100).reason == "unknown order"
    assert pay(service, "made-up-payload", amount=100).reason == "unknown order"
    assert not service.has_access(USER, "full-story") and not service.has_access(OTHER, "full-story")


def test_an_owned_item_cannot_be_bought_twice(service):
    pay(service, service.create_invoice(USER, "chapter-2").payload)
    with pytest.raises(ValueError):
        service.create_invoice(USER, "chapter-2")


def test_a_second_open_invoice_is_stopped_at_pre_checkout_once_the_item_is_owned(service):
    first = service.create_invoice(USER, "chapter-2")
    second = service.create_invoice(USER, "chapter-2")
    pay(service, first.payload)
    assert not service.check_pre_checkout(USER, second.payload, "XTR", 25).ok


def test_refund_removes_access_once(service):
    invoice = service.create_invoice(USER, "chapter-2")
    pay(service, invoice.payload, charge="charge-9")
    assert service.record_refund("charge-9").granted
    assert not service.has_access(USER, "chapter-2")
    assert service.record_refund("charge-9").reason == "already refunded"
    assert service.record_refund("no-such-charge").reason == "unknown charge"


def test_after_a_refund_the_item_can_be_bought_again(service):
    pay(service, service.create_invoice(USER, "chapter-2").payload, charge="charge-1")
    service.record_refund("charge-1")
    again = service.create_invoice(USER, "chapter-2")
    assert pay(service, again.payload, charge="charge-2").granted
    assert service.has_access(USER, "chapter-2")
