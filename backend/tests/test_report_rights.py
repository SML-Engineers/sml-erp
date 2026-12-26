"""Who sees each report and who downloads (backlog P2-26j; owner, 25 Dec 2026)."""

import io

import pytest
from openpyxl import load_workbook

from apps.core import access
from apps.core.models import AccessOverride, User
from apps.core.report_rights import (
    DOWNLOAD_REFUSED,
    REPORTS,
    SEE_REFUSED,
    report_for,
)
from apps.masters import customers

from .test_access import as_user, may_download, person

pytestmark = pytest.mark.django_db

TB = "/api/v1/reports/trial-balance/"


@pytest.fixture
def director():
    return person("director@sml.lk", "director", all_divisions=True)


@pytest.fixture
def accountant():
    return person("accountant@sml.lk", "accountant", all_divisions=True)


@pytest.fixture
def auditor():
    return person("auditor@sml.lk", "auditor", all_divisions=True)


def remove(user, action):
    AccessOverride.objects.create(
        user=user, action=action, effect="remove", reason="test", created_by=user
    )


def body(response):
    return b"".join(response.streaming_content) if response.streaming else response.content


# --- Starting rights -------------------------------------------------------------------


def test_only_the_director_and_the_accountant_download_at_the_start(director, accountant):
    assert access.effective_access(director).can("download_reports")
    assert access.effective_access(accountant).can("download_reports")
    for role in ("clerk", "auditor", "cashier", "sales_executive", "hr_payroll_officer"):
        user = person(f"{role}@sml.lk", role, all_divisions=True)
        assert not access.effective_access(user).can("download_reports"), role


def test_every_role_keeps_the_reports_it_saw_before():
    clerk = access.effective_access(person("clerk@sml.lk", "clerk", all_divisions=True))
    assert clerk.can("report_vouchers")
    assert not clerk.can("report_payroll")
    hr = access.effective_access(person("hr@sml.lk", "hr_payroll_officer", all_divisions=True))
    assert hr.can("report_payroll") and not hr.can("report_financial")
    auditor = access.effective_access(person("a@sml.lk", "auditor", all_divisions=True))
    assert all(auditor.can(f"report_{key}") for key in REPORTS if key != "snapshot")
    # Owner, 26 Dec 2026: the Company snapshot is for selected people only.
    assert not auditor.can("report_snapshot")


def test_each_report_address_belongs_to_one_report():
    assert report_for(TB) == "financial"
    assert report_for("/api/v1/reports/profit-and-loss/") == "financial"
    assert report_for("/api/v1/reports/profit-and-loss/columns/") == "accountant"
    assert report_for("/api/v1/production-reports/daily/") == "production"
    assert report_for("/api/v1/production-reports/dashboard/") is None
    assert report_for("/api/v1/vouchers/") is None


# --- Seeing a report -------------------------------------------------------------------


def test_a_report_taken_away_is_refused_by_the_server(accountant):
    api = as_user(accountant)
    assert api.get(TB).status_code == 200
    remove(accountant, "report_financial")
    refused = as_user(User.objects.get(pk=accountant.pk)).get(TB)
    assert refused.status_code == 403
    assert refused.json()["detail"] == SEE_REFUSED
    # Other reports stay open.
    assert as_user(User.objects.get(pk=accountant.pk)).get("/api/v1/wip-report/").status_code == 200


def test_someone_with_no_reports_sees_none(accountant):
    for key in REPORTS:
        remove(accountant, f"report_{key}")
    api = as_user(accountant)
    for path in (TB, "/api/v1/wip-report/", "/api/v1/report-builder/", "/api/v1/snapshot/money/"):
        assert api.get(path).status_code == 403, path
    # Ordinary pages still work.
    assert api.get("/api/v1/vouchers/").status_code == 200


# --- Downloading ----------------------------------------------------------------------


def test_seeing_is_not_downloading(auditor):
    api = as_user(auditor)
    assert api.get(TB).status_code == 200
    for fmt in ("xlsx", "pdf"):
        refused = api.get(TB, {"export": fmt})
        assert refused.status_code == 403
        assert refused.json()["detail"] == DOWNLOAD_REFUSED


