# ruff: noqa: F811 - the fixtures of test_journal are imported and used by name
"""Opening balances from QuickBooks' own Excel exports (backlog P2-28)."""

import io
from datetime import date
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.db.utils import DatabaseError
from openpyxl import Workbook

from apps.accounting import quickbooks as qb
from apps.accounting.models import Account, JournalLine, OpeningBalance
from apps.accounting.quickbooks import MigrationError
from apps.masters import customers
from apps.masters.models import Currency, Supplier

from .test_access import as_user, person
from .test_journal import acc, accountant, director  # noqa: F401

pytestmark = pytest.mark.django_db
D = Decimal


def book(rows) -> bytes:
    wb = Workbook()
    for r in rows:
        wb.active.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def role(name):
    return Account.objects.get(system_role=name)


def trial_balance(cash="500000", out_by=0):
    """As QuickBooks exports it: title rows with the date, Debit/Credit in alternate columns."""
    rows = [
        ["", "SML Engineers (Pvt) Ltd"],
        ["", "Trial Balance"],
        ["", "Oct 31, 26"],
        ["", "", "Debit", "", "Credit"],
        ["", f"1010 · {acc('1010').name}", float(cash) + out_by, None, None],
        ["", role("accounts_receivable").name, 150000, None, None],
        ["", role("accounts_payable").name, None, None, 80000],
        ["", acc("4010").name, None, None, 900000],
        ["", acc("6220").name, 330000, None, None],
        ["TOTAL", "", 980000 + out_by, None, 980000],
    ]
    return book(rows)


def receivables(amounts=(100000, 50000), name="Lanka Tiles PLC"):
    rows = [
        ["", "SML Engineers (Pvt) Ltd"],
        ["", "A/R Ageing Detail"],
        ["", "Type", "", "Date", "", "Num", "", "Due Date", "", "Open Balance"],
        [name],
    ]
    rows += [
        ["", "Invoice", "", "01/10/2026", "", f"INV-{n}", "", "31/10/2026", "", a]
        for n, a in enumerate(amounts)
    ]
    rows += [
        [f"Total {name}", "", "", "", "", "", "", "", "", sum(amounts)],
        ["TOTAL", "", "", "", "", "", "", "", "", sum(amounts)],
    ]
    return book(rows)


def payables():
    return book(
        [
            ["", "A/P Ageing Detail"],
            ["", "Type", "", "Date", "", "Num", "", "Name", "", "Due Date", "", "Open Balance"],
            ["Current"],
            [
                "",
                "Bill",
                "",
                "15/10/2026",
                "",
                "B-1",
                "",
                "Shenzhen Moulds Co",
                "",
                "14/11/2026",
                "",
                80000,
            ],
            ["Total Current", "", "", "", "", "", "", "", "", "", "", 80000],
        ]
    )


@pytest.fixture
def masters():
    sales = person("sales@sml.lk", "sales_executive", all_divisions=True)
    customers.create_customer(sales, {"name": "Lanka Tiles PLC", "currency": "LKR"})
    Supplier.objects.create(
        code="S0050",
        name="Shenzhen Moulds Co",
        currency=Currency.objects.get(code="LKR"),
        payment_terms_days=30,
    )


def files(**changes):
    return {
        "trial_balance": trial_balance(),
        "receivables": receivables(),
        "payables": payables(),
    } | changes


def test_quickbooks_files_become_one_opening_entry_approved_by_the_director(
    accountant, director, masters
):
    found = qb.check(**files())
    report = found["report"]
    assert report["errors"] == [], report
    assert (report["as_at"], report["debits"], report["receivables"], report["payables"]) == (
        "2026-10-31",
        "980000.00",
        "150000.00",
        "80000.00",
    )
    doc = qb.make(accountant, **files())
    lines = {
        (x.account.system_role or x.account.number, x.debit, x.credit)
        for x in doc.lines.select_related("account")
    }
    assert lines == {
        ("1010", D("500000.00"), 0),
        ("accounts_receivable", D("150000.00"), 0),
        ("accounts_payable", 0, D("80000.00")),
        ("retained_earnings", 0, D("570000.00")),  # 900,000 sales less 330,000 costs
    }
    qb.submit(accountant, doc)
    with pytest.raises(MigrationError):
        qb.approve(accountant, doc)  # nobody approves their own
    doc = qb.approve(director, doc)
    assert doc.status == "posted" and doc.journal_entry.entry_date == date(2026, 10, 31)
    debtor = JournalLine.objects.get(entry=doc.journal_entry, account=role("accounts_receivable"))
    assert debtor.customer.name == "Lanka Tiles PLC"
    with transaction.atomic(), pytest.raises(DatabaseError, match="never change"):
        OpeningBalance.objects.filter(pk=doc.pk).update(as_at=date(2026, 1, 1))
    with pytest.raises(MigrationError, match="posted already"):
        qb.make(accountant, **files())


