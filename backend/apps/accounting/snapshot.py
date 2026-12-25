"""The company snapshot (owner, 25 Dec 2026): one page with a tab for each part of the
business, like the QuickBooks Company Snapshot but covering every module.

Each tab is worked out here from the same services its reports use, so a figure on the
snapshot and the report it opens always agree. Each tab checks its own rights and keeps to
the user's divisions; a tab the user may not see is not offered and its API answers 403.

Tabs
- money: income and costs by month of the financial year; each earlier year against the same
  months of this year (QuickBooks set a part year beside full years); costs by group; key
  balances. Financial reports: View.
- customers: who owes money, receivables by age, this year's invoices paid and unpaid, things
  to act on, recent receipts, top customers. Sales or Accounting: View.
- customer: one customer, as the QuickBooks customer tab, with credit headroom and open orders.
- suppliers: what is owed by age, what falls due in the next 14 days, vouchers on their way,
  recent payments. Vouchers or Accounting: View.
- sales: quotations won and lost, open orders and late deliveries, sales by month and by
  product. Sales: View.
- purchasing: late purchase orders, goods not yet invoiced, stock value by kind, items at their
  reorder level. Purchasing or Stores: View.
- production: output and rejects by day, OEE by machine, moulds due. Production approvals: View.
- people: headcount, joiners and leavers, payroll cost by month, who is on leave today.
  HR and payroll: Enter or Approve.

Money is Decimal throughout and leaves here as text with two decimals.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.core.access import division_scope, effective_access, has_access, sees_all_divisions
from apps.core.models import Division, User

from . import budgets, journal, reports
from .cash_flow import _cash, _pnl
from .catalogue import TYPES
from .models import Account

ZERO = Decimal("0")
CENT = Decimal("0.01")
TOP = 8  # rows in a "top" list
DUE_SOON_DAYS = 14

TABS = ("money", "customers", "suppliers", "sales", "purchasing", "production", "people")


class SnapshotError(Exception):
    pass


def money(value) -> str:
    return f"{(value or ZERO) + 0:.2f}"  # never "-0.00"


def pct(part, whole) -> str | None:
    if not whole:
        return None
    return f"{(Decimal(part) * 100 / Decimal(whole)).quantize(Decimal('0.1'), ROUND_HALF_UP)}"


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def month_end(first: date) -> date:
    return add_months(first, 1) - timedelta(days=1)


def same_day_in(year_start: date, this_year_start: date, today: date) -> date:
    """`today` moved into the financial year starting `year_start`, as the last day of the
    same part of the year (29 February becomes 28 February)."""
    offset = (today.year - this_year_start.year) * 12 + today.month - this_year_start.month
    first = add_months(year_start, offset)
    return min(first.replace(day=1) + timedelta(days=today.day - 1), month_end(first))


# --- Who may see what --------------------------------------------------------------------------


def allowed(user: User, tab: str) -> bool:
    from apps.payroll import employees
    from apps.purchasing import payables
    from apps.sales import receivables

    access = effective_access(user)
    if tab == "money":
        return has_access(user, "financial_reports", "view")
    if tab in ("customers", "customer"):
        return receivables.can_view(user)
    if tab == "suppliers":
        return payables.can_view(user)
    if tab == "sales":
        return access.has("sales", "view")
    if tab == "purchasing":
        return access.has("purchasing", "view") or access.has("stores", "view")
    if tab == "production":
        return access.has("production_approvals", "view")
    if tab == "people":
        return employees.can_view(user)
    return False


def tabs(user: User) -> list[str]:
    return [t for t in TABS if allowed(user, t)]


def division_for(user: User, code: str) -> Division | None:
    """The division asked for, within the user's; None means the whole company, which only
    someone who sees every division may ask for. Others get their first division."""
    code = (code or "").upper()
    scope = division_scope(user).order_by("code")
    if code:
        found = scope.filter(code=code).first()
        if found is None:
            raise SnapshotError("Unknown division.")
        return found
    if sees_all_divisions(user):
        return None
    first = scope.first()
    if first is None:
        raise SnapshotError("You have no division to show.")
    return first


def overview(user: User) -> dict:
    scope = division_scope(user).order_by("code")
    return {
        "today": timezone.localdate(),
        "tabs": tabs(user),
        "company": sees_all_divisions(user),
        "divisions": [{"code": d.code, "name": d.name} for d in scope],
    }


# --- Financial years ---------------------------------------------------------------------------


@dataclass
class Year:
    start: date
    end: date  # the last day of the year
    label: str


def year_of(day: date) -> Year:
    start = budgets.year_start_of(day)
    return Year(start, add_months(start, 12) - timedelta(days=1), budgets.label(start))


def year_back(year: Year, years: int) -> Year:
    return year_of(add_months(year.start, -12 * years))


# --- Money -------------------------------------------------------------------------------------

COST_TYPES = {code for code, (_, section, _) in TYPES.items() if section == "profit_and_loss"} - (
    budgets.INCOME_TYPES
)


def _trend(year: Year, today: date, division: Division | None) -> list[dict]:
    rows = []
    for i in range(12):
        first = add_months(year.start, i)
        if first > today:
            rows.append({"month": first.strftime("%Y-%m"), "income": None, "costs": None})
            continue
        last = min(month_end(first), today)
        figures = _pnl(first, last, division)
        rows.append(
            {
                "month": first.strftime("%Y-%m"),
                "from": first,
                "to": last,
                "income": money(figures["income"]),
                "costs": money(figures["costs"]),
                "profit": money(figures["profit"]),
            }
        )
    return rows


def _years(today: date, division: Division | None, count: int = 6) -> list[dict]:
    """This year to date and earlier years: each in full and to the same point of the year,
    so this year is compared like with like."""
    this = year_of(today)
    out = []
    for back in range(count - 1, -1, -1):
        year = year_back(this, back)
        same = same_day_in(year.start, this.start, today)
        part = _pnl(year.start, same, division)
        full = part if back == 0 else _pnl(year.start, year.end, division)
        out.append(
            {
                "label": year.label,
                "from": year.start,
                "to": today if back == 0 else year.end,
                "same_to": same,
                "current": back == 0,
                "income": money(full["income"]),
                "costs": money(full["costs"]),
                "profit": money(full["profit"]),
                "income_same_period": money(part["income"]),
                "costs_same_period": money(part["costs"]),
                "profit_same_period": money(part["profit"]),
            }
        )
    return out


def _cost_groups(start: date, end: date, division: Division | None, top: int = 6) -> dict:
    """Costs of the period by their top-level account, the biggest first; the rest as one."""
    totals = journal.profit_and_loss(start, end, division)
    accounts = {
        a.pk: a
        for a in Account.objects.filter(pk__in=totals).only("pk", "account_type", "parent_id")
    }
    parents = dict(Account.objects.values_list("pk", "parent_id"))
    groups: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for pk, amount in totals.items():
        if accounts[pk].account_type in COST_TYPES:
            groups[reports._top(pk, parents)] -= amount
    names = dict(Account.objects.filter(pk__in=groups).values_list("pk", "name"))
    ordered = sorted(((v, k) for k, v in groups.items() if v), reverse=True)
    rows = [{"account_id": k, "name": names[k], "amount": money(v)} for v, k in ordered[:top]]
    rest = sum((v for v, _ in ordered[top:]), ZERO)
    if rest:
        rows.append({"account_id": None, "name": "Other costs", "amount": money(rest)})
    total = sum((v for v, _ in ordered), ZERO)
    return {"from": start, "to": end, "total": money(total), "groups": rows}


def _balances(user: User, today: date, division: Division | None) -> list[dict]:
    """The balances to keep an eye on: each bank and cash account, what customers owe, what is
    owed to suppliers, money not yet banked, VAT and loans."""
    from apps.masters.models import CompanyAccount
    from apps.purchasing import payables
    from apps.sales import receivables

    rows = []
    banks = CompanyAccount.objects.filter(is_active=True, ledger_account__isnull=False)
    if division is not None:
        banks = banks.filter(division=division)
    for bank in banks.select_related("ledger_account").order_by("ledger_account__number"):
        rows.append(
            {
                "kind": "bank",
                "label": bank.ledger_account.name,
                "amount": money(_cash(today, [bank.ledger_account_id])),
                "account_id": bank.ledger_account_id,
            }
        )
    owed_in = [
        i
        for i in receivables.open_items(user, today)
        if division is None or i["invoice"].division_id == division.pk
    ]
    rows.append(
        {
            "kind": "receivables",
            "label": "Customers owe us",
            "amount": money(sum((i["open_lkr"] for i in owed_in), ZERO)),
            "account_id": None,
        }
    )
    owed_out = payables.open_items(today, user=user, division=division)
    rows.append(
        {
            "kind": "payables",
            "label": "We owe suppliers",
            "amount": money(sum((i["open"] for i in owed_out), ZERO)),
            "account_id": None,
        }
    )
    if division is None:
        balances = reports.balances(today)
        for role, label, sign in (
            ("undeposited_funds", "Money to deposit", 1),
            ("vat_payable", "VAT payable", -1),
        ):
            account = Account.objects.filter(system_role=role).first()
            if account is not None:
                rows.append(
                    {
                        "kind": role,
                        "label": label,
                        "amount": money(sign * balances.get(account.pk, ZERO)),
                        "account_id": account.pk,
                    }
                )
        loans = Account.objects.filter(account_type="long_term_liability").values_list(
            "pk", flat=True
        )
        rows.append(
            {
                "kind": "loans",
                "label": "Loans",
                "amount": money(-sum((balances.get(pk, ZERO) for pk in loans), ZERO)),
                "account_id": None,
            }
        )
    return rows


def money_tab(user: User, division: Division | None, *, last_year: bool = False) -> dict:
    today = timezone.localdate()
    this = year_of(today)
    shown = year_back(this, 1) if last_year else this
    month_start = today.replace(day=1)
    so_far = _pnl(this.start, today, division)
    last = year_back(this, 1)
    same_last = _pnl(last.start, same_day_in(last.start, this.start, today), division)
    month = _pnl(month_start, today, division)
    income = so_far["income"]
    return {
        "today": today,
        "division": division.code if division else None,
        "year": {"label": this.label, "from": this.start, "to": today},
        "headline": {
            "profit_month": money(month["profit"]),
            "month_from": month_start,
            "income_year": money(income),
            "costs_year": money(so_far["costs"]),
            "profit_year": money(so_far["profit"]),
            "profit_same_period_last_year": money(same_last["profit"]),
            "income_same_period_last_year": money(same_last["income"]),
            "income_change_pct": pct(income - same_last["income"], same_last["income"]),
            "margin_pct": pct(so_far["profit"], income),
        },
        "trend": {
            "label": shown.label,
            "last_year": last_year,
            "months": _trend(shown, today, division),
        },
        "years": _years(today, division),
        "cost_groups": _cost_groups(this.start, today, division),
        "balances": _balances(user, today, division),
    }


# --- Customers ---------------------------------------------------------------------------------


def _customer_rows(items: list[dict]) -> list[dict]:
    by: dict[int, dict] = {}
    for item in items:
        invoice = item["invoice"]
        c = invoice.customer
        row = by.setdefault(
            c.pk,
            {
                "customer_id": c.pk,
                "code": c.code,
                "customer": c.name,
                "open_lkr": ZERO,
                "overdue_lkr": ZERO,
                "invoices": 0,
                "oldest_due": invoice.due_date,
                "days_overdue": item["days_overdue"],
            },
        )
        row["open_lkr"] += item["open_lkr"]
        row["invoices"] += 1
        if item["days_overdue"] > 0:
            row["overdue_lkr"] += item["open_lkr"]
        if invoice.due_date < row["oldest_due"]:
            row["oldest_due"] = invoice.due_date
            row["days_overdue"] = item["days_overdue"]
    rows = sorted(by.values(), key=lambda r: (-r["overdue_lkr"], -r["open_lkr"]))
    return [
        {**r, "open_lkr": money(r["open_lkr"]), "overdue_lkr": money(r["overdue_lkr"])}
        for r in rows
    ]


def days_to_pay(user: User, start: date, end: date, customer=None) -> dict:
    """How long customers took to pay, weighted by the amount: posted receipts dated in the
    period, each part against the invoice it paid (from the invoice date, and past the due
    date). Returned cheques do not count."""
    from apps.sales import invoices
    from apps.sales.models import CustomerReceipt, ReceiptAllocation

    rows = ReceiptAllocation.objects.filter(
        receipt__status=CustomerReceipt.Status.POSTED,
        receipt__receipt_date__gte=start,
        receipt__receipt_date__lte=end,
        invoice__in=invoices.visible(user),
    ).select_related("receipt", "invoice")
    if customer is not None:
        rows = rows.filter(invoice__customer=customer)
    weight = days = late = ZERO
    for a in rows:
        amount = a.carrying_lkr or a.amount
        weight += amount
        days += amount * (a.receipt.receipt_date - a.invoice.invoice_date).days
        late += amount * max((a.receipt.receipt_date - a.invoice.due_date).days, 0)
    if not weight:
        return {"average_days": None, "average_late": None, "paid_lkr": money(ZERO)}
    one = Decimal("0.1")
    return {
        "average_days": f"{(days / weight).quantize(one, ROUND_HALF_UP)}",
        "average_late": f"{(late / weight).quantize(one, ROUND_HALF_UP)}",
        "paid_lkr": money(weight),
    }


def _sales_by_customer(user: User, start: date, end: date, division: Division | None):
    from apps.sales import invoices
    from apps.sales.models import TaxInvoice
    from apps.sales.reports import net_lkr

    rows = invoices.visible(user).filter(
        status=TaxInvoice.Status.ISSUED, invoice_date__gte=start, invoice_date__lte=end
    )
    if division is not None:
        rows = rows.filter(division=division)
    totals: dict[int, Decimal] = defaultdict(lambda: ZERO)
    names = {}
    for invoice in rows.select_related("customer"):
        totals[invoice.customer_id] += net_lkr(invoice)
        names[invoice.customer_id] = (invoice.customer.code, invoice.customer.name)
    return totals, names


def _top_customers(user: User, today: date, division: Division | None) -> dict:
    this = year_of(today)
    last = year_back(this, 1)
    now, names = _sales_by_customer(user, this.start, today, division)
    before, _ = _sales_by_customer(
        user, last.start, same_day_in(last.start, this.start, today), division
    )
    ordered = sorted(now.items(), key=lambda kv: -kv[1])[:TOP]
    return {
        "from": this.start,
        "to": today,
        "total": money(sum(now.values(), ZERO)),
        "rows": [
            {
                "customer_id": pk,
                "code": names[pk][0],
                "customer": names[pk][1],
                "sales_lkr": money(v),
                "same_period_last_year": money(before.get(pk, ZERO)),
            }
            for pk, v in ordered
        ],
    }


def customers_tab(user: User, division: Division | None) -> dict:
    from apps.sales import invoices, receipts, receivables
    from apps.sales.models import CreditHold, CustomerReceipt, TaxInvoice

    today = timezone.localdate()
    year = year_of(today)
    items = [
        i
        for i in receivables.open_items(user, today)
        if division is None or i["invoice"].division_id == division.pk
    ]
    buckets = {key: ZERO for key in ("current", "d30", "d60", "d90", "over90")}
    for item in items:
        buckets[item["bucket"]] += item["open_lkr"]
    overdue = [i for i in items if i["days_overdue"] > 0]

    # This year's invoices: what of them is paid and what is still open.
    issued = invoices.visible(user).filter(
        status=TaxInvoice.Status.ISSUED, invoice_date__gte=year.start, invoice_date__lte=today
    )
    if division is not None:
        issued = issued.filter(division=division)
    issued = list(issued)
    left = receivables.open_at(issued, today)
    billed = sum((i.total_lkr for i in issued), ZERO)
    unpaid = ZERO
    for invoice in issued:
        amount = left[invoice.pk]
        if amount:
            unpaid += (
                invoice.total_lkr
                if amount == invoice.total_amount
                else receipts.to_lkr(amount, invoice.exchange_rate)
            )

    seen = receipts.visible(user)
    if division is not None:
        seen = seen.filter(allocations__invoice__division=division).distinct()
    to_act = []
    for status, label, link in (
        (CustomerReceipt.Status.AWAITING_APPROVAL, "Receipts waiting for approval", "/receipts"),
        (CustomerReceipt.Status.POST_DATED, "Post-dated cheques not yet due", "/cheques"),
    ):
        found = seen.filter(status=status)
        total = found.aggregate(t=Sum("amount_lkr"))["t"] or ZERO
        to_act.append(
            {"label": label, "count": found.count(), "amount": money(total), "link": link}
        )
    to_act.append(
        {
            "label": "Overdue invoices",
            "count": len(overdue),
            "amount": money(sum((i["open_lkr"] for i in overdue), ZERO)),
            "link": "/receivables",
        }
    )
    holds = CreditHold.objects.filter(
        status=CreditHold.Status.WAITING, customer__in=_customers_seen(user)
    )
    to_act.append(
        {
            "label": "Credit holds waiting",
            "count": holds.count(),
            "amount": None,
            "link": "/credit-holds",
        }
    )

    recent = None
    if effective_access(user).has("payments", "view"):
        recent = [
            {
                "id": r.pk,
                "number": r.number,
                "customer": r.customer.name,
                "date": r.receipt_date,
                "method": r.get_method_display(),
                "amount_lkr": money(r.amount_lkr),
                "status": r.get_status_display(),
            }
            for r in seen.exclude(status=CustomerReceipt.Status.REJECTED)
            .select_related("customer")
            .order_by("-receipt_date", "-id")[:10]
        ]

    return {
        "today": today,
        "division": division.code if division else None,
        "headline": {
            "open_lkr": money(sum((i["open_lkr"] for i in items), ZERO)),
            "overdue_lkr": money(sum((i["open_lkr"] for i in overdue), ZERO)),
            "overdue_count": len(overdue),
            "customers_owing": len({i["invoice"].customer_id for i in items}),
            **days_to_pay(user, today - timedelta(days=364), today),
        },
        "owing": _customer_rows(items)[:25],
        "aging": {k: money(v) for k, v in buckets.items()},
        "invoices": {
            "from": year.start,
            "to": today,
            "count": len(issued),
            "billed_lkr": money(billed),
            "paid_lkr": money(billed - unpaid),
            "unpaid_lkr": money(unpaid),
        },
        "to_act": to_act,
        "recent_receipts": recent,
        "top": _top_customers(user, today, division),
    }


def _customers_seen(user: User):
    from apps.masters.models import Customer
    from apps.sales import invoices

    return Customer.objects.filter(pk__in=invoices.visible(user).values("customer_id"))


def customer_tab(user: User, customer_id: int) -> dict:
    from apps.masters.models import Customer
    from apps.sales import invoices, orders, receipts, receivables
    from apps.sales.models import CustomerReceipt, TaxInvoice, TaxInvoiceLine
    from apps.sales.reports import OPEN_ORDERS, net_lkr

    customer = Customer.objects.filter(pk=customer_id).first()
    if customer is None:
        raise SnapshotError("Unknown customer.")
    today = timezone.localdate()
    this = year_of(today)
    last = year_back(this, 1)
    mine = invoices.visible(user).filter(customer=customer, status=TaxInvoice.Status.ISSUED)
    first = mine.order_by("invoice_date").values_list("invoice_date", flat=True).first()
    items = receivables.open_items(user, today, customer)
    open_lkr = sum((i["open_lkr"] for i in items), ZERO)
    overdue = sum((i["open_lkr"] for i in items if i["days_overdue"] > 0), ZERO)
    advances = receivables.advances_held(customer)
    owed = open_lkr - advances

    def sales(start, end):
        return sum(
            (net_lkr(i) for i in mine.filter(invoice_date__gte=start, invoice_date__lte=end)),
            ZERO,
        )

    same = same_day_in(last.start, this.start, today)
    months = []
    for i in range(12):
        m_this = add_months(this.start, i)
        m_last = add_months(last.start, i)
        months.append(
            {
                "month": m_this.strftime("%Y-%m"),
                "this_year": None
                if m_this > today
                else money(sales(m_this, min(month_end(m_this), today))),
                "last_year": money(sales(m_last, month_end(m_last))),
            }
        )
    years = []
    for back in range(4, -1, -1):
        y = year_back(this, back)
        years.append(
            {
                "label": y.label,
                "sales_lkr": money(sales(y.start, min(y.end, today))),
                "current": back == 0,
            }
        )

    open_by_invoice = {i["invoice"].pk: i for i in items}
    recent_invoices = [
        {
            "id": i.pk,
            "number": i.number,
            "date": i.invoice_date,
            "due_date": i.due_date,
            "total_lkr": money(i.total_lkr),
            "open_lkr": money(open_by_invoice[i.pk]["open_lkr"])
            if i.pk in open_by_invoice
            else money(ZERO),
            "overdue": i.pk in open_by_invoice and open_by_invoice[i.pk]["days_overdue"] > 0,
        }
        for i in mine.order_by("-invoice_date", "-id")[:10]
    ]
    recent_receipts = None
    if effective_access(user).has("payments", "view"):
        recent_receipts = [
            {
                "id": r.pk,
                "number": r.number,
                "date": r.receipt_date,
                "reference": r.reference,
                "amount_lkr": money(r.amount_lkr),
                "status": r.get_status_display(),
            }
            for r in receipts.visible(user)
            .filter(customer=customer)
            .exclude(status=CustomerReceipt.Status.REJECTED)
            .order_by("-receipt_date", "-id")[:10]
        ]

    products: dict[str, dict] = {}
    for line in TaxInvoiceLine.objects.filter(
        invoice__in=mine.filter(invoice_date__gte=this.start, invoice_date__lte=today)
    ).select_related("invoice"):
        key = line.product_code or line.description[:60]
        row = products.setdefault(
            key,
            {
                "product": key,
                "description": line.description[:120],
                "unit": line.unit,
                "quantity": ZERO,
                "amount": ZERO,
            },
        )
        rate = line.invoice.exchange_rate or Decimal("1")
        row["quantity"] += line.quantity
        row["amount"] += ((line.amount - line.discount) * rate).quantize(CENT, ROUND_HALF_UP)
    best = sorted(products.values(), key=lambda r: -r["amount"])[:TOP]

    open_orders = orders.visible(user).filter(customer=customer, status__in=OPEN_ORDERS)
    return {
        "today": today,
        "customer": {
            "id": customer.pk,
            "code": customer.code,
            "name": customer.name,
            "phone": customer.phone,
            "email": customer.email,
            "terms_days": customer.payment_terms_days,
            "credit_limit": None if customer.credit_limit is None else money(customer.credit_limit),
            "active": customer.is_active,
        },
        "since": first,
        "open_lkr": money(open_lkr),
        "overdue_lkr": money(overdue),
        "advances_lkr": money(advances),
        "headroom_lkr": None
        if customer.credit_limit is None
        else money(customer.credit_limit - owed),
        "days_to_pay": days_to_pay(user, today - timedelta(days=364), today, customer),
        "sales": {
            "year_label": this.label,
            "this_year": money(sales(this.start, today)),
            "same_period_last_year": money(sales(last.start, same)),
            "months": months,
            "years": years,
        },
        "recent_invoices": recent_invoices,
        "recent_receipts": recent_receipts,
        "best_products": [
            {**r, "quantity": f"{r['quantity'].normalize():f}", "amount": money(r["amount"])}
            for r in best
        ],
        "open_orders": {
            "count": open_orders.count(),
            "total_lkr": money(sum((net_lkr(o) for o in open_orders), ZERO)),
            "rows": [
                {
                    "id": o.pk,
                    "number": o.number,
                    "date": o.order_date,
                    "value_lkr": money(net_lkr(o)),
                }
                for o in open_orders.order_by("order_date", "id")[:10]
            ],
        },
    }


def find_customers(user: User, text: str) -> list[dict]:
    from apps.masters.models import Customer

    rows = Customer.objects.all()
    text = (text or "").strip()
    if text:
        rows = rows.filter(Q(code__icontains=text) | Q(name__icontains=text))
    return [{"id": c.pk, "code": c.code, "name": c.name} for c in rows.order_by("name")[:20]]


# --- Suppliers ---------------------------------------------------------------------------------


def suppliers_tab(user: User, division: Division | None) -> dict:
    from apps.payments.models import SupplierPayment
    from apps.purchasing import payables
    from apps.vouchers import services as vouchers
    from apps.vouchers.models import Voucher

    today = timezone.localdate()
    items = payables.open_items(today, user=user, division=division)
    buckets = {key: ZERO for key in ("current", "d30", "d60", "d90", "over90")}
    by: dict[int, dict] = {}
    for item in items:
        buckets[item["bucket"]] += item["open"]
        s = item["supplier"]
        row = by.setdefault(
            s.pk,
            {
                "supplier_id": s.pk,
                "code": s.code,
                "supplier": s.name,
                "open": ZERO,
                "overdue": ZERO,
            },
        )
        row["open"] += item["open"]
        if item["days_overdue"] > 0:
            row["overdue"] += item["open"]
    soon = [i for i in items if i["due_date"] <= today + timedelta(days=DUE_SOON_DAYS)]
    soon.sort(key=lambda i: (i["due_date"], i["document"]))

    seen = vouchers.visible(user)
    if division is not None:
        seen = seen.filter(division=division)
    St = Voucher.Status
    stages = []
    for status, label in (
        (St.SUBMITTED, "Waiting for the Accountant"),
        (St.ACCOUNTANT_APPROVED, "Waiting for the Director"),
        (St.DIRECTOR_APPROVED, "Approved, not yet paid"),
        (St.PARTLY_PAID, "Partly paid"),
    ):
        found = seen.filter(status=status)
        stages.append(
            {
                "status": status,
                "label": label,
                "count": found.count(),
                "amount": money(found.aggregate(t=Sum("total_amount"))["t"]),
            }
        )
    recent = None
    if effective_access(user).has("payments", "view"):
        payments = SupplierPayment.objects.filter(
            cancelled=False, voucher__division__in=division_scope(user)
        )
        if division is not None:
            payments = payments.filter(voucher__division=division)
        recent = [
            {
                "id": p.pk,
                "number": p.number,
                "date": p.payment_date,
                "payee": p.voucher.payee.name if p.voucher.payee_id else "",
                "voucher_id": p.voucher_id,
                "method": p.get_method_display(),
                "amount": money(p.amount),
            }
            for p in payments.select_related("voucher__payee").order_by("-payment_date", "-id")[:10]
        ]
    owe = sorted(by.values(), key=lambda r: -r["open"])[:TOP]
    return {
        "today": today,
        "division": division.code if division else None,
        "headline": {
            "open": money(sum(buckets.values(), ZERO)),
            "overdue": money(sum((i["open"] for i in items if i["days_overdue"] > 0), ZERO)),
            "due_soon": money(sum((i["open"] for i in soon), ZERO)),
            "due_soon_days": DUE_SOON_DAYS,
            "suppliers": len(by),
        },
        "aging": {k: money(v) for k, v in buckets.items()},
        "owe_most": [{**r, "open": money(r["open"]), "overdue": money(r["overdue"])} for r in owe],
        "due_soon": [
            {
                "supplier": i["supplier"].name,
                "document": i["document"],
                "reference": i["reference"],
                "due_date": i["due_date"],
                "days_overdue": i["days_overdue"],
                "open": money(i["open"]),
                "link": i["link"],
            }
            for i in soon[:15]
        ],
        "vouchers": stages,
        "recent_payments": recent,
    }


# --- Sales -------------------------------------------------------------------------------------


def _invoiced_by_month(user: User, year: Year, today: date, division: Division | None) -> list:
    from apps.sales import invoices
    from apps.sales.models import TaxInvoice
    from apps.sales.reports import net_lkr

    rows = invoices.visible(user).filter(
        status=TaxInvoice.Status.ISSUED,
        invoice_date__gte=year.start,
        invoice_date__lte=min(year.end, today),
    )
    if division is not None:
        rows = rows.filter(division=division)
    totals: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for invoice in rows:
        totals[invoice.invoice_date.strftime("%Y-%m")] += net_lkr(invoice)
    return totals


def sales_tab(user: User, division: Division | None) -> dict:
    from apps.sales import invoices
    from apps.sales import reports as sales_reports
    from apps.sales.models import TaxInvoice, TaxInvoiceLine

    today = timezone.localdate()
    code = division.code if division else ""
    this = year_of(today)
    last = year_back(this, 1)
    now = _invoiced_by_month(user, this, today, division)
    before = _invoiced_by_month(user, last, today, division)
    before_same = _invoiced_by_month(
        user, last, same_day_in(last.start, this.start, today), division
    )
    months = []
    for i in range(12):
        m = add_months(this.start, i)
        p = add_months(last.start, i)
        months.append(
            {
                "month": m.strftime("%Y-%m"),
                "this_year": None if m > today else money(now.get(m.strftime("%Y-%m"), ZERO)),
                "last_year": money(before.get(p.strftime("%Y-%m"), ZERO)),
            }
        )
    decided = sales_reports.win_loss_summary(
        sales_reports.win_loss(user, start=this.start, end=today, division=code)
    )["total"]
    deliveries = sales_reports.open_orders(user, division=code)
    late = [d for d in deliveries if d["overdue"]]
    week = [d for d in deliveries if not d["overdue"] and d["due_date"] <= today + timedelta(7)]

    lines = TaxInvoiceLine.objects.filter(
        invoice__in=invoices.visible(user).filter(
            status=TaxInvoice.Status.ISSUED, invoice_date__gte=this.start, invoice_date__lte=today
        )
    ).select_related("invoice")
    if division is not None:
        lines = lines.filter(invoice__division=division)
    products: dict[str, dict] = {}
    for line in lines:
        key = line.product_code or line.description[:60]
        row = products.setdefault(
            key, {"product": key, "description": line.description[:120], "amount": ZERO}
        )
        rate = line.invoice.exchange_rate or Decimal("1")
        row["amount"] += ((line.amount - line.discount) * rate).quantize(CENT, ROUND_HALF_UP)
    best = sorted(products.values(), key=lambda r: -r["amount"])[:TOP]
    figures = sales_reports.dashboard(user, code)
    return {
        "today": today,
        "division": code or None,
        "year_label": this.label,
        "headline": {
            "invoiced_year": money(sum(now.values(), ZERO)),
            "invoiced_same_period_last_year": money(
                sum(
                    (v for k, v in before_same.items()),
                    ZERO,
                )
            ),
            "live_quotations": figures["live"],
            "open_orders": figures["open_orders"],
            "won": decided["won"],
            "lost": decided["lost"],
            "win_rate": decided["win_rate"],
            "value_win_rate": decided["value_win_rate"],
            "won_lkr": decided["won_lkr"],
            "late_deliveries": len(late),
            "due_this_week": len(week),
        },
        "months": months,
        "late_deliveries": late[:10],
        "best_products": [{**r, "amount": money(r["amount"])} for r in best],
    }


# --- Purchasing and stock ----------------------------------------------------------------------


def purchasing_tab(user: User, division: Division | None) -> dict:
    from apps.inventory.models import Item, StockMovement, Store
    from apps.purchasing import reports as purchasing_reports
    from apps.purchasing import requests

    access = effective_access(user)
    code = division.code if division else ""
    today = timezone.localdate()
    figures = purchasing_reports.dashboard(user, code)
    late = purchasing_reports.open_orders(user, division=code, overdue_only=True)

    movements = StockMovement.objects.filter(
        division__in=division_scope(user), store__kind=Store.Kind.MAIN
    )
    if division is not None:
        movements = movements.filter(division=division)
    labels = dict(Item.Category.choices)
    by_kind = [
        {
            "category": r["item__category"],
            "label": labels.get(r["item__category"], r["item__category"]),
            "value": money(r["value"]),
        }
        for r in movements.values("item__category").annotate(value=Sum("value")).order_by("-value")
        if r["value"]
    ]
    low = []
    if access.has("purchasing", "view") or access.has("stores", "view"):
        rows = requests.levels(user).filter(item__is_active=True, store__is_active=True)
        if division is not None:
            rows = rows.filter(store__division=division)
        for p in requests.positions(rows):
            if p.low:
                low.append(
                    {
                        "item": f"{p.row.item.code} {p.row.item.name}",
                        "store": p.row.store.code,
                        "unit": p.row.item.unit,
                        "on_hand": f"{p.on_hand.normalize():f}",
                        "coming": f"{(p.on_order + p.requested).normalize():f}",
                        "level": f"{p.row.level.normalize():f}",
                    }
                )
    return {
        "today": today,
        "division": code or None,
        "headline": figures,
        "late_orders": late[:10],
        "stock_by_kind": by_kind,
        "low_stock": low[:15],
        "low_stock_count": len(low),
    }


# --- Production --------------------------------------------------------------------------------


def production_tab(user: User, division: Division | None, days: int = 30) -> dict:
    from apps.masters.models import Section
    from apps.production import oee
    from apps.production import reports as production_reports

    today = timezone.localdate()
    start = today - timedelta(days=days - 1)
    sections = None
    if division is not None:
        sections = set(Section.objects.filter(division=division).values_list("code", flat=True))
    daily = production_reports.daily(user, start, today)
    by_day: dict[date, dict] = {}
    for i in range(days):
        day = start + timedelta(days=i)
        by_day[day] = {"good": ZERO, "rejected": ZERO, "run": ZERO, "stopped": ZERO}
    total = {"good": ZERO, "rejected": ZERO, "run": ZERO, "stopped": ZERO}
    for row in daily["rows"]:
        if sections is not None and row["section"] not in sections:
            continue
        cell = by_day[row["day"]]
        for key, field in (
            ("good", "good"),
            ("rejected", "rejected"),
            ("run", "run_h"),
            ("stopped", "stopped_h"),
        ):
            value = Decimal(str(row[field]).replace(",", ""))
            cell[key] += value
            total[key] += value

    def num(value: Decimal) -> str:
        return f"{value.normalize():f}" if value else "0"

    days_out = [
        {
            "day": day,
            "good": num(c["good"]),
            "rejected": num(c["rejected"]),
            "reject_pct": pct(c["rejected"], c["good"] + c["rejected"]),
        }
        for day, c in by_day.items()
    ]
    machines = []
    overall = None
    try:
        found = oee.report(user, start, today)
        overall = found["total"]
        for m in found["machines"]:
            if sections is not None and m["section"] not in sections:
                continue
            machines.append(
                {
                    "machine": m["machine"],
                    "name": m["name"],
                    "section": m["section"],
                    **{k: m.get(k) for k in ("availability", "performance", "quality", "oee")},
                }
            )
    except oee.OeeError:
        pass
    waiting = None
    if effective_access(user).has("production_approvals", "approve"):
        from apps.production import dashboard

        waiting = dashboard.dashboard(user)["waiting"]
    return {
        "today": today,
        "division": division.code if division else None,
        "from": start,
        "to": today,
        "total": {
            "good": num(total["good"]),
            "rejected": num(total["rejected"]),
            "reject_pct": pct(total["rejected"], total["good"] + total["rejected"]),
            "run_h": num(total["run"]),
            "stopped_h": num(total["stopped"]),
        },
        "days": days_out,
        "oee": overall if sections is None else None,
        "machines": machines,
        "moulds_due": len(production_reports.moulds_due(user)),
        "waiting": waiting,
    }


# --- People ------------------------------------------------------------------------------------


def people_tab(user: User, division: Division | None) -> dict:
    from apps.payroll import employees, leave
    from apps.payroll.models import Employee, Leave, PayrollLine, PayrollRun

    today = timezone.localdate()
    people = employees.visible(user)
    if division is not None:
        people = people.filter(division=division)
    working = people.filter(join_date__lte=today).filter(
        Q(leaving_date__isnull=True) | Q(leaving_date__gt=today)
    )
    types = dict(Employee.Type.choices)
    by_type = [
        {
            "type": r["employment_type"],
            "label": types.get(r["employment_type"], ""),
            "count": r["n"],
        }
        for r in working.values("employment_type").annotate(n=Count("id")).order_by("-n")
    ]
    by_division = [
        {"division": r["division__code"], "count": r["n"]}
        for r in working.values("division__code").annotate(n=Count("id")).order_by("division__code")
    ]
    year_ago = today - timedelta(days=364)
    joined = people.filter(join_date__gte=year_ago, join_date__lte=today).count()
    left = people.filter(leaving_date__gte=year_ago, leaving_date__lte=today).count()

    first = add_months(today.replace(day=1), -11)
    runs = PayrollRun.objects.filter(
        status=PayrollRun.Status.APPROVED, month__gte=first, division__in=division_scope(user)
    )
    if division is not None:
        runs = runs.filter(division=division)
    sums = {
        r["run__month"]: r
        for r in PayrollLine.objects.filter(run__in=runs)
        .values("run__month")
        .annotate(
            gross=Sum("gross"),
            epf=Sum("epf_employer"),
            etf=Sum("etf"),
            net=Sum("net"),
            people=Count("id"),
        )
    }
    months = []
    for i in range(12):
        m = add_months(first, i)
        r = sums.get(m)
        months.append(
            {
                "month": m.strftime("%Y-%m"),
                "gross": money(r["gross"]) if r else None,
                "cost": money((r["gross"] or ZERO) + (r["epf"] or ZERO) + (r["etf"] or ZERO))
                if r
                else None,
                "net": money(r["net"]) if r else None,
                "people": r["people"] if r else 0,
            }
        )
    away = (
        leave.visible_leave(user)
        .filter(status=Leave.Status.APPROVED, start__lte=today, end__gte=today)
        .filter(employee__in=working)
        .order_by("employee__number")
    )
    return {
        "today": today,
        "division": division.code if division else None,
        "headline": {
            "working": working.count(),
            "joined_12m": joined,
            "left_12m": left,
            "on_leave_today": away.count(),
        },
        "by_type": by_type,
        "by_division": by_division,
        "payroll": months,
        "on_leave": [
            {
                "employee": x.employee.number,
                "name": x.employee.name_with_initials or x.employee.full_name,
                "leave": x.leave_type.name,
                "until": x.end,
                "half_day": x.half_day,
            }
            for x in away[:15]
        ],
    }


# --- One entry point ---------------------------------------------------------------------------


def tab(user: User, name: str, params) -> dict:
    if not allowed(user, name):
        raise PermissionError(name)
    if name == "customer":
        raw = params.get("customer") or ""
        if not str(raw).isdigit():
            raise SnapshotError("Choose a customer.")
        return customer_tab(user, int(raw))
    division = division_for(user, params.get("division", ""))
    if name == "money":
        return money_tab(user, division, last_year=params.get("year") == "last")
    if name == "customers":
        return customers_tab(user, division)
    if name == "suppliers":
        return suppliers_tab(user, division)
    if name == "sales":
        return sales_tab(user, division)
    if name == "purchasing":
        return purchasing_tab(user, division)
    if name == "production":
        return production_tab(user, division)
    if name == "people":
        return people_tab(user, division)
    raise SnapshotError("Unknown tab.")
