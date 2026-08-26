# Миграция подготовлена вручную для самодостаточного тестового проекта.
from django.db import migrations, models
import django.core.validators
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(
            name="Merchant",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("name", models.CharField(max_length=255)),
                ("status", models.CharField(choices=[("active", "Active"), ("blocked", "Blocked")], default="active", max_length=16)),
            ],
        ),
        migrations.CreateModel(
            name="Project",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("name", models.CharField(max_length=255)),
                ("api_key_digest", models.CharField(max_length=64, unique=True)),
                ("callback_url", models.URLField()),
                ("callback_secret", models.CharField(max_length=128)),
                ("is_active", models.BooleanField(default=True)),
                ("merchant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="projects", to="billing.merchant")),
            ],
        ),
        migrations.CreateModel(
            name="Invoice",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("merchant_invoice_id", models.CharField(max_length=128)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=18, validators=[django.core.validators.MinValueValidator(0)])),
                ("currency", models.CharField(max_length=3)),
                ("status", models.CharField(choices=[("new", "New"), ("pending", "Pending"), ("paid", "Paid"), ("underpaid", "Underpaid"), ("overpaid", "Overpaid"), ("expired", "Expired"), ("cancelled", "Cancelled")], default="new", max_length=16)),
                ("expires_at", models.DateTimeField()),
                ("issued_at", models.DateTimeField(auto_now_add=True)),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="invoices", to="billing.project")),
            ],
        ),
        migrations.CreateModel(
            name="Payment",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("transaction_id", models.CharField(max_length=128, unique=True)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=18, validators=[django.core.validators.MinValueValidator(0)])),
                ("currency", models.CharField(max_length=3)),
                ("received_at", models.DateTimeField()),
                ("exchange_rate", models.DecimalField(blank=True, decimal_places=8, max_digits=20, null=True)),
                ("converted_amount", models.DecimalField(decimal_places=2, max_digits=18)),
                ("invoice", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="payments", to="billing.invoice")),
            ],
        ),
        migrations.CreateModel(
            name="ExchangeRate",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("base_currency", models.CharField(max_length=3)),
                ("quote_currency", models.CharField(max_length=3)),
                ("rate", models.DecimalField(decimal_places=8, max_digits=20, validators=[django.core.validators.MinValueValidator(0)])),
                ("captured_at", models.DateTimeField()),
            ],
        ),
        migrations.CreateModel(
            name="LedgerEntry",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("entry_type", models.CharField(choices=[("payment", "Payment"), ("fee", "Fee"), ("adjustment", "Adjustment")], max_length=16)),
                ("direction", models.CharField(choices=[("credit", "Credit"), ("debit", "Debit")], max_length=8)),
                ("amount", models.DecimalField(decimal_places=2, max_digits=18, validators=[django.core.validators.MinValueValidator(0)])),
                ("currency", models.CharField(max_length=3)),
                ("occurred_at", models.DateTimeField()),
                ("invoice", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="ledger_entries", to="billing.invoice")),
                ("merchant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="ledger_entries", to="billing.merchant")),
                ("payment", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="ledger_entries", to="billing.payment")),
                ("project", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="ledger_entries", to="billing.project")),
            ],
        ),
        migrations.CreateModel(
            name="NotificationDelivery",
            fields=[
                ("id", models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("status", models.CharField(choices=[("pending", "Pending"), ("in_progress", "In progress"), ("sent", "Sent"), ("failed", "Failed")], default="pending", max_length=16)),
                ("payload", models.JSONField()),
                ("signature", models.CharField(max_length=128)),
                ("attempts", models.PositiveIntegerField(default=0)),
                ("next_attempt_at", models.DateTimeField(blank=True, null=True)),
                ("last_error", models.TextField(blank=True)),
                ("delivered_at", models.DateTimeField(blank=True, null=True)),
                ("idempotency_key", models.CharField(max_length=128, unique=True)),
                ("invoice", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="notifications", to="billing.invoice")),
            ],
        ),
        migrations.AddConstraint("project", models.UniqueConstraint(fields=("merchant", "name"), name="uniq_project_name_per_merchant")),
        migrations.AddIndex("project", models.Index(fields=("merchant", "is_active"), name="project_merchant_active_idx")),
        migrations.AddConstraint("invoice", models.UniqueConstraint(fields=("project", "merchant_invoice_id"), name="uniq_merchant_invoice_per_project")),
        migrations.AddConstraint("invoice", models.CheckConstraint(condition=models.Q(amount__gt=0), name="invoice_amount_gt_zero")),
        migrations.AddIndex("invoice", models.Index(fields=("project", "status"), name="invoice_project_status_idx")),
        migrations.AddIndex("invoice", models.Index(fields=("expires_at", "status"), name="invoice_expiry_status_idx")),
        migrations.AddIndex("invoice", models.Index(fields=("project", "issued_at"), name="invoice_project_issued_idx")),
        migrations.AddConstraint("payment", models.CheckConstraint(condition=models.Q(amount__gt=0), name="payment_amount_gt_zero")),
        migrations.AddConstraint("payment", models.CheckConstraint(condition=models.Q(converted_amount__gt=0), name="payment_converted_gt_zero")),
        migrations.AddIndex("payment", models.Index(fields=("invoice", "received_at"), name="payment_invoice_received_idx")),
        migrations.AddIndex("payment", models.Index(fields=("invoice", "transaction_id"), name="payment_invoice_tx_idx")),
        migrations.AddConstraint("exchangerate", models.CheckConstraint(condition=models.Q(rate__gt=0), name="rate_gt_zero")),
        migrations.AddConstraint("exchangerate", models.UniqueConstraint(fields=("base_currency", "quote_currency", "captured_at"), name="uniq_rate_snapshot")),
        migrations.AddIndex("exchangerate", models.Index(fields=("base_currency", "quote_currency", "captured_at"), name="rate_lookup_idx")),
        migrations.AddConstraint("ledgerentry", models.CheckConstraint(condition=models.Q(amount__gt=0), name="ledger_amount_gt_zero")),
        migrations.AddConstraint("ledgerentry", models.UniqueConstraint(condition=models.Q(payment__isnull=False), fields=("payment", "entry_type"), name="uniq_payment_ledger_entry_type")),
        migrations.AddIndex("ledgerentry", models.Index(fields=("merchant", "currency", "occurred_at"), name="ledger_balance_idx")),
        migrations.AddIndex("ledgerentry", models.Index(fields=("merchant", "invoice", "occurred_at"), name="ledger_report_invoice_idx")),
        migrations.AddIndex("ledgerentry", models.Index(fields=("invoice", "entry_type"), name="ledger_invoice_type_idx")),
        migrations.AddIndex("notificationdelivery", models.Index(fields=("status", "next_attempt_at"), name="notif_retry_idx")),
        migrations.AddIndex("notificationdelivery", models.Index(fields=("invoice", "status"), name="notif_invoice_status_idx")),
    ]