def test_the_check_lists_everything_wrong(accountant, masters):
    report = qb.check(**files(trial_balance=trial_balance(out_by=6750)))["report"]
    assert any("out by 6,750.00" in e for e in report["errors"])
    report = qb.check(**files(receivables=receivables(amounts=(100000,))))["report"]
    assert any("open invoices add up to 100,000.00" in e for e in report["errors"])
    report = qb.check(**files(receivables=receivables(name="Unknown Traders")))["report"]
    assert any("Unknown Traders" in e for e in report["errors"])
    report = qb.check(trial_balance=trial_balance())["report"]
    assert any("upload the A/R aging" in e for e in report["errors"])
    with pytest.raises(MigrationError, match="Correct what the check found"):
        qb.make(accountant, trial_balance=trial_balance())
    with pytest.raises(MigrationError, match="not an Excel workbook"):
        qb.check(trial_balance=b"not a file")


def test_an_unknown_account_is_named(masters):
    content = book(
        [
            ["", "Oct 31, 26"],
            ["", "", "Debit", "", "Credit"],
            ["", "Fuel for the forklift", 10, None, None],
            ["", f"1010 · {acc('1010').name}", None, None, 10],
        ]
    )
    report = qb.check(trial_balance=content)["report"]
    assert any("Fuel for the forklift" in e for e in report["errors"])


def test_the_item_list_is_valued():
    content = book(
        [
            ["", "Item", "", "Description", "", "Type", "", "Cost", "", "Quantity On Hand"],
            ["", "PP-H001", "", "PP resin", "", "Stock Part", "", 450, "", 1000],
            ["", "Labour", "", "", "", "Service", "", 0, "", 0],
            ["", "Gloves", "", "", "", "Non-stock Part", "", 50, "", 10],
        ]
    )
    assert qb.read_items(content) == {"value": D("450000.00"), "items": 1}


def test_the_screens_api(accountant, masters):
    api = as_user(accountant)
    upload = {k: SimpleUploadedFile(f"{k}.xlsx", v) for k, v in files().items()}
    checked = api.post("/api/v1/migration/", upload, format="multipart")
    assert checked.status_code == 200, checked.json()
    assert checked.json()["report"]["errors"] == [] and checked.json()["document"] is None
    upload = {k: SimpleUploadedFile(f"{k}.xlsx", v) for k, v in files().items()} | {"make": "yes"}
    made = api.post("/api/v1/migration/", upload, format="multipart")
    assert made.status_code == 200 and made.json()["document"]["status"] == "draft"
    listed = api.get("/api/v1/migration/").json()
    assert listed["documents"][0]["total_debit"] == "650000.00"
    clerk = as_user(person("clerk@sml.lk", "clerk", all_divisions=True))
    assert clerk.get("/api/v1/migration/").status_code == 403


# --- Part 2: the open invoices and bills ------------------------------------------------------


@pytest.fixture
def posted(accountant, director, masters):
    doc = qb.submit(accountant, qb.make(accountant, **files()))
    return qb.approve(director, doc)


def test_open_items_wait_for_the_opening_balances(accountant, masters):
    report = qb.plan_open_items("receivables", receivables(), None)["report"]
    assert any("Post the opening balances first" in e for e in report["errors"])


def test_open_invoices_are_brought_over_and_agree_with_the_debtors(accountant, posted):
    from apps.sales import receivables as ar
    from apps.sales.models import TaxInvoice

    report = qb.load_open_items(accountant, "receivables", receivables())
    assert report == {"documents": 2, "total": "150000.00", "errors": [], "warnings": []}
    rows = TaxInvoice.objects.filter(opening=True).order_by("number")
    assert [(i.number, i.total_lkr, i.division.code, i.due_date) for i in rows] == [
        ("QB-INV-0", D("100000.00"), "HO", date(2026, 10, 31)),
        ("QB-INV-1", D("50000.00"), "HO", date(2026, 10, 31)),
    ]
    (row,) = ar.aging(accountant, date(2026, 11, 30))
    assert (row["total"], row["ledger"]) == ("150000.00", "150000.00")
    with pytest.raises(MigrationError, match="brought over already"):
        qb.load_open_items(accountant, "receivables", receivables())


