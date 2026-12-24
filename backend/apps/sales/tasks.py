from celery import shared_task


@shared_task
def expire_quotations() -> int:
    """Daily (P15-06): approved and sent quotations past their validity date become Expired."""
    from .workflow import expire_due

    return expire_due()


@shared_task
def post_due_cheques() -> int:
    """Daily (P2-07): approved post-dated cheques from customers are posted on their date."""
    from .receipts import post_due

    return post_due()


@shared_task
def send_payment_reminders() -> int:
    """Daily (P2-08): statements emailed to customers with reminders on and overdue invoices."""
    from .receivables import send_reminders

    return send_reminders()


@shared_task
def analyse_drawing(analysis_id: int) -> None:
    """Claude reads a quotation line's drawings and proposes the machining (owner, 24 Dec
    2026); a minute or two, so it runs in the background."""
    from .drawing_analysis import run

    run(analysis_id)
