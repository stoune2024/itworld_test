import json
from datetime import timedelta

import httpx
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from billing.models import NotificationDelivery


class Command(BaseCommand):
    help = "Deliver pending merchant notifications with at-least-once semantics."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=100)
        parser.add_argument("--timeout", type=float, default=5.0)

    def handle(self, *args, **options):
        limit = max(1, options["limit"])
        timeout = options["timeout"]
        now = timezone.now()
        delivered = failed = 0
        for _ in range(limit):
            with transaction.atomic():
                item = (
                    NotificationDelivery.objects.select_for_update(skip_locked=True)
                    .select_related("invoice__project")
                    .filter(
                        status__in=[NotificationDelivery.Status.PENDING, NotificationDelivery.Status.FAILED, NotificationDelivery.Status.IN_PROGRESS],
                    )
                    .filter(next_attempt_at__lte=now)
                    .order_by("created_at")
                    .first()
                )
                if not item:
                    break
                item.status = NotificationDelivery.Status.IN_PROGRESS
                item.attempts += 1
                item.save(update_fields=["status", "attempts", "updated_at"])

            try:
                with httpx.Client(timeout=timeout) as client:
                    response = client.post(
                        item.invoice.project.callback_url,
                        content=json.dumps(item.payload, sort_keys=True, separators=(",", ":")),
                        headers={
                            "Content-Type": "application/json",
                            "X-Signature": item.signature,
                            "X-Idempotency-Key": item.idempotency_key,
                        },
                    )
                    response.raise_for_status()
            except Exception as exc:
                with transaction.atomic():
                    NotificationDelivery.objects.filter(pk=item.pk).update(
                        status=NotificationDelivery.Status.FAILED,
                        last_error=str(exc),
                        next_attempt_at=timezone.now() + timedelta(minutes=min(60, 2 ** min(item.attempts, 6))),
                    )
                failed += 1
            else:
                with transaction.atomic():
                    NotificationDelivery.objects.filter(
                        pk=item.pk, status=NotificationDelivery.Status.IN_PROGRESS
                    ).update(
                        status=NotificationDelivery.Status.SENT,
                        delivered_at=timezone.now(),
                        next_attempt_at=None,
                        last_error="",
                    )
                delivered += 1
        self.stdout.write(self.style.SUCCESS(f"Delivered={delivered} failed={failed}"))
