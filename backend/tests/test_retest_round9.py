"""Retest round 9 (one order end to end, 23 Dec 2026).

- A sales line made on a job or production order leaves from stock: emptying "Part from
  stock" on the delivery note no longer lets the goods out without being made.
- A new moulding run starts at the machine's last shot counter from earlier reports.
"""

from datetime import timedelta

import pytest

from apps.production import shift_reports
from apps.sales import deliveries
from apps.sales.services import SalesError

from .test_job_orders import accountant, manager, planner, shaft  # noqa: F401
from .test_order_close import dispatcher, shaft_order  # noqa: F401
from .test_production_orders import cap, for_stock, storeman  # noqa: F401
from .test_retest_round3 import make_job
from .test_sales_orders import call_offs, director, executive, unilever  # noqa: F401
from .test_shift_reports import TODAY, at, clock, press, released, run, supervisor  # noqa: F401

pytestmark = pytest.mark.django_db


def test_a_line_made_on_a_job_cannot_leave_without_its_part(
    executive,  # noqa: F811
    planner,  # noqa: F811
    shaft_order,  # noqa: F811
):
    line = shaft_order.lines.get()
    # Before any job, a line with no part may be delivered as it is (e.g. a service).
    note = deliveries.create(
        executive, shaft_order, lines=[deliveries.LineInput(line, "2", item=None)]
    )
    make_job(planner, shaft_order)
    with pytest.raises(SalesError, match="SH-100 is made for this line .* must leave from stock"):
        deliveries.create(
            executive, shaft_order, lines=[deliveries.LineInput(line, "2", item=None)]
        )
    # A draft made before the job cannot be issued without the part either.
    with pytest.raises(SalesError, match="must leave from stock"):
        deliveries.issue(dispatcher(), note)
    # Left as it is, the line takes the job's part (and stock is checked as before).
    draft = deliveries.create(executive, shaft_order, lines=[deliveries.LineInput(line, "2")])
    assert draft.lines.get().item.code == "SH-100"


def test_a_new_run_starts_at_the_machines_last_counter(
    clock,  # noqa: F811
    supervisor,  # noqa: F811
    press,  # noqa: F811
    released,  # noqa: F811
):
    yesterday = TODAY - timedelta(days=1)
    clock["now"] = at(10, day=yesterday)
    before = shift_reports.open_report(
        supervisor, {"section": "IM-MLD", "shift": "G", "day": yesterday.isoformat()}
    )
    shift_reports.save(supervisor, before, {"runs": [run(released)]})  # counter 1000 to 1500

    clock["now"] = at(10)
    report = shift_reports.open_report(
        supervisor, {"section": "IM-MLD", "shift": "G", "day": TODAY.isoformat()}
    )
    machines = shift_reports.payload(report, supervisor)["options"]["machines"]
    assert [(m["code"], m["last_counter"]) for m in machines] == [("IMM-250", 1500)]
    # Yesterday's own report does not count its own run as an earlier reading.
    machines = shift_reports.payload(before, supervisor)["options"]["machines"]
    assert machines[0]["last_counter"] is None
