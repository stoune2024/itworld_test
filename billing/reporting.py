from datetime import datetime
from django.db import connection


def merchant_report(*, merchant_id, date_from: datetime, date_to: datetime, group_by: str):
    if group_by == "day":
        group_expr = "(i.issued_at AT TIME ZONE 'UTC')::date"
        group_alias = "group_day"
        order_expr = "group_day"
        select_group = f"{group_expr} AS {group_alias}, NULL::uuid AS project_id, NULL::text AS project_name"
        group_clause = group_expr
    else:
        group_expr = "i.project_id"
        group_alias = "project_id"
        order_expr = "project_id"
        select_group = "NULL::date AS group_day, i.project_id AS project_id, p.name AS project_name"
        group_clause = "i.project_id, p.name"

    sql = f"""
        SELECT
            {select_group},
            COUNT(*) AS invoices_issued,
            COUNT(*) FILTER (WHERE i.status IN ('paid', 'overpaid')) AS invoices_paid,
            COALESCE(SUM(i.amount), 0) AS amount_issued,
            COALESCE(SUM(pa.received_amount), 0) AS amount_received,
            COALESCE(SUM(fees.fee_amount), 0) AS commission_amount,
            CASE WHEN COUNT(*) = 0 THEN 0
                 ELSE ROUND(
                    COUNT(*) FILTER (WHERE i.status IN ('paid', 'overpaid'))::numeric
                    / COUNT(*)::numeric, 4
                 )
            END AS conversion
        FROM billing_invoice i
        JOIN billing_project p ON p.id = i.project_id
        LEFT JOIN (
            SELECT invoice_id, SUM(converted_amount) AS received_amount
            FROM billing_payment
            GROUP BY invoice_id
        ) pa ON pa.invoice_id = i.id
        LEFT JOIN (
            SELECT invoice_id, SUM(amount) AS fee_amount
            FROM billing_ledgerentry
            WHERE entry_type = 'fee' AND direction = 'debit'
            GROUP BY invoice_id
        ) fees ON fees.invoice_id = i.id
        WHERE p.merchant_id = %s
          AND i.issued_at >= %s
          AND i.issued_at < %s
        GROUP BY {group_clause}
        ORDER BY {order_expr}
    """
    with connection.cursor() as cursor:
        cursor.execute(sql, [str(merchant_id), date_from, date_to])
        columns = [column[0] for column in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]


def report_sql() -> str:
    return """See billing.reporting.merchant_report(). PostgreSQL aggregates payments and fees per invoice before joining the invoice dimension, preventing join fan-out. Indexes: billing_invoice(project_id, issued_at), billing_project(merchant_id), billing_payment(invoice_id), billing_ledgerentry(invoice_id, entry_type)."""
