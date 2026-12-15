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


def test_the_stores_people_see_the_stores_but_do_not_set_them_up():
    """Retest round 3: the Stores work page's Store list was empty for the Stores Manager."""
    from .test_access import as_user, person

    stores_person = person("st@sml.lk", "store_supervisor", all_divisions=True)
    listed = as_user(stores_person).get("/api/v1/stores/")
    assert listed.status_code == 200
    assert "IM-MAIN" in {s["code"] for s in listed.json()}
    made = as_user(stores_person).post(
        "/api/v1/stores/", {"code": "X1", "name": "X", "division": "IM"}, format="json"
    )
    assert made.status_code in (400, 403)
    sales = person("sa@sml.lk", "sales_executive", all_divisions=True)
    assert as_user(sales).get("/api/v1/stores/").status_code == 403


def test_internal_jobs_are_made_in_a_production_division_workshop_first():
    """Retest round 3: a new internal job started on Head Office and never reached the
    workshop's shift report."""
    from .test_access import as_user, person

    planner_all = person("pl@sml.lk", "production_planner", all_divisions=True)
    listed = as_user(planner_all).get("/api/v1/job-orders/").json()["divisions"]
    assert listed[0] == "WS" and "HO" not in listed
    with pytest.raises(JobError, match="Choose the division that does the work"):
        jobs.create(
            planner_all,
            {
                "purpose": "tools",
                "division": "HO",
                "description": "Drill jig",
                "quantity": "1",
                "due_date": (TODAY + timedelta(days=5)).isoformat(),
            },
        )


def test_a_job_for_a_sales_line_takes_the_lines_part(
    planner,  # noqa: F811
    shaft,  # noqa: F811
    shaft_order,  # noqa: F811
):
    """Retest round 3: the part code was left blank and the error said "no item (blank)"."""
    line_ = shaft_order.lines.get()  # "Drive shaft": the part SH-100's name
    assert orders.part_for_line(line_).code == "SH-100"
    listed = orders.sales_lines(planner)
    assert next(r for r in listed if r["id"] == line_.pk)["part"] == "SH-100"
    job = jobs.create(
        planner,
        {
            "purpose": "sales",
            "sales_line": line_.pk,
            "quantity": "5",
            "due_date": (TODAY + timedelta(days=14)).isoformat(),
        },
    )
    assert job.item.code == "SH-100"


def test_a_drafts_lines_offer_sections_machines_and_types(planner, shaft):  # noqa: F811
    """Retest round 3: section, machine and material type were typed codes ("raw")."""
    job = jobs.create(
        planner,
        {
            "purpose": "tools",
            "division": "WS",
            "description": "Drill jig",
            "quantity": "1",
            "due_date": (TODAY + timedelta(days=5)).isoformat(),
        },
    )
    choices = jobs.payload(job, planner)["choices"]
    lathe = next(s for s in choices["sections"] if s["code"] == "M-LAT")
    assert {"code": "M-LAT-01", "name": "Lathe 1"} in lathe["machines"]
    assert not any(s["code"].startswith("IM") for s in choices["sections"])
    assert {"value": "raw", "label": "Raw material"} in choices["line_types"]


def test_the_sales_order_shows_the_jobs_making_each_line(
    five_made,
    executive,  # noqa: F811
    shaft_order,  # noqa: F811
):
    """Retest round 3 (owner): the sales order page shows its production and what is made."""
    from .test_access import as_user

    job, _ = five_made
    body = as_user(executive).get(f"/api/v1/sales-orders/{shaft_order.pk}/").json()
    assert body["lines"][0]["production"] == [
        {
            "kind": "job",
            "id": job.pk,
            "number": job.number,
            "status": "released",
            "status_label": "Released",
            "quantity": "20",
            "made": "5",
        }
    ]
