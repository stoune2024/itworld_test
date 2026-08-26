from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


CURRENCIES = {"USD", "EUR", "GBP", "RUB", "CNY"}


class InvoiceCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    merchant_invoice_id: str = Field(min_length=1, max_length=128)
    amount: Decimal = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    expires_at: datetime

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        value = value.upper()
        if value not in CURRENCIES:
            raise ValueError("Unsupported currency")
        return value


class PaymentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invoice_id: str
    transaction_id: str = Field(min_length=1, max_length=128)
    amount: Decimal = Field(gt=0)
    currency: str = Field(min_length=3, max_length=3)
    received_at: datetime

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        value = value.upper()
        if value not in CURRENCIES:
            raise ValueError("Unsupported currency")
        return value


def parse_json(model_type: Any, payload: object):
    try:
        return model_type.model_validate(payload)
    except ValidationError as exc:
        raise ValueError(exc.errors()) from exc
