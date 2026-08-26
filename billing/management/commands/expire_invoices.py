from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from billing.models import Invoice
from billing.services import _ensure_terminal_notification


class Command(BaseCommand):
    help = "Expire unpaid invoices whose lifetime has ended, in batches."

    def add_arguments(self, parser):
        parser.add_argument("--batch-size", type=int, default=1000)

    def handle(self, *args, **options):
        batch_size = max(1, options["batch_size"])
        total = 0
        while True:
            ids = list(
                Invoice.objects.filter(
                    expires_at__lt=timezone.now(),
                    status__in=[Invoice.Status.NEW, Invoice.Status.PENDING, Invoice.Status.UNDERPAID],
                )
                .order_by("expires_at")
                .values_list("id", flat=True)[:batch_size]
            )
            if not ids:
                break
            with transaction.atomic():
                rows = list(Invoice.objects.select_for_update().filter(id__in=ids))
                for invoice in rows:
                    if invoice.status in {Invoice.Status.NEW, Invoice.Status.PENDING, Invoice.Status.UNDERPAID} and invoice.expires_at < timezone.now():
                        invoice.status = Invoice.Status.EXPIRED
                        invoice.save(update_fields=["status", "updated_at"])
                        _ensure_terminal_notification(invoice)
                        total += 1
        self.stdout.write(self.style.SUCCESS(f"Expired {total} invoices"))