def test_open_bills_are_brought_over_and_can_be_paid(accountant, posted):
    from apps.purchasing import invoices
    from apps.purchasing import payables as ap
    from apps.purchasing.models import SupplierInvoice

    qb.load_open_items(accountant, "payables", payables())
    (bill,) = SupplierInvoice.objects.filter(opening=True)
    assert (bill.invoice_no, bill.total_lkr, bill.status) == ("B-1", D("80000.00"), "posted")
    assert sum(i["open"] for i in ap.open_items(date(2026, 11, 30))) == D("80000.00")
    assert invoices.payable(bill.supplier, bill.division) == [bill]


def test_a_party_that_does_not_agree_is_refused(accountant, posted):
    report = qb.plan_open_items("receivables", receivables(amounts=(100000, 40000)), None)["report"]
    assert any(
        "come to 140,000.00 but the opening balances gave 150,000.00" in e for e in report["errors"]
    )
    with pytest.raises(MigrationError, match="Correct what the check found"):
        qb.load_open_items(accountant, "receivables", receivables(amounts=(100000, 40000)))


def test_unapplied_payments_are_taken_off_the_oldest():
    items = [
        {"amount": D("100"), "date": date(2026, 9, 1), "row": 1},
        {"amount": D("50"), "date": date(2026, 10, 1), "row": 2},
        {"amount": D("-120"), "date": date(2026, 10, 5), "row": 3},
    ]
    left, credit, applied = qb._apply_credits(items)
    assert [(d["row"], d["amount"]) for d in left] == [(2, D("30"))]
    assert (credit, applied) == (0, 1)


def test_the_open_items_api(accountant, posted):
    api = as_user(accountant)
    upload = {
        "receivables": SimpleUploadedFile("ar.xlsx", receivables()),
        "payables": SimpleUploadedFile("ap.xlsx", payables()),
        "load": "yes",
    }
    done = api.post("/api/v1/migration/open-items/", upload, format="multipart")
    assert done.status_code == 200, done.json()
    assert done.json()["receivables"]["documents"] == 2 and done.json()["payables"]["loaded"]
    state = api.get("/api/v1/migration/").json()
    assert state["open_invoices"] == {"count": 2, "total": "150000.00"}
    assert state["open_bills"] == {"count": 1, "total": "80000.00"}


# --- Practice run with made-up QuickBooks files (23 Dec 2026) ---------------------------------


def receivables_with(lines, name="Lanka Tiles PLC"):
    """The A/R ageing grouped by customer, with any lines (type, amount)."""
    rows = [
        ["", "Type", "", "Date", "", "Num", "", "Due Date", "", "Open Balance"],
        [name],
    ]
    rows += [
        ["", kind, "", f"0{n + 1}/10/2026", "", f"D-{n}", "", "31/10/2026", "", amount]
        for n, (kind, amount) in enumerate(lines)
    ]
    rows.append([f"Total {name}", "", "", "", "", "", "", "", "", sum(a for _, a in lines)])
    return book(rows)


def test_a_customer_paid_more_than_its_invoices_is_refused_before_posting(accountant, masters):
    """Part 2 could never bring such a customer's invoices over once part 1 is posted, and a
    posted opening entry never changes, so part 1 refuses it."""
    content = receivables_with([("Invoice", 100000), ("Invoice", 100000), ("Payment", -50000)])
    report = qb.check(**files(receivables=content))["report"]
    assert report["errors"] == [], report  # fits: taken off the oldest, with a warning
    assert any("1 customer payments and credit notes (50,000.00)" in w for w in report["warnings"])

    tb = trial_balance()  # debtors 150,000; payments that fit are never refused
    over = receivables_with([("Invoice", 400000), ("Payment", -200000), ("Payment", -50000)])
    assert qb.check(**files(trial_balance=tb, receivables=over))["report"]["errors"] == []
    over = receivables_with([("Payment", -250000), ("Invoice", 400000)])
    assert qb.check(**files(receivables=over))["report"]["errors"] == []
    credit = receivables_with([("Invoice", 100000), ("Payment", -250000), ("Invoice", 300000)])
    assert qb.check(**files(receivables=credit))["report"]["errors"] == []
    # A customer in credit: two customers netting to the debtors balance
    rows = [
        ["", "Type", "", "Date", "", "Num", "", "Due Date", "", "Open Balance"],
        ["Lanka Tiles PLC"],
        ["", "Invoice", "", "01/10/2026", "", "INV-1", "", "31/10/2026", "", 200000],
        ["Total Lanka Tiles PLC", "", "", "", "", "", "", "", "", 200000],
        ["Galle Agro Equipment"],
        ["", "Invoice", "", "01/09/2026", "", "INV-2", "", "30/09/2026", "", 10000],
        ["", "Payment", "", "05/10/2026", "", "CHQ 1", "", "05/10/2026", "", -60000],
        ["Total Galle Agro Equipment", "", "", "", "", "", "", "", "", -50000],
    ]
    report = qb.check(**files(receivables=book(rows)))["report"]
    assert any(
        "Galle Agro Equipment: payments and credits of 50,000.00 are more than the open invoices"
        in e
        for e in report["errors"]
    ), report["errors"]
    with pytest.raises(MigrationError, match="Correct what the check found"):
        qb.make(accountant, **files(receivables=book(rows)))


