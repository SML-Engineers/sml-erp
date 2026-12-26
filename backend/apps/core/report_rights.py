"""Who sees each report and who downloads (owner, 25 Dec 2026).

- **Seeing a report** is a right of its own, one per report page, given in Roles (and to one
  person in Access overrides): "See report: …". It comes on top of the area access the page
  always needed. When the rights were made, every role that could open a report page kept it
  (core migration 0049), so nobody lost a report; the Admin takes it away from a role or a
  person. Someone with none of these rights has no Reports menu.
- **Downloading** (Excel or PDF of a report or a list, emailed report packs and saved
  reports) is the "download_reports" right, for every report and list. At the start only the
  Director and the Accountant have it. Without it, a report is read on screen only.
- **Downloading one report** (owner, 26 Dec 2026): "Download report: …" lets a person
  download that report alone, so someone can see several reports and download only some.
  Lists that are not reports (vouchers, stock, items…) still need "download_reports".

Both are checked here, on the server, for every request: `report_for(path)` names the report a
request belongs to (kept on the user for the rest of the request), and `check_download(user)`
refuses a download. The screen only hides what the server would refuse.
"""

from rest_framework.exceptions import PermissionDenied

DOWNLOAD = "download_reports"
DOWNLOAD_REFUSED = (
    "You can read this report on screen; downloading it needs a download right from the Admin."
)
SEE_REFUSED = "This report is not open to you. The Admin gives reports in Roles."

# key: (label, the area(s) whose access opened the page before these rights, API paths).
# A path belongs to the report of its longest matching prefix; a prefix mapped to None is
# not a report (the home page's dashboards).
REPORTS = {
    "report_builder": ("Report builder", ("dashboard",), ("/api/v1/report-builder/",)),
    "report_packs": ("Report packs", ("financial_reports",), ("/api/v1/report-packs/",)),
    "snapshot": (
        "Company snapshot",
        ("dashboard",),
        ("/api/v1/snapshot/", "/api/v1/snapshot-customers/"),
    ),
    "financial": (
        "Financial reports",
        ("financial_reports",),
        (
            "/api/v1/reports/trial-balance/",
            "/api/v1/reports/balance-sheet/",
            "/api/v1/reports/profit-and-loss/",
            "/api/v1/reports/cash-flow/",
            "/api/v1/reports/general-ledger/",
        ),
    ),
    "accountant": (
        "Accountant reports",
        ("financial_reports",),
        (
            "/api/v1/reports/profit-and-loss/columns/",
            "/api/v1/reports/equity-changes/",
            "/api/v1/reports/ledger-summary/",
            "/api/v1/reports/adjusted-trial-balance/",
            "/api/v1/reports/closed-month-exceptions/",
            "/api/v1/reports/voided-deleted/",
            "/api/v1/reports/vat-exceptions/",
            "/api/v1/reports/exchange-gains/",
            "/api/v1/fixed-assets/balances/",
        ),
    ),
    "tax": ("Tax returns", ("accounting", "financial_reports"), ("/api/v1/tax-reports/",)),
    "wip": ("Work in progress", ("accounting",), ("/api/v1/wip-report/",)),
    "vouchers": ("Voucher reports", ("vouchers",), ("/api/v1/vouchers/reports/",)),
    "sales": ("Sales reports", ("sales",), ("/api/v1/sales/reports/",)),
    "receivables": (
        "Receivable reports",
        ("sales", "accounting"),
        (
            "/api/v1/receivables/open-invoices/",
            "/api/v1/receivables/invoices-and-payments/",
            "/api/v1/receivables/unbilled-deliveries/",
            "/api/v1/receivables/sales-by-rep/",
            "/api/v1/receivables/days-to-pay/",
            "/api/v1/receivables/price-list/",
            "/api/v1/customers/contacts/",
        ),
    ),
    "purchasing": ("Purchasing reports", ("purchasing",), ("/api/v1/purchasing-reports/",)),
    "payables": (
        "Payable reports",
        ("vouchers", "accounting"),
        (
            "/api/v1/payables/open-bills/",
            "/api/v1/payables/bills-and-payments/",
            "/api/v1/payees/contacts/",
        ),
    ),
    "planning": (
        "Planning reports",
        ("production_planning",),
        ("/api/v1/stock-requirements/", "/api/v1/production-plan/capacity/"),
    ),
    "production": (
        "Production reports",
        ("production_approvals",),
        ("/api/v1/production-reports/",),
    ),
    "oee": ("OEE", ("production_approvals",), ("/api/v1/oee/",)),
    "machine_hours": ("Machine hours", ("machine_time",), ("/api/v1/machine-jobs/hours/",)),
    "order_profits": (
        "Order profitability",
        ("job_profitability", "accounting"),
        ("/api/v1/order-profits/",),
    ),
    "payroll": (
        "Payroll reports",
        ("hr_payroll",),
        ("/api/v1/payroll-reports/", "/api/v1/employees/list/"),
    ),
}
NOT_REPORTS = (
    "/api/v1/purchasing-reports/dashboard/",
    "/api/v1/production-reports/dashboard/",
    "/api/v1/production-reports/supervisor/",
)


def action(key: str) -> str:
    return f"report_{key}"


def download_action(key: str) -> str:
    return f"download_{key}"


ACTIONS = (
    {action(k): f"See report: {v[0]}" for k, v in REPORTS.items()}
    | {DOWNLOAD: "Download all reports and lists (Excel, PDF, emailed reports)"}
    | {download_action(k): f"Download report: {v[0]}" for k, v in REPORTS.items()}
)

_PREFIXES = sorted(
    [(p, k) for k, v in REPORTS.items() for p in v[2]] + [(p, None) for p in NOT_REPORTS],
    key=lambda pair: len(pair[0]),
    reverse=True,
)


def report_for(path: str) -> str | None:
    """The report a request path belongs to, or None."""
    for prefix, key in _PREFIXES:
        if path.startswith(prefix):
            return key
    return None


def may_see(user, key: str) -> bool:
    from .access import effective_access

    return effective_access(user).can(action(key))


_UNSET = object()


def may_download(user, key=_UNSET) -> bool:
    """Whether the person may download report `key` (None: a list that is not a report).
    Left out, the report of the request being answered."""
    from .access import effective_access

    if key is _UNSET:
        key = getattr(user, "_report_key", None)
    rights = effective_access(user)
    return rights.can(DOWNLOAD) or (key is not None and rights.can(download_action(key)))


def check_report(request) -> None:
    key = report_for(request.path)
    request.user._report_key = key  # for check_download later in this request
    if key is not None and not may_see(request.user, key):
        raise PermissionDenied(SEE_REFUSED)


def check_download(user, key=_UNSET) -> None:
    if not may_download(user, key):
        raise PermissionDenied(DOWNLOAD_REFUSED)
