from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

MONEY_QUANT = Decimal("0.01")
RATE_QUANT = Decimal("0.00000001")
MIN_FEE = Decimal("0.50")
FEE_RATE = Decimal("0.01")
OVERPAY_THRESHOLD = Decimal("0.01")


class DomainError(Exception):
    code = "domain_error"
    status_code = 400


class InvalidInvoiceTransition(DomainError):
    code = "invalid_invoice_transition"


class PaymentRejected(DomainError):
    code = "payment_rejected"


class RateUnavailable(DomainError):
    code = "rate_unavailable"


@dataclass(frozen=True)
class PaymentOutcome:
    status: str
    converted_amount: Decimal
    is_terminal: bool


def money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)


def fee_for(amount: Decimal) -> Decimal:
    return max(money(amount * FEE_RATE), MIN_FEE)


def determine_payment_status(invoice_amount: Decimal, total_received: Decimal) -> str:
    if total_received == invoice_amount:
        return "paid"
    if total_received > invoice_amount:
        over_threshold = invoice_amount * (Decimal("1") + OVERPAY_THRESHOLD)
        return "overpaid" if total_received > over_threshold else "paid"
    return "underpaid"


class InvoiceStateMachine:
    TRANSITIONS = {
        "new": {"pending", "paid", "underpaid", "overpaid", "cancelled", "expired"},
        "pending": {"paid", "underpaid", "overpaid", "cancelled", "expired"},
        "underpaid": {"paid", "underpaid", "overpaid", "cancelled", "expired"},
        "paid": set(),
        "overpaid": set(),
        "expired": set(),
        "cancelled": set(),
    }

    def can_transition(self, current: str, target: str) -> bool:
        return target in self.TRANSITIONS.get(current, set())

    def transition(self, current: str, target: str) -> str:
        if current == target:
            return current
        if not self.can_transition(current, target):
            raise InvalidInvoiceTransition(f"Cannot transition invoice from {current} to {target}")
        return target
