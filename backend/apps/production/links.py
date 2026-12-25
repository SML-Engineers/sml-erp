"""The job or production order a cost belongs to (backlog P3-13; spec 7.7): resolved from the
number the Accountant types on a voucher line or a supplier invoice line."""

from .models import JobOrder, ProductionOrder

OPEN_FOR_COSTS = ("released", "completed")


class OrderNotFound(Exception):
    pass


def order_for(text) -> tuple[JobOrder | None, ProductionOrder | None, str]:
    """(job, production order, number) for a number; nothing for a blank. Only a released or
    completed order takes costs."""
    number = " ".join(str(text or "").split()).upper()
    if not number:
        return None, None, ""
    job = JobOrder.objects.filter(number=number).first()
    order = None if job else ProductionOrder.objects.filter(number=number).first()
    found = job or order
    if found is None:
        raise OrderNotFound(f"There is no job order or production order {number}.")
    if found.status not in OPEN_FOR_COSTS:
        raise OrderNotFound(
            f"{number} is {found.get_status_display().lower()}: costs go to a released or "
            "completed order."
        )
    return job, order, number


def for_sales_line(line) -> list[dict]:
    """The production orders and jobs making a sales order line, with how many good pieces
    they have made (retest round 3, owner: shown on the sales order page)."""
    from . import job_cards, orders

    out = []
    for order in ProductionOrder.objects.filter(sales_line=line).order_by("pk"):
        out.append(_row("order", order, orders.made_of(order)))
    for job in JobOrder.objects.filter(sales_line=line).select_related("set_part").order_by("pk"):
        row = _row("job", job, job_cards.finished(job))
        # A part of a set (owner, 25 Dec 2026): which part the job makes.
        if job.set_part_id:
            row["set_part"] = job.set_part.description
        out.append(row)
    return out


def _row(kind: str, found, made) -> dict:
    return {
        "kind": kind,
        "id": found.pk,
        "number": found.number,
        "status": found.status,
        "status_label": found.get_status_display(),
        "quantity": f"{found.quantity.normalize():f}",
        "made": f"{made.normalize():f}" if made else "0",
    }