def test_the_admin_can_give_the_download_right(auditor):
    may_download(auditor)
    got = as_user(auditor).get(TB, {"export": "xlsx"})
    assert got.status_code == 200
    assert got["Content-Type"].startswith("application/vnd.openxmlformats")


def test_the_download_right_can_be_taken_from_the_accountant(accountant):
    remove(accountant, "download_reports")
    assert as_user(accountant).get(TB, {"export": "pdf"}).status_code == 403


def test_emailing_a_report_needs_the_download_right(auditor):
    refused = as_user(auditor).post("/api/v1/report-builder/email/", {}, format="json")
    assert refused.status_code == 403
    assert refused.json()["detail"] == DOWNLOAD_REFUSED


# --- The seven reports that gained Excel and PDF ----------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/wip-report/",
        "/api/v1/production-reports/daily/",
        "/api/v1/production-reports/rejects/",
        "/api/v1/production-reports/downtime/",
        "/api/v1/production-reports/jobs/",
        "/api/v1/production-reports/material/",
        "/api/v1/production-reports/moulds/",
        "/api/v1/oee/",
        "/api/v1/machine-jobs/hours/",
        "/api/v1/order-profits/",
        "/api/v1/order-profits/moulding/",
        "/api/v1/order-profits/closed/margins/",
        "/api/v1/order-profits/closed/accuracy/",
        "/api/v1/snapshot/money/",
        "/api/v1/snapshot/production/",
    ],
)
def test_the_new_downloads(director, auditor, path):
    if path == "/api/v1/machine-jobs/hours/":  # a production report, not open to the Director
        director = may_download(person("pm@sml.lk", "production_manager", all_divisions=True))
        auditor = person("lead@sml.lk", "production_team_leader", all_divisions=True)
    assert as_user(director).get(path).status_code == 200, path
    for fmt, kind in (("xlsx", "application/vnd.openxmlformats"), ("pdf", "application/pdf")):
        got = as_user(director).get(path, {"export": fmt})
        assert got.status_code == 200, (path, fmt)
        assert got["Content-Type"].startswith(kind), (path, fmt)
    if path.startswith("/api/v1/snapshot/") or path == "/api/v1/wip-report/":
        sheet = load_workbook(io.BytesIO(body(as_user(director).get(path, {"export": "xlsx"}))))
        assert sheet.worksheets
    assert as_user(auditor).get(path, {"export": "xlsx"}).status_code == 403


def test_customer_at_a_glance_downloads(director, auditor):
    customer = customers.create_customer(
        person("sales@sml.lk", "sales_executive", all_divisions=True),
        {"name": "Unilever Sri Lanka"},
    )
    path = f"/api/v1/customers/{customer.pk}/glance/"
    got = as_user(director).get(path, {"export": "xlsx"})
    assert got.status_code == 200
    cells = {
        str(c.value)
        for ws in load_workbook(io.BytesIO(body(got))).worksheets
        for row in ws.iter_rows()
        for c in row
    }
    assert any("Unilever" in c for c in cells)
    assert as_user(director).get(path, {"export": "pdf"})["Content-Type"] == "application/pdf"


# --- Download rights report by report (owner, 26 Dec 2026) ------------------------------


def grant(user, action):
    AccessOverride.objects.create(
        user=user, action=action, effect="grant", reason="test", created_by=user
    )


def test_a_download_right_for_one_report_downloads_that_report_only(auditor):
    grant(auditor, "download_tax")
    api = as_user(User.objects.get(pk=auditor.pk))
    assert api.get("/api/v1/tax-reports/vat/", {"export": "xlsx"}).status_code == 200
    refused = api.get(TB, {"export": "xlsx"})
    assert refused.status_code == 403 and refused.json()["detail"] == DOWNLOAD_REFUSED
    # A list that is not a report needs the right for all reports and lists.
    assert api.get("/api/v1/vouchers/", {"export": "xlsx"}).status_code == 403


def test_someone_with_one_report_download_cannot_email_report_builder_reports(auditor):
    grant(auditor, "download_tax")
    api = as_user(User.objects.get(pk=auditor.pk))
    assert api.post("/api/v1/report-builder/email/", {}, format="json").status_code == 403
    grant(auditor, "download_report_builder")
    fresh = User.objects.get(pk=auditor.pk)
    from apps.core.report_rights import may_download

    assert may_download(fresh, "report_builder") and not may_download(fresh, "financial")


