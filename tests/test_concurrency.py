from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from django.db import close_old_connections
from django.utils import timezone

from billing.models import Invoice, LedgerEntry, Merchant, Project
from billing.services import InvoiceService, PaymentService


class RateProvider:
    def get_rate(self, base, quote, at):
        return Decimal("1")


@pytest.mark.django_db(transaction=True)
def test_two_callbacks_for_same_invoice_do_not_double_credit():
    merchant = Merchant.objects.create(name=f"merchant-{uuid4()}")
    project = Project.objects.create(
        merchant=merchant,
        name="concurrency",
        api_key_digest=uuid4().hex,
        callback_url="https://merchant.example/webhook",
        callback_secret="secret",
    )
    invoice, _ = InvoiceService.create_invoice(
        project,
        merchant_invoice_id="concurrency-1",
        amount=Decimal("100.00"),
        currency="USD",
        expires_at=timezone.now() + timedelta(days=1),
    )

    def worker(tx_id):
        close_old_connections()
        try:
            return PaymentService(RateProvider()).capture(
                invoice_id=invoice.id,
                transaction_id=tx_id,
                amount=Decimal("60.00"),
                currency="USD",
                received_at=timezone.now(),
            )
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, ["tx-a", "tx-b"]))

    invoice.refresh_from_db()
    assert invoice.status == Invoice.Status.OVERPAID
    assert LedgerEntry.objects.filter(invoice=invoice, entry_type=LedgerEntry.EntryType.PAYMENT).count() == 2
    assert LedgerEntry.objects.filter(invoice=invoice, entry_type=LedgerEntry.EntryType.FEE).count() == 1
    assert sum((r[0].converted_amount for r in results), Decimal("0")) == Decimal("120.00")
