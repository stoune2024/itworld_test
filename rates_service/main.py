from datetime import datetime
from decimal import Decimal
from functools import lru_cache

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel

app = FastAPI(title="ITWorld Rates Service", version="1.0.0")

# Демонстрационный справочник живёт только в бонусном сервисе.
# В боевой версии здесь был бы адаптер внешнего провайдера и отдельное хранилище курсов.
_RATES = {
    ("USD", "EUR"): Decimal("0.92000000"),
    ("EUR", "USD"): Decimal("1.08695652"),
    ("USD", "RUB"): Decimal("80.00000000"),
    ("RUB", "USD"): Decimal("0.01250000"),
    ("USD", "GBP"): Decimal("0.78000000"),
    ("GBP", "USD"): Decimal("1.28205128"),
}


class RateResponse(BaseModel):
    base: str
    quote: str
    rate: Decimal
    as_of: datetime
    cached: bool


@lru_cache(maxsize=256)
def cached_rate(base: str, quote: str) -> Decimal:
    if base == quote:
        return Decimal("1")
    try:
        return _RATES[(base, quote)]
    except KeyError as exc:
        raise KeyError((base, quote)) from exc


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/rates", response_model=RateResponse)
def rates(
    base: str = Query(min_length=3, max_length=3),
    quote: str = Query(min_length=3, max_length=3),
    at: datetime | None = None,
):
    base = base.upper()
    quote = quote.upper()
    try:
        value = cached_rate(base, quote)
    except KeyError:
        raise HTTPException(status_code=503, detail="Rate unavailable")
    return RateResponse(
        base=base,
        quote=quote,
        rate=value,
        as_of=at or datetime.now().astimezone(),
        cached=cached_rate.cache_info().hits > 0,
    )