def test_the_screen_knows_which_report_each_download_belongs_to():
    """The screen's copy of the report addresses (it only hides links) matches the server's."""
    from pathlib import Path

    from apps.core.report_rights import _PREFIXES

    source = Path(__file__).resolve().parents[2] / "frontend/src/lib/reportPaths.ts"
    if not source.exists():  # the backend image has no frontend
        pytest.skip("frontend not here")
    text = source.read_text()
    for prefix, key in _PREFIXES:
        quoted = f'"{key}"' if key else "null"
        assert f'["{prefix.removeprefix("/api/v1")}", {quoted}]' in text, prefix


@pytest.fixture
def admin():
    return person("admin@sml.lk", "system_admin", all_divisions=True)


def test_the_admin_sets_many_report_rights_of_a_role_at_once(admin):
    from apps.core.models import AuditEvent, Role

    api = as_user(admin)
    url = "/api/v1/roles/production_planner/report-rights/"
    changes = [
        {"action": "download_planning", "on": True},
        {"action": "report_planning", "on": True},  # already held: no change
        {"action": "report_production", "on": False},
    ]
    assert api.put(url, {"changes": changes, "reason": ""}, format="json").status_code == 400
    before = AuditEvent.objects.count()
    got = api.put(url, {"changes": changes, "reason": "Planner downloads plans"}, format="json")
    assert got.status_code == 200, got.json()
    held = set(Role.objects.get(code="production_planner").actions.values_list("action", flat=True))
    assert "download_planning" in held and "report_planning" in held
    assert "report_production" not in held
    assert AuditEvent.objects.count() >= before + 2
    planner = person("planner@sml.lk", "production_planner", all_divisions=True)
    rights = access.effective_access(planner)
    assert rights.can("download_planning") and not rights.can("download_reports")
    # Only report rights here.
    other = {"changes": [{"action": "record_payments", "on": True}], "reason": "x"}
    assert api.put(url, other, format="json").status_code == 400
    # Only the Admin.
    clerk = person("clerk@sml.lk", "clerk", all_divisions=True)
    assert as_user(clerk).put(url, other, format="json").status_code == 403


def test_the_admin_sets_many_report_rights_of_one_person_at_once(admin, accountant):
    api = as_user(admin)
    url = f"/api/v1/users/{accountant.pk}/report-rights/"
    changes = [
        {"action": "download_reports", "on": False},  # from the role: a removal
        {"action": "download_tax", "on": True},  # a grant
        {"action": "report_financial", "on": True},  # held already: nothing to do
    ]
    got = api.put(url, {"changes": changes, "reason": "Tax only"}, format="json")
    assert got.status_code == 200, got.json()
    rights = access.effective_access(User.objects.get(pk=accountant.pk))
    assert not rights.can("download_reports") and rights.can("download_tax")
    assert {(o.action, o.effect) for o in accountant.access_overrides.all()} == {
        ("download_reports", "remove"),
        ("download_tax", "grant"),
    }
    # Giving back what the role gives ends the removal rather than adding a grant.
    back = {"changes": [{"action": "download_reports", "on": True}], "reason": "Back"}
    assert api.put(url, back, format="json").status_code == 200
    assert access.effective_access(User.objects.get(pk=accountant.pk)).can("download_reports")
    assert not accountant.access_overrides.filter(
        action="download_reports", revoked_at__isnull=True
    ).exists()
    # Nobody changes their own.
    own = f"/api/v1/users/{admin.pk}/report-rights/"
    assert api.put(own, back, format="json").status_code == 403


def test_the_role_and_person_pages_list_the_reports(admin, accountant):
    roles = as_user(admin).get("/api/v1/roles/actions/").json()
    tax = {"key": "tax", "label": "Tax returns", "see": "report_tax", "download": "download_tax"}
    assert tax in roles["reports"]
    grid = as_user(admin).get(f"/api/v1/users/{accountant.pk}/access/").json()
    assert tax in grid["reports"]
