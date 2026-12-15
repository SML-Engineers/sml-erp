"""Retest round 3 (Production): fixes found by walking through the production pages.

- A job for a sales line completed with pieces still in work needs a reason, and material the
  pieces started did not use goes back to stores first, so its cost does not land on the few
  pieces made. What was not made can then go on a new job.
"""

from datetime import timedelta
from decimal import Decimal as D

import pytest

from apps.production import jobs, orders, shift_approval, shift_reports
from apps.production.jobs import JobError

from .test_job_cards import line, open_report, save, supervisor  # noqa: F401
from .test_job_orders import accountant, give, manager, planner, shaft, storeman  # noqa: F401
from .test_order_close import ONE_OP, shaft_order  # noqa: F401
from .test_sales_orders import call_offs, director, executive, unilever  # noqa: F401
from .test_shift_reports import TODAY, clock  # noqa: F401

pytestmark = pytest.mark.django_db


def make_job(planner, shaft_order, quantity="20"):  # noqa: F811
    job = jobs.create(
        planner,
        {
            "purpose": "sales",
            "sales_line": shaft_order.lines.get().pk,
            "item": "SH-100",
            "quantity": quantity,
            "due_date": (TODAY + timedelta(days=14)).isoformat(),
            "operations": ONE_OP,
        },
    )
    return jobs.release(planner, job)


@pytest.fixture
def five_made(
    django_capture_on_commit_callbacks,
    clock,  # noqa: F811
    planner,  # noqa: F811
    manager,  # noqa: F811
    storeman,  # noqa: F811
    supervisor,  # noqa: F811
    shaft,  # noqa: F811
    shaft_order,  # noqa: F811
):
    """A job for the 20 shafts: 20 kg of EN8 issued (2.1 kg a shaft); 5 turned, 15 in hand."""
    job = make_job(planner, shaft_order)
    with django_capture_on_commit_callbacks(execute=True):
        issue = give(storeman, job, ("EN8-50", "20", "A"))
        report = open_report(supervisor, "M-LAT")
        save(supervisor, report, line(job, 10, completed="5", machine="M-LAT-01"))
        shift_reports.submit(supervisor, report)
        shift_approval.decide(manager, report, "approve")
    return job, issue


def test_completing_a_job_short_needs_a_reason_and_the_unused_bar_back(
    five_made,
    planner,  # noqa: F811
    storeman,  # noqa: F811
    shaft_order,  # noqa: F811
):
    job, issue = five_made
    with pytest.raises(JobError, match="15 of 20 pieces of .* are still in work: give the reason"):
        jobs.complete(planner, job)
    # 5 shafts started could use 10.5 kg; 9.5 kg of the 20 must come back first.
    with pytest.raises(JobError, match="Return the material .*: 9.5 kg of EN8-50"):
        jobs.complete(planner, job, "Customer cut the order")
    jobs.give_back(
        storeman,
        job,
        {"issue": issue.pk, "lines": [{"line": issue.lines.get().pk, "quantity": "9.5"}]},
    )
    job = jobs.complete(planner, job, "Customer cut the order")
    assert (job.status, job.end_reason) == ("completed", "Customer cut the order")
    assert job.completion.quantity == D("5")
    # The 15 not made can go on a new job for the same sales line.
    line_ = shaft_order.lines.get()
    assert line_.quantity - orders.planned_for(line_) == D("15")
    again = make_job(planner, shaft_order, quantity="15")
    assert again.status == "released"
    with pytest.raises(JobError, match="0 pcs left to make"):
        make_job(planner, shaft_order, quantity="1")