def test_a_supplier_paid_twice_is_refused_before_posting(masters):
    rows = [
        ["", "Type", "", "Date", "", "Num", "", "Name", "", "Due Date", "", "Open Balance"],
        ["Current"],
        [
            "",
            "Bill",
            "",
            "15/10/2026",
            "",
            "B-1",
            "",
            "Shenzhen Moulds Co",
            "",
            "14/11/2026",
            "",
            100000,
        ],
        [
            "",
            "Bill Pmt -Cheque",
            "",
            "20/10/2026",
            "",
            "1001",
            "",
            "Shenzhen Moulds Co",
            "",
            "20/10/2026",
            "",
            -100000,
        ],
        [
            "",
            "Bill",
            "",
            "16/10/2026",
            "",
            "B-2",
            "",
            "Polymer Lanka",
            "",
            "14/11/2026",
            "",
            100000,
        ],
        [
            "",
            "Credit",
            "",
            "21/10/2026",
            "",
            "CN-1",
            "",
            "Polymer Lanka",
            "",
            "21/10/2026",
            "",
            -20000,
        ],
    ]
    report = qb.check(**files(payables=book(rows)))["report"]
    assert not any("Shenzhen" in e for e in report["errors"])  # paid in full: nil, no error
    assert any("2 supplier payments and credits (120,000.00)" in w for w in report["warnings"])
    rows[3][-1] = -180000
    report = qb.check(**files(payables=book(rows)))["report"]
    assert any(
        "Shenzhen Moulds Co: payments and credits of 80,000.00 are more than the open bills" in e
        for e in report["errors"]
    ), report["errors"]


def _tb(extra):
    rows = [
        ["", "Oct 31, 26"],
        ["", "", "Debit", "", "Credit"],
        ["", f"1010 · {acc('1010').name}", 500000, None, None],
        ["", acc("4010").name, None, None, 500000],
    ]
    return book(rows + extra)


def test_balances_the_clean_up_should_clear_are_shown_to_the_director(
    accountant, director, masters
):
    from apps.accounting import services
    from apps.accounting.models import DetailType

    uncategorised = services.create_account(
        accountant,
        name="Uncategorized Expenses",
        account_type="expense",
        detail_type=DetailType.objects.filter(account_type="expense").first(),
    )
    content = _tb(
        [
            ["", role("undeposited_funds").name, 218200000, None, None],
            ["", role("opening_balance_equity").name, None, None, 20300000],
            ["", uncategorised.name, 1180500, None, None],
            ["", role("retained_earnings").name, None, None, 199080500],
        ]
    )
    report = qb.check(trial_balance=content)["report"]
    assert report["errors"] == [], report
    assert [w.split(" stands at ")[0] for w in report["warnings"]] == [
        role("undeposited_funds").name,
        f"{role('opening_balance_equity').name} in QuickBooks",
        "Uncategorized Expenses",
    ]
    doc = qb.make(accountant, trial_balance=content)
    shown = as_user(accountant).get("/api/v1/migration/").json()["documents"][0]
    assert shown["report"]["warnings"] == doc.report["warnings"]


