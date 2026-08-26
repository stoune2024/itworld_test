import uuid

from django.core.validators import MinValueValidator
from django.db import models


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Merchant(TimeStampedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        BLOCKED = "blocked", "Blocked"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)


class Project(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    merchant = models.ForeignKey(Merchant, on_delete=models.PROTECT, related_name="projects")
    name = models.CharField(max_length=255)
    api_key_digest = models.CharField(max_length=64, unique=True)
    callback_url = models.URLField()
    callback_secret = models.CharField(max_length=128)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["merchant", "name"], name="uniq_project_name_per_merchant"),
        ]
        indexes = [models.Index(fields=["merchant", "is_active"], name="project_merchant_active_idx")]


class Invoice(TimeStampedModel):
    class Status(models.TextChoices):
        NEW = "new", "New"
        PENDING = "pending", "Pending"
        PAID = "paid", "Paid"
        UNDERPAID = "underpaid", "Underpaid"
        OVERPAID = "overpaid", "Overpaid"
        EXPIRED = "expired", "Expired"
        CANCELLED = "cancelled", "Cancelled"

    TERMINAL_STATUSES = frozenset({Status.PAID, Status.OVERPAID, Status.EXPIRED, Status.CANCELLED})

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="invoices")
    merchant_invoice_id = models.CharField(max_length=128)
    amount = models.DecimalField(max_digits=18, decimal_places=2, validators=[MinValueValidator(0)])
    currency = models.CharField(max_length=3)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.NEW)
    expires_at = models.DateTimeField()
    issued_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["project", "merchant_invoice_id"],
                name="uniq_merchant_invoice_per_project",
            ),
            models.CheckConstraint(check=models.Q(amount__gt=0), name="invoice_amount_gt_zero"),
        ]
        indexes = [
            models.Index(fields=["project", "status"], name="invoice_project_status_idx"),
            models.Index(fields=["expires_at", "status"], name="invoice_expiry_status_idx"),
            models.Index(fields=["project", "issued_at"], name="invoice_project_issued_idx"),
        ]


class Payment(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="payments")
    transaction_id = models.CharField(max_length=128, unique=True)
    amount = models.DecimalField(max_digits=18, decimal_places=2, validators=[MinValueValidator(0)])
    currency = models.CharField(max_length=3)
    received_at = models.DateTimeField()
    exchange_rate = models.DecimalField(max_digits=20, decimal_places=8, null=True, blank=True)
    converted_amount = models.DecimalField(max_digits=18, decimal_places=2)

    class Meta:
        constraints = [
            models.CheckConstraint(check=models.Q(amount__gt=0), name="payment_amount_gt_zero"),
            models.CheckConstraint(check=models.Q(converted_amount__gt=0), name="payment_converted_gt_zero"),
        ]
        indexes = [
            models.Index(fields=["invoice", "received_at"], name="payment_invoice_received_idx"),
            models.Index(fields=["invoice", "transaction_id"], name="payment_invoice_tx_idx"),
        ]


class LedgerEntry(TimeStampedModel):
    class EntryType(models.TextChoices):
        PAYMENT = "payment", "Payment"
        FEE = "fee", "Fee"
        ADJUSTMENT = "adjustment", "Adjustment"

    class Direction(models.TextChoices):
        CREDIT = "credit", "Credit"
        DEBIT = "debit", "Debit"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    merchant = models.ForeignKey(Merchant, on_delete=models.PROTECT, related_name="ledger_entries")
    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="ledger_entries")
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, null=True, blank=True, related_name="ledger_entries")
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, null=True, blank=True, related_name="ledger_entries")
    entry_type = models.CharField(max_length=16, choices=EntryType.choices)
    direction = models.CharField(max_length=8, choices=Direction.choices)
    amount = models.DecimalField(max_digits=18, decimal_places=2, validators=[MinValueValidator(0)])
    currency = models.CharField(max_length=3)
    occurred_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(check=models.Q(amount__gt=0), name="ledger_amount_gt_zero"),
            models.UniqueConstraint(
                fields=["payment", "entry_type"],
                condition=models.Q(payment__isnull=False),
                name="uniq_payment_ledger_entry_type",
            ),
        ]
        indexes = [
            models.Index(fields=["merchant", "currency", "occurred_at"], name="ledger_balance_idx"),
            models.Index(fields=["merchant", "invoice", "occurred_at"], name="ledger_report_invoice_idx"),
            models.Index(fields=["invoice", "entry_type"], name="ledger_invoice_type_idx"),
        ]


class ExchangeRate(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    base_currency = models.CharField(max_length=3)
    quote_currency = models.CharField(max_length=3)
    rate = models.DecimalField(max_digits=20, decimal_places=8, validators=[MinValueValidator(0)])
    captured_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(check=models.Q(rate__gt=0), name="rate_gt_zero"),
            models.UniqueConstraint(
                fields=["base_currency", "quote_currency", "captured_at"],
                name="uniq_rate_snapshot",
            ),
        ]
        indexes = [
            models.Index(
                fields=["base_currency", "quote_currency", "captured_at"],
                name="rate_lookup_idx",
            )
        ]


class NotificationDelivery(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        IN_PROGRESS = "in_progress", "In progress"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="notifications")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    payload = models.JSONField()
    signature = models.CharField(max_length=128)
    attempts = models.PositiveIntegerField(default=0)
    next_attempt_at = models.DateTimeField(null=True, blank=True)
    last_error = models.TextField(blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    idempotency_key = models.CharField(max_length=128, unique=True)

    class Meta:
        indexes = [
            models.Index(fields=["status", "next_attempt_at"], name="notif_retry_idx"),
            models.Index(fields=["invoice", "status"], name="notif_invoice_status_idx"),
        ]
