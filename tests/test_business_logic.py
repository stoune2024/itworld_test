from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.utils import timezone

from billing.domain import InvalidInvoiceTransition
from billing.models import Invoice, LedgerEntry, Merchant, NotificationDelivery, Project
from billing.services import InvoiceService, PaymentService


class FakeRateProvider:
    def __init__(self, rate=Decimal("1")):
        self.rate = Decimal(rate)
        self.calls = []

    def get_rate(self, base, quote, at):
        self.calls.append((base, quote, at))
        return self.rate


@pytest.fixture
def project(db):
    merchant = Merchant.objects.create(name=f"merchant-{uuid4()}")
    return Project.objects.create(
        merchant=merchant,
        name="main",
        api_key_digest=f"digest-{uuid4().hex}"[:64],
        callback_url="https://merchant.example/webhook",
        callback_secret="secret",
    )


def make_invoice(project, amount="100.00", currency="USD"):
    invoice, _ = InvoiceService.create_invoice(
        project,
        merchant_invoice_id=str(uuid4()),
        amount=Decimal(amount),
        currency=currency,
        expires_at=timezone.now() + timedelta(days=1),
    )
    return invoice


@pytest.mark.django_db
def test_exact_payment_creates_credit_and_minimum_fee(project):
    invoice = make_invoice(project, "20.00")
    payment, updated, created = PaymentService(FakeRateProvider()).capture(
        invoice_id=invoice.id,
        transaction_id="tx-1",
        amount=Decimal("20.00"),
        currency="USD",
        received_at=timezone.now(),
    )

    assert created is True
    assert payment.converted_amount == Decimal("20.00")
    assert updated.status == Invoice.Status.PAID
    assert LedgerEntry.objects.filter(payment=payment, entry_type=LedgerEntry.EntryType.PAYMENT).count() == 1
    fee = LedgerEntry.objects.get(invoice=invoice, entry_type=LedgerEntry.EntryType.FEE)
    assert fee.amount == Decimal("0.50")
    assert fee.direction == LedgerEntry.Direction.DEBIT


@pytest.mark.django_db
def test_underpaid_then_second_payment_reaches_paid(project):
    invoice = make_invoice(project, "100.00")
    service = PaymentService(FakeRateProvider())
    _, updated, _ = service.capture(
        invoice_id=invoice.id, transaction_id="tx-1", amount=Decimal("40.00"), currency="USD", received_at=timezone.now()
    )
    assert updated.status == Invoice.Status.UNDERPAID
    assert not NotificationDelivery.objects.exists()

    _, updated, _ = service.capture(
        invoice_id=invoice.id, transaction_id="tx-2", amount=Decimal("60.00"), currency="USD", received_at=timezone.now()
    )
    assert updated.status == Invoice.Status.PAID
    assert NotificationDelivery.objects.filter(invoice=invoice, status=NotificationDelivery.Status.PENDING).exists()


@pytest.mark.django_db
def test_large_overpayment_credits_full_amount(project):
    invoice = make_invoice(project, "100.00")
    _, updated, _ = PaymentService(FakeRateProvider()).capture(
        invoice_id=invoice.id,
        transaction_id="tx-over",
        amount=Decimal("102.01"),
        currency="USD",
        received_at=timezone.now(),
    )
    assert updated.status == Invoice.Status.OVERPAID
    credit = LedgerEntry.objects.get(payment__transaction_id="tx-over")
    assert credit.amount == Decimal("102.01")
    assert LedgerEntry.objects.get(invoice=invoice, entry_type=LedgerEntry.EntryType.FEE).amount == Decimal("1.00")


@pytest.mark.django_db
def test_duplicate_transaction_is_idempotent(project):
    invoice = make_invoice(project, "50.00")
    service = PaymentService(FakeRateProvider())
    first, _, first_created = service.capture(
        invoice_id=invoice.id, transaction_id="same-tx", amount=Decimal("50.00"), currency="USD", received_at=timezone.now()
    )
    second, _, second_created = service.capture(
        invoice_id=invoice.id, transaction_id="same-tx", amount=Decimal("50.00"), currency="USD", received_at=timezone.now()
    )
    assert first.id == second.id
    assert first_created is True
    assert second_created is False
    assert invoice.payments.count() == 1
    assert LedgerEntry.objects.filter(payment=first).count() == 1


@pytest.mark.django_db
def test_currency_conversion_snapshot_is_persisted(project):
    invoice = make_invoice(project, "100.00", "EUR")
    provider = FakeRateProvider("0.9")
    payment, _, _ = PaymentService(provider).capture(
        invoice_id=invoice.id,
        transaction_id="tx-fx",
        amount=Decimal("100.00"),
        currency="USD",
        received_at=timezone.now(),
    )
    assert payment.exchange_rate == Decimal("0.90000000")
    assert payment.converted_amount == Decimal("90.00")


@pytest.mark.django_db
def test_cancel_rejects_terminal_invoice(project):
    invoice = make_invoice(project, "10.00")
    PaymentService(FakeRateProvider()).capture(
        invoice_id=invoice.id,
        transaction_id="tx-paid",
        amount=Decimal("10.00"),
        currency="USD",
        received_at=timezone.now(),
    )
    with pytest.raises(InvalidInvoiceTransition):
        InvoiceService.cancel(invoice)
