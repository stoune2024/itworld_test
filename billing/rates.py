from datetime import datetime
from decimal import Decimal

import httpx
from django.conf import settings

from .domain import RATE_QUANT, RateUnavailable


class RateProvider:
    def get_rate(self, base: str, quote: str, at: datetime) -> Decimal:
        raise NotImplementedError


class HttpRateProvider(RateProvider):
    def __init__(self, base_url: str | None = None, timeout: float = 2.0):
        self.base_url = base_url or settings.RATES_SERVICE_URL
        self.timeout = timeout

    def get_rate(self, base: str, quote: str, at: datetime) -> Decimal:
        if base == quote:
            return Decimal("1").quantize(RATE_QUANT)
        try:
            response = httpx.get(
                f"{self.base_url.rstrip('/')}/rates",
                params={"base": base, "quote": quote, "at": at.isoformat()},
                timeout=self.timeout,
            )
            response.raise_for_status()
            value = Decimal(str(response.json()["rate"]))
            return value.quantize(RATE_QUANT)
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            raise RateUnavailable(f"Rate service unavailable for {base}/{quote}") from exc
