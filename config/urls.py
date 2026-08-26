from django.urls import path

from billing.views import (
    CancelInvoiceView,
    CreateInvoiceView,
    InvoiceDetailView,
    MerchantBalanceView,
    MerchantReportView,
    InternalPaymentView,
)

urlpatterns = [
    path("api/v1/invoices/", CreateInvoiceView.as_view()),
    path("api/v1/invoices/<uuid:invoice_id>/", InvoiceDetailView.as_view()),
    path("api/v1/invoices/<uuid:invoice_id>/cancel/", CancelInvoiceView.as_view()),
    path("api/v1/merchants/<uuid:merchant_id>/balance/", MerchantBalanceView.as_view()),
    path("api/v1/merchants/<uuid:merchant_id>/report/", MerchantReportView.as_view()),
    path("internal/payments/", InternalPaymentView.as_view()),
]