def test_quickbooks_inventory_asset_is_not_posted_twice(accountant, masters):
    """QuickBooks' own Inventory Asset account, added with the detail type Inventory, goes
    against Opening balance equity like the stock accounts: the opening stock count posts the
    stock."""
    from apps.accounting import services
    from apps.accounting.models import DetailType

    inventory = services.create_account(
        accountant,
        name="Inventory Asset",
        number="1250",
        account_type="other_current_asset",
        detail_type=DetailType.objects.get(account_type="other_current_asset", name="Inventory"),
    )
    content = _tb(
        [
            ["", inventory.name, 14277000, None, None],
            ["", role("retained_earnings").name, None, None, 14277000],
        ]
    )
    found = qb.check(trial_balance=content)
    assert found["report"]["stock_in_trial_balance"] == "14277000.00"
    assert {x["account"].system_role for x in found["lines"]} >= {"opening_balance_equity"}
    assert inventory not in {x["account"] for x in found["lines"]}

    stock_named = services.create_account(
        accountant,
        name="Stock in trade",
        account_type="other_current_asset",
        detail_type=DetailType.objects.get(
            account_type="other_current_asset", name="Prepaid expenses"
        ),
    )
    content = _tb(
        [
            ["", stock_named.name, 1000, None, None],
            ["", role("retained_earnings").name, None, None, 1000],
        ]
    )
    (warning,) = qb.check(trial_balance=content)["report"]["warnings"]
    assert "not a stock account" in warning


def test_the_ar_ageing_grouped_by_age_band_is_read_by_name():
    """QuickBooks' A/R Aging Detail can be grouped by age band, with the customer in a Name
    column, like the A/P ageing: the bands are not customers."""
    rows = [
        ["", "Type", "", "Date", "", "Num", "", "Name", "", "Due Date", "", "Open Balance"],
        ["Current"],
        [
            "",
            "Invoice",
            "",
            "01/10/2026",
            "",
            "INV-1",
            "",
            "Lanka Tiles PLC",
            "",
            "31/10/2026",
            "",
            100000,
        ],
        ["Total Current", "", "", "", "", "", "", "", "", "", "", 100000],
        ["31 - 60"],
        [
            "",
            "Invoice",
            "",
            "01/08/2026",
            "",
            "INV-0",
            "",
            "Lanka Tiles PLC",
            "",
            "31/08/2026",
            "",
            50000,
        ],
        [
            "",
            "Invoice",
            "",
            "02/08/2026",
            "",
            "INV-9",
            "",
            "Kandy Traders",
            "",
            "01/09/2026",
            "",
            7000,
        ],
        ["Total 31 - 60", "", "", "", "", "", "", "", "", "", "", 57000],
        ["TOTAL", "", "", "", "", "", "", "", "", "", "", 157000],
    ]
    content = book(rows)
    got = qb.read_receivables(content)
    assert dict(got["customers"]) == {"Lanka Tiles PLC": D("150000"), "Kandy Traders": D("7000")}
    assert [(i["party"], i["num"]) for i in qb.read_receivable_items(content)] == [
        ("Lanka Tiles PLC", "INV-1"),
        ("Lanka Tiles PLC", "INV-0"),
        ("Kandy Traders", "INV-9"),
    ]


def test_non_inventory_parts_are_not_stock():
    content = book(
        [
            ["", "Item", "", "Type", "", "Cost", "", "Quantity On Hand"],
            ["", "PP-H001", "", "Inventory Part", "", 450, "", 1000],
            ["", "Cutting oil", "", "Non-inventory Part", "", 980, "", 200],
        ]
    )
    assert qb.read_items(content) == {"value": D("450000.00"), "items": 1}


def test_a_name_ending_in_a_full_stop_is_listed_once(masters):
    report = qb.check(**files(receivables=receivables(name="Unilever Sri Lanka Ltd.")))["report"]
    assert any(e.endswith("same name): Unilever Sri Lanka Ltd.") for e in report["errors"])


def test_the_class_finds_its_division_or_is_refused(accountant, posted):
    def with_class(name):
        rows = [
            ["", "Type", "", "Date", "", "Num", "", "Due Date", "", "Class", "", "Open Balance"],
            ["Lanka Tiles PLC"],
            ["", "Invoice", "", "01/10/2026", "", "INV-0", "", "31/10/2026", "", name, "", 150000],
        ]
        return book(rows)

    planned = qb.plan_open_items("receivables", with_class("Injection Moulding"), None)["planned"]
    assert planned[0]["division"].code == "IM"
    planned = qb.plan_open_items("receivables", with_class("ws"), None)["planned"]
    assert planned[0]["division"].code == "WS"
    report = qb.plan_open_items("receivables", with_class("Garden furniture"), None)["report"]
    assert any("the class Garden furniture is not a division" in e for e in report["errors"])
