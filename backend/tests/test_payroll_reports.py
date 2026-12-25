# ruff: noqa: F811 - fixtures of other test modules are imported and used by name
"""Employee list and time summary by pay type (owner, 25 Dec 2026, group 5)."""

import pytest

from .test_access import as_user, may_download, person
from .test_overtime import OCT, director, hr, kamal, october  # noqa: F401

pytestmark = pytest.mark.django_db


def test_time_summary_by_pay_type(hr, october):
    api = as_user(may_download(hr))
    params = {"division": october.division.code, "month": f"{OCT:%Y-%m}"}
    got = api.get("/api/v1/payroll-reports/time-summary/", params)
    assert got.status_code == 200, got.data
    (row,) = got.data["rows"]
    # Overtime 180 min on working days, 240 on the Sunday, 135 on the Poya day.
    assert (row["ot_working"], row["ot_sunday"], row["ot_holiday"]) == ("3.00", "4.00", "2.25")
    assert (row["days_worked"], row["absent_days"], row["nopay"]) == (9, 16, "2.25")
    for fmt in ("xlsx", "pdf"):
        assert (
            api.get("/api/v1/payroll-reports/time-summary/", params | {"export": fmt}).status_code
            == 200
        )
    sales = as_user(person("sales@sml.lk", "sales_executive", all_divisions=True))
    assert sales.get("/api/v1/payroll-reports/time-summary/", params).status_code == 403


def test_the_employee_list_leaves_out_personal_data(hr, kamal):
    api = as_user(may_download(hr))
    got = api.get("/api/v1/employees/list/")
    assert got.status_code == 200
    (row,) = got.data["rows"]
    assert row["number"] == kamal.number
    assert not {"nic", "account_number", "date_of_birth", "address"} & set(row)
    assert api.get("/api/v1/employees/list/", {"export": "pdf"}).status_code == 200
    sales = as_user(person("sales@sml.lk", "sales_executive", all_divisions=True))
    assert sales.get("/api/v1/employees/list/").status_code == 403
