from billing.domain import InvoiceStateMachine


def test_terminal_statuses_have_no_outgoing_transitions():
    sm = InvoiceStateMachine()
    for terminal in ("paid", "overpaid", "expired", "cancelled"):
        assert sm.TRANSITIONS[terminal] == set()


def test_new_invoice_can_be_paid_or_underpaid():
    sm = InvoiceStateMachine()
    assert sm.can_transition("new", "paid")
    assert sm.can_transition("new", "underpaid")
    assert not sm.can_transition("paid", "underpaid")
