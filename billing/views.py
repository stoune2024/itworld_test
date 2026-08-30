import json
from datetime import datetime, timezone as dt_timezone
from decimal import Decimal, InvalidOperation

from django.http import JsonResponse
from django.views import View
from django.db import DatabaseError
from django.utils import timezone

from .auth import get_project_from_request, internal_authorized, unauthorized
from .domain import DomainError, InvalidInvoiceTransition, PaymentRejected
from .models import Invoice, LedgerEntry
from .reporting import merchant_report
from .repositories import LedgerRepository
from .schemas import InvoiceCreateInput, PaymentInput
from .services import InvoiceService, PaymentService
from .rates import HttpRateProvider


def error_response(code: str, message: str, status: int = 400, details=None):
    body = {"error": {"code": code, "message": message}}
    if details is not None:
        body["error"]["details"] = details
    return JsonResponse(body, status=status)


def json_body(request):
    if not request.body:
        return {}
    try:
        return json.loads(request.body)
    except json.JSONDecodeError:
        raise ValueError("Invalid JSON")


def serialize_invoice(invoice: Invoice) -> dict:
    payments = list(invoice.payments.order_by("received_at", "id").values(
        "id", "transaction_id", "amount", "currency", "received_at", "exchange_rate", "converted_amount"
    ))
    for payment in payments:
        for field in ("amount", "exchange_rate", "converted_amount"):
            if payment[field] is not None:
                payment[field] = str(payment[field])
        payment["id"] = str(payment["id"])
        payment["received_at"] = payment["received_at"].isoformat()
    total = sum((Decimal(str(p["converted_amount"])) for p in payments), Decimal("0"))
    remaining = max(invoice.amount - total, Decimal("0"))
    return {
        "id": str(invoice.id),
        "merchant_invoice_id": invoice.merchant_invoice_id,
        "amount": str(invoice.amount),
        "currency": invoice.currency,
        "status": invoice.status,
        "expires_at": invoice.expires_at.isoformat(),
        "issued_at": invoice.issued_at.isoformat(),
        "total_received": str(total),
        "remaining_to_pay": str(remaining.quantize(Decimal("0.01"))),
        "payments": payments,
    }


class ProjectAuthMixin:
    def authenticated_project(self, request):
        project = get_project_from_request(request)
        if not project:
            return None, unauthorized()
        return project, None


class CreateInvoiceView(ProjectAuthMixin, View):
    def post(self, request):
        project, response = self.authenticated_project(request)
        if response:
            return response
        try:
            data = InvoiceCreateInput.model_validate(json_body(request))
        except Exception as exc:
            return error_response("validation_error", "Invalid request payload", 422, str(exc))
        if data.expires_at <= timezone.now():
            return error_response("invalid_expiration", "expires_at must be in the future", 422)
        invoice, created = InvoiceService.create_invoice(
            project,
            merchant_invoice_id=data.merchant_invoice_id,
            amount=data.amount,
            currency=data.currency,
            expires_at=data.expires_at,
        )
        return JsonResponse(serialize_invoice(invoice), status=201 if created else 200)


class InvoiceDetailView(ProjectAuthMixin, View):
    def get(self, request, invoice_id):
        project, response = self.authenticated_project(request)
        if response:
            return response
        try:
            invoice = Invoice.objects.prefetch_related("payments").get(id=invoice_id, project=project)
        except Invoice.DoesNotExist:
            return error_response("not_found", "Invoice not found", 404)
        return JsonResponse(serialize_invoice(invoice))


class CancelInvoiceView(ProjectAuthMixin, View):
    def post(self, request, invoice_id):
        project, response = self.authenticated_project(request)
        if response:
            return response
        try:
            invoice = Invoice.objects.get(id=invoice_id, project=project)
            invoice = InvoiceService.cancel(invoice)
        except Invoice.DoesNotExist:
            return error_response("not_found", "Invoice not found", 404)
        except InvalidInvoiceTransition as exc:
            return error_response("invalid_invoice_transition", str(exc), 409)
        return JsonResponse({"id": str(invoice.id), "status": invoice.status})


class InternalPaymentView(View):
    def post(self, request):
        if not internal_authorized(request):
            return error_response("authentication_required", "Valid X-Internal-Token is required", 401)
        try:
            data = PaymentInput.model_validate(json_body(request))
            invoice_id = data.invoice_id
        except Exception as exc:
            return error_response("validation_error", "Invalid request payload", 422, str(exc))
        try:
            provider = HttpRateProvider()
            payment, invoice, created = PaymentService(provider).capture(
                invoice_id=invoice_id,
                transaction_id=data.transaction_id,
                amount=data.amount,
                currency=data.currency,
                received_at=data.received_at,
            )
        except Invoice.DoesNotExist:
            return error_response("not_found", "Invoice not found", 404)
        except (DomainError, DatabaseError) as exc:
            code = getattr(exc, "code", "payment_failed")
            status = getattr(exc, "status_code", 409)
            return error_response(code, str(exc), status)
        return JsonResponse(
            {
                "payment_id": str(payment.id),
                "invoice_id": str(invoice.id),
                "transaction_id": payment.transaction_id,
                "status": invoice.status,
                "converted_amount": str(payment.converted_amount),
                "created": created,
            },
            status=201 if created else 200,
        )


class MerchantBalanceView(ProjectAuthMixin, View):
    def get(self, request, merchant_id):
        project, response = self.authenticated_project(request)
        if response:
            return response
        if str(project.merchant_id) != str(merchant_id):
            return error_response("not_found", "Merchant not found", 404)
        rows = LedgerRepository.merchant_balances(merchant_id)
        return JsonResponse({"merchant_id": str(merchant_id), "balances": [{"currency": r["currency"], "balance": str(r["balance"] or 0)} for r in rows]})


class MerchantReportView(ProjectAuthMixin, View):
    def get(self, request, merchant_id):
        project, response = self.authenticated_project(request)
        if response:
            return response
        if str(project.merchant_id) != str(merchant_id):
            return error_response("not_found", "Merchant not found", 404)
        try:
            date_from = datetime.fromisoformat(request.GET["date_from"]).astimezone(dt_timezone.utc)
            date_to = datetime.fromisoformat(request.GET["date_to"]).astimezone(dt_timezone.utc)
            group_by = request.GET.get("group_by", "day")
            if group_by not in {"day", "project"} or date_from >= date_to:
                raise ValueError
        except (KeyError, ValueError, TypeError):
            return error_response("validation_error", "date_from/date_to ISO-8601 and group_by=day|project are required", 422)
        rows = merchant_report(merchant_id=merchant_id, date_from=date_from, date_to=date_to, group_by=group_by)
        for row in rows:
            for key, value in list(row.items()):
                if isinstance(value, Decimal):
                    row[key] = str(value)
            for key, value in list(row.items()):
                if hasattr(value, "isoformat"):
                    row[key] = value.isoformat()
        return JsonResponse({"merchant_id": str(merchant_id), "group_by": group_by, "items": rows})
