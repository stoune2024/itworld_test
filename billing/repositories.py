from django.db.models import Case, DecimalField, F, Sum, Value, When

from .models import Invoice, LedgerEntry, Payment, Project


class InvoiceRepository:
    @staticmethod
    def get_for_project(invoice_id, project: Project, for_update: bool = False) -> Invoice:
        qs = Invoice.objects.filter(id=invoice_id, project=project)
        if for_update:
            qs = qs.select_for_update()
        return qs.get()

    @staticmethod
    def get_by_merchant_id(project: Project, merchant_invoice_id: str) -> Invoice | None:
        return Invoice.objects.filter(project=project, merchant_invoice_id=merchant_invoice_id).first()


class LedgerRepository:
    @staticmethod
    def merchant_balances(merchant_id):
        signed = Case(
            When(direction=LedgerEntry.Direction.CREDIT, then=F("amount")),
            default=-F("amount"),
            output_field=DecimalField(max_digits=20, decimal_places=2),
        )
        return (
            LedgerEntry.objects.filter(merchant_id=merchant_id)
            .values("currency")
            .annotate(balance=Sum(signed, default=Value(0)))
            .order_by("currency")
        )
