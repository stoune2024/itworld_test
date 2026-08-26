import hashlib
import hmac
import json
from datetime import timedelta
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from .domain import InvoiceStateMachine, determine_payment_status, fee_for, money, PaymentRejected
from .models import ExchangeRate, Invoice, LedgerEntry, NotificationDelivery, Payment, Project
from .rates import RateProvider


class InvoiceService:
    state_machine = InvoiceStateMachine()

    @staticmethod
    @transaction.atomic
    def create_invoice(project: Project, *, merchant_invoice_id: str, amount: Decimal, currency: str, expires_at):
        existing = (
            Invoice.objects.select_for_update()
            .filter(project=project, merchant_invoice_id=merchant_invoice_id)
            .first()
        )
        if existing:
            return existing, False
        try:
            with transaction.atomic():
                invoice = Invoice.objects.create(
                    project=project,
                    merchant_invoice_id=merchant_invoice_id,
                    amount=money(amount),
                    currency=currency,
                    expires_at=expires_at,
                    status=Invoice.Status.NEW,
                )
                return invoice, True
        except IntegrityError:
            return Invoice.objects.get(project=project, merchant_invoice_id=merchant_invoice_id), False

    @classmethod
    @transaction.atomic
    def cancel(cls, invoice: Invoice) -> Invoice:
        locked = Invoice.objects.select_for_update().get(pk=invoice.pk)
        new_status = cls.state_machine.transition(locked.status, Invoice.Status.CANCELLED)
        locked.status = new_status
        locked.save(update_fields=["status", "updated_at"])
        _ensure_terminal_notification(locked)
        return locked


class PaymentService:
    state_machine = InvoiceStateMachine()

    def __init__(self, rate_provider: RateProvider):
        self.rate_provider = rate_provider

    @transaction.atomic
    def capture(self, *, invoice_id, transaction_id: str, amount: Decimal, currency: str, received_at):
        invoice = Invoice.objects.select_for_update().select_related("project", "project__merchant").get(pk=invoice_id)
        if invoice.status in Invoice.TERMINAL_STATUSES:
            existing = Payment.objects.filter(invoice=invoice, transaction_id=transaction_id).first()
            if existing:
                return existing, invoice, False
            raise PaymentRejected("Invoice is already terminal")

        existing = Payment.objects.filter(transaction_id=transaction_id).first()
        if existing:
            return existing, existing.invoice, False

        rate = self.rate_provider.get_rate(currency, invoice.currency, received_at)
        converted = money(amount * rate)
        ExchangeRate.objects.get_or_create(
            base_currency=currency,
            quote_currency=invoice.currency,
            captured_at=received_at,
            defaults={"rate": rate},
        )

        try:
            with transaction.atomic():
                payment = Payment.objects.create(
                    invoice=invoice,
                    transaction_id=transaction_id,
                    amount=money(amount),
                    currency=currency,
                    received_at=received_at,
                    exchange_rate=rate,
                    converted_amount=converted,
                )
        except IntegrityError:
            payment = Payment.objects.get(transaction_id=transaction_id)
            return payment, payment.invoice, False

        total_received = Payment.objects.filter(invoice=invoice).aggregate(total=Sum("converted_amount"))["total"] or Decimal("0")
        target_status = determine_payment_status(invoice.amount, money(total_received))
        invoice.status = self.state_machine.transition(invoice.status, target_status)
        invoice.save(update_fields=["status", "updated_at"])

        LedgerEntry.objects.create(
            merchant=invoice.project.merchant,
            project=invoice.project,
            payment=payment,
            invoice=invoice,
            entry_type=LedgerEntry.EntryType.PAYMENT,
            direction=LedgerEntry.Direction.CREDIT,
            amount=converted,
            currency=invoice.currency,
            occurred_at=received_at,
        )

        if invoice.status in {Invoice.Status.PAID, Invoice.Status.OVERPAID}:
            fee = fee_for(invoice.amount)
            if not LedgerEntry.objects.filter(invoice=invoice, entry_type=LedgerEntry.EntryType.FEE).exists():
                LedgerEntry.objects.create(
                    merchant=invoice.project.merchant,
                    project=invoice.project,
                    invoice=invoice,
                    entry_type=LedgerEntry.EntryType.FEE,
                    direction=LedgerEntry.Direction.DEBIT,
                    amount=fee,
                    currency=invoice.currency,
                    occurred_at=received_at,
                )
            _ensure_terminal_notification(invoice)

        return payment, invoice, True


def _ensure_terminal_notification(invoice: Invoice) -> None:
    if invoice.status not in Invoice.TERMINAL_STATUSES:
        return
    project = invoice.project
    payload = {
        "event": "invoice.status_changed",
        "invoice_id": str(invoice.id),
        "merchant_invoice_id": invoice.merchant_invoice_id,
        "status": invoice.status,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    signature = hmac.new(project.callback_secret.encode(), encoded, hashlib.sha256).hexdigest()
    NotificationDelivery.objects.get_or_create(
        idempotency_key=f"invoice:{invoice.id}:status:{invoice.status}",
        defaults={
            "invoice": invoice,
            "payload": payload,
            "signature": signature,
            "next_attempt_at": timezone.now(),
        },
    )
