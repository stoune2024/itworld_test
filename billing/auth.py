import hashlib
import hmac
import secrets

from django.conf import settings
from django.http import JsonResponse

from .models import Project


def digest_api_key(raw_key: str) -> str:
    return hmac.new(settings.API_KEY_PEPPER.encode(), raw_key.encode(), hashlib.sha256).hexdigest()


def generate_api_key() -> str:
    return secrets.token_urlsafe(32)


def get_project_from_request(request) -> Project | None:
    raw_key = request.headers.get("X-Api-Key", "")
    if not raw_key:
        return None
    digest = digest_api_key(raw_key)
    return (
        Project.objects.select_related("merchant")
        .filter(api_key_digest=digest, is_active=True, merchant__status="active")
        .first()
    )


def unauthorized() -> JsonResponse:
    return JsonResponse(
        {"error": {"code": "authentication_required", "message": "Valid X-Api-Key is required"}},
        status=401,
    )


def internal_authorized(request) -> bool:
    supplied = request.headers.get("X-Internal-Token", "")
    return bool(supplied) and hmac.compare_digest(supplied, settings.INTERNAL_API_TOKEN)
