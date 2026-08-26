from django.core.management.base import BaseCommand
from django.utils import timezone
from datetime import timedelta

from billing.auth import digest_api_key, generate_api_key
from billing.models import Merchant, Project


class Command(BaseCommand):
    help = "Create a demo merchant/project and print credentials."

    def handle(self, *args, **options):
        merchant, _ = Merchant.objects.get_or_create(name="Demo Merchant")
        raw_key = generate_api_key()
        project = Project.objects.create(
            merchant=merchant,
            name=f"Demo Project {timezone.now():%Y%m%d%H%M%S}",
            api_key_digest=digest_api_key(raw_key),
            callback_url="http://localhost:9000/webhook",
            callback_secret="demo-callback-secret",
        )
        self.stdout.write(f"merchant_id={merchant.id}")
        self.stdout.write(f"project_id={project.id}")
        self.stdout.write(f"X-Api-Key={raw_key}")
        self.stdout.write("X-Internal-Token=<value from INTERNAL_API_TOKEN>")
