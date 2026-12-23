"""Demo data for trying the ERP (backlog P1-12, P15-12, P16-14): loads through the normal
services, never on production, each part once only."""

import io
import re
from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from apps.core import crypto
from apps.core.models import User
from apps.inventory.models import (
    GoodsReceipt,
    IncomingInspection,
    InspectionPlan,
    Item,
    OpeningStock,
)
from apps.masters.models import Customer, Machine, Section
from apps.payments.models import SupplierPayment
from apps.payroll.models import Employee
from apps.production import jobs, plan, rates
from apps.production.models import Bom, JobOrder, PlanEntry, ProductionOrder
from apps.purchasing import reports
from apps.purchasing.models import PurchaseOrder, SupplierInvoice
from apps.sales.models import CustomerAdvance, Quotation, SalesOrder
from apps.vouchers.management.commands import load_demo_data
from apps.vouchers.models import Voucher

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def memory_storage(settings):
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }


def test_demo_data_covers_every_stage(settings, monkeypatch):
    settings.DEBUG = True
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    out = io.StringIO()
    call_command("load_demo_data", stdout=out)
    text = out.getvalue()

    people = User.objects.filter(email__endswith="@demo.sml.lk")
    assert sorted(people.values_list("email", flat=True)) == [
        "accountant2@demo.sml.lk",
        "accountant@demo.sml.lk",
        "cashier@demo.sml.lk",
        "clerk@demo.sml.lk",
        "director@demo.sml.lk",
        "hr@demo.sml.lk",
        "planner@demo.sml.lk",
        "productionmanager@demo.sml.lk",
        "purchasing@demo.sml.lk",
        "qc@demo.sml.lk",
        "sales2@demo.sml.lk",
        "sales@demo.sml.lk",
        "salesmanager@demo.sml.lk",
        "stores@demo.sml.lk",
        "supervisor@demo.sml.lk",
        "wssupervisor@demo.sml.lk",
    ]
    secret = re.search(r"Key: ([A-Z2-7]{32})", text).group(1)
    assert {crypto.decrypt(u.totp_secret_encrypted) for u in people} == {secret}
    assert all(u.check_password("Demo-SML-2026!") for u in people)

    statuses = sorted(Voucher.objects.values_list("status", flat=True))
    assert statuses == sorted(
        [
            "draft",
            "submitted",
            "submitted",
            "returned",
            "accountant_approved",
            "director_approved",
            "partly_paid",
            "paid",
        ]
    )
    assert SupplierPayment.objects.count() == 2
    assert all(v.attachments.exists() for v in Voucher.objects.exclude(status="draft"))
    # Sales (P15-12): quotations at every stage, an open order and an advance.
    assert sorted(Quotation.objects.values_list("status", flat=True)) == [
        "accepted",
        "accepted",  # the machining one (P3-22 preparation)
        "awaiting_approval",
        "awaiting_approval",  # the second Sales Executive's (retest)
        "draft",
        "lost",
        "sent",
    ]
    # Testing T9: the demo quotations carry VAT and SSCL, not "No tax" (retest round 9: the
    # drive shaft's too, so its invoice is a VAT invoice).
    for q in Quotation.objects.all():
        assert all(line.tax_code and line.tax_code.code == "VAT-SSCL-M" for line in q.lines.all())
    # Round 8: made goods take SSCL at 2.125%, and new quotation lines start with that code.
    from apps.sales import invoices as sales_invoices

    defaults = {row["division"]: row for row in sales_invoices.default_tax_codes()}
    assert defaults["IM"]["tax_code"] == defaults["WS"]["tax_code"] == "VAT-SSCL-M"
    assert defaults["IM"]["tooling_tax_code"] is None  # mould making: the tax advisor decides
    order = SalesOrder.objects.get(customer_po="UL/PO/7781")
    assert (order.status, order.customer_po) == ("open", "UL/PO/7781")
    assert order.lines.get().schedule.count() == 3
    assert CustomerAdvance.objects.get().status == "approved"
    assert Customer.objects.count() == 3
    # Purchasing (P16-14): POs at every stage, a GRN waiting for QC, a posted and a held invoice.
    assert sorted(Item.objects.values_list("code", flat=True)) == [
        "BAG-1K",
        "CAP-38",
        "CNMG-120408",
        "EN8-40",
        "EN8-45",
        "M8-INSERT",
        "MB-WHT",
        "PP-H-25",
        "SH-600",
    ]
    assert InspectionPlan.objects.get(item__code="PP-H-25").parameters.count() == 2
    assert sorted(PurchaseOrder.objects.values_list("status", flat=True)) == [
        "awaiting_approval",
        "draft",
        "partly_received",
        "received",
        "received",
    ]
    assert GoodsReceipt.objects.filter(status="confirmed").count() == 3
    waiting = GoodsReceipt.objects.get(lines__inspection__isnull=True)
    assert waiting.lines.get().packages.count() == 10
    assert sorted(IncomingInspection.objects.values_list("accepted_quantity", flat=True)) == [
        500,
        4800,
    ]
    assert sorted(SupplierInvoice.objects.values_list("invoice_no", "status")) == [
        ("PRL-2301", "posted"),
        ("PTL-7702", "held"),
    ]
    director = people.get(email="director@demo.sml.lk")
    assert reports.grni_ledger_balance() == "60000.00"  # 4,800 inserts at 12.50, held
    assert len(reports.held_invoices(director)) == 1
    # Production (P3): staff on a roster, presses, mould, approved BOM, stock, rates, orders
    # and today's plan, ready for the Supervisor's shift report.
    supervisor = people.get(email="supervisor@demo.sml.lk")
    section = Section.objects.get(code="IM-MLD")
    assert list(section.supervisors.all()) == [supervisor]
    assert Employee.objects.filter(section=section).count() == 4
    presses = set(Machine.objects.filter(section=section).values_list("code", flat=True))
    assert {"IMM-150", "IMM-250"} <= presses
    bom = Bom.objects.get(item__code="CAP-38")
    assert (bom.status, bom.mould.code) == ("approved", "MD-C38")
    assert sorted(ProductionOrder.objects.values_list("status", "purpose")) == [
        ("draft", "stock"),
        ("released", "sales"),
    ]
    released = ProductionOrder.objects.get(status="released")
    assert released.bom_lines.count() == 3 and released.dues.get().quantity == 20000
    today = timezone.localdate()
    assert PlanEntry.objects.filter(day=today, order=released).count() == 1
    # Owner's testing (T5): a week of plan, so later testing days still have a planned run.
    planned = PlanEntry.objects.filter(order=released, shift__code="G", machine__code="IMM-250")
    week = [today + timedelta(days=n) for n in range(7)]
    assert sorted(planned.values_list("day", flat=True)) == week
    assert rates.labour_on(section) == Decimal("450")
    assert set(OpeningStock.objects.values_list("status", flat=True)) == {"posted"}
    assert plan.board(people.get(email="planner@demo.sml.lk"), today.isoformat(), 1)["entries"]
    assert "supervisor@demo.sml.lk" in text
    # Machining (P3-22 preparation): a routing, BOM, a won and costed quotation, the sales
    # order and a released job with its bar issued, ready for the Workshop supervisor.
    ws_supervisor = people.get(email="wssupervisor@demo.sml.lk")
    assert ws_supervisor in Section.objects.get(code="C-LAT").supervisors.all()
    job = JobOrder.objects.get(item__code="SH-600")
    assert (job.status, job.quantity, job.sales_line.order.customer_po) == (
        "released",
        Decimal("30"),
        "LTM/PO/3310",
    )
    assert [o.seq for o in job.operations.all()] == [10, 20]
    assert job.sales_line.quotation_line.costing.weight_kg == Decimal("7.6")
    assert jobs.net_issued(job)
    assert "wssupervisor@demo.sml.lk" in text
    with pytest.raises(CommandError, match="already loaded"):
        call_command("load_demo_data", stdout=io.StringIO())


def test_never_on_production(settings, monkeypatch):
    settings.DEBUG = False
    monkeypatch.setenv("APP_ENVIRONMENT", "production")
    with pytest.raises(CommandError, match="never production"):
        call_command("load_demo_data", stdout=io.StringIO())
    monkeypatch.delenv("APP_ENVIRONMENT")
    with pytest.raises(CommandError, match="never production"):
        call_command("load_demo_data", stdout=io.StringIO())
    assert not User.objects.filter(email__endswith="@demo.sml.lk").exists()


def test_a_pc_with_the_earlier_demo_gets_only_the_missing_part(settings, monkeypatch):
    """The owner's PC was loaded before purchasing existed: running the command again adds the
    purchasing part with the same password and authenticator entry, and nothing twice."""
    settings.DEBUG = True
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    monkeypatch.setattr(load_demo_data, "PARTS", ("vouchers", "sales"))
    call_command("load_demo_data", stdout=io.StringIO())
    assert not User.objects.filter(email="stores@demo.sml.lk").exists()
    assert not PurchaseOrder.objects.exists()
    vouchers = Voucher.objects.count()

    monkeypatch.undo()
    settings.DEBUG = True
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    out = io.StringIO()
    call_command("load_demo_data", stdout=out)
    assert (
        "Demo data loaded: purchasing, production, machining, workshop_operators, "
        "workshop_inspection, retest, tax_details, round6_details, round7_details, "
        "round8_details." in out.getvalue()
    )
    assert Voucher.objects.count() == vouchers
    assert Customer.objects.count() == 3
    assert PurchaseOrder.objects.count() == 5
    secrets = {
        crypto.decrypt(u.totp_secret_encrypted)
        for u in User.objects.filter(email__endswith="@demo.sml.lk")
    }
    assert len(secrets) == 1
    assert User.objects.get(email="qc@demo.sml.lk").check_password("Demo-SML-2026!")
    with pytest.raises(CommandError, match="already loaded"):
        call_command("load_demo_data", stdout=io.StringIO())


def test_a_pc_with_the_earlier_demo_gets_the_workshop_operators(settings, monkeypatch):
    """Owner's answer to Q3 (12 Nov 2026): a PC loaded before the workshop operators existed
    gets just them on the next run, in their sections; the Operator list then offers them."""
    settings.DEBUG = True
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    monkeypatch.setattr(
        load_demo_data, "PARTS", ("vouchers", "sales", "purchasing", "production", "machining")
    )
    call_command("load_demo_data", stdout=io.StringIO())
    assert not Employee.objects.filter(division__code="WS").exists()
    assert not InspectionPlan.objects.filter(item__code="SH-600").exists()
    people = User.objects.count()

    monkeypatch.undo()
    settings.DEBUG = True
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    out = io.StringIO()
    call_command("load_demo_data", stdout=out)
    assert (
        "Demo data loaded: workshop_operators, workshop_inspection, retest, tax_details, "
        "round6_details, round7_details, round8_details." in out.getvalue()
    )
    # Owner's testing (W10): the drive shaft's check is there for QC.
    check = InspectionPlan.objects.get(item__code="SH-600").parameters.get()
    assert (check.name, check.minimum, check.maximum, check.unit) == (
        "Diameter",
        Decimal("44.95"),
        Decimal("45.05"),
        "mm",
    )
    assert User.objects.count() == people + 2  # the operators are no users; the retest adds two
    workshop = {
        (e.number, e.section.code)
        for e in Employee.objects.filter(division__code="WS").select_related("section")
    }
    assert workshop == {
        ("E201", "M-BSW"),
        ("E202", "M-BSW"),
        ("E203", "C-LAT"),
        ("E204", "C-LAT"),
    }
    with pytest.raises(CommandError, match="already loaded"):
        call_command("load_demo_data", stdout=io.StringIO())


def test_a_pc_with_the_earlier_demo_gets_the_retest_people(settings, monkeypatch):
    """Owner's retest (test scripts 6.1, 6.2, 7.8; testing T9): a PC loaded before gets a
    second Sales Executive with a taxed quotation waiting for the Director, and a second
    Accountant, on the next run, with the same password and authenticator entry."""
    settings.DEBUG = True
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    parts = load_demo_data.PARTS
    monkeypatch.setattr(load_demo_data, "PARTS", parts[: parts.index("retest")])
    call_command("load_demo_data", stdout=io.StringIO())
    assert not User.objects.filter(email="sales2@demo.sml.lk").exists()

    monkeypatch.undo()
    settings.DEBUG = True
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    out = io.StringIO()
    call_command("load_demo_data", stdout=out)
    assert (
        "Demo data loaded: retest, tax_details, round6_details, round7_details, "
        "round8_details." in out.getvalue()
    )
    kamani = User.objects.get(email="sales2@demo.sml.lk")
    assert kamani.check_password("Demo-SML-2026!")
    assert (
        User.objects.get(email="accountant2@demo.sml.lk")
        .role_assignments.filter(role__code="accountant")
        .exists()
    )
    theirs = Quotation.objects.get(created_by=kamani)
    assert theirs.status == "awaiting_approval"
    assert theirs.tax_total > 0 and theirs.lines.get().tax_code.code == "VAT-SSCL-M"


def test_the_demo_has_tax_details_and_an_earlier_demo_gets_them(settings, monkeypatch):
    """Owner's retest, Round 5: suppliers carry VAT numbers (so VAT is added by default on
    their POs), the company has its TIN and the divisions their tax invoice codes, so the
    first tax invoice can be issued. A PC loaded before gets them on the next run; a value
    typed in on that PC is kept."""
    from apps.core.models import Company, Division
    from apps.masters.models import Supplier

    settings.DEBUG = True
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    parts = load_demo_data.PARTS
    monkeypatch.setattr(load_demo_data, "PARTS", parts[: parts.index("tax_details")])
    call_command("load_demo_data", stdout=io.StringIO())
    assert Division.objects.get(code="IM").tax_invoice_code == ""
    Supplier.objects.filter(name="Ceylon Oxygen Ltd").update(vat_no="999999999-7000")

    monkeypatch.undo()
    settings.DEBUG = True
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    out = io.StringIO()
    call_command("load_demo_data", stdout=out)
    assert (
        "Demo data loaded: tax_details, round6_details, round7_details, round8_details."
        in out.getvalue()
    )
    assert Supplier.objects.get(name="Polymer Resins Lanka (Pvt) Ltd").vat_no == "114567002-7000"
    assert Supplier.objects.get(name="Ceylon Oxygen Ltd").vat_no == "999999999-7000"  # kept
    assert Supplier.objects.get(name="Ceylon Electricity Board").vat_no == ""
    company = Company.objects.get(pk=1)
    assert company.tin == "114500001"
    codes = dict(Division.objects.values_list("code", "tax_invoice_code"))
    assert codes["WS"] == "W1" and codes["IM"] == "M1" and codes["HO"] == ""


def test_an_earlier_demo_gets_the_masterbatch_and_unilevers_tin(settings, monkeypatch):
    """Owner's retest, Round 6 (17 Dec 2026): on a PC whose sales demo was loaded before the
    fix, the costing's masterbatch list stayed empty, because a part loads only once. The next
    run adds the white masterbatch, priced from today, so a new quotation's costing offers it,
    and gives Unilever its TIN; a TIN typed in on that PC is kept."""
    from apps.masters import costing_rates
    from apps.masters.models import Material
    from apps.sales import costing

    settings.DEBUG = True
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    parts = load_demo_data.PARTS
    monkeypatch.setattr(load_demo_data, "PARTS", parts[: parts.index("round6_details")])
    call_command("load_demo_data", stdout=io.StringIO())
    assert not Material.objects.filter(code="MB-WHT").exists()
    unilever = Customer.objects.get(name="Unilever Sri Lanka Ltd")
    assert unilever.tin == ""

    monkeypatch.undo()
    settings.DEBUG = True
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    out = io.StringIO()
    call_command("load_demo_data", stdout=out)
    assert "Demo data loaded: round6_details, round7_details, round8_details." in out.getvalue()
    # Round 7 (owner): the costing materials name the stock items they are bought as.
    assert Material.objects.get(code="PP-H").stock_item.code == "PP-H-25"
    assert Material.objects.get(code="MB-WHT").stock_item.code == "MB-WHT"
    mb = Material.objects.get(code="MB-WHT")
    assert mb.kind == "masterbatch"
    assert costing_rates.material_rate_on(mb, timezone.localdate()) == Decimal("1500.00")
    unilever.refresh_from_db()
    assert (unilever.tin, unilever.vat_no) == ("114203678", "114203678-7000")

    # The costing of the draft quotation made today offers it.
    draft = Quotation.objects.get(status="draft", quote_date=timezone.localdate())
    page = costing.page(draft.created_by, draft)
    assert "MB-WHT" in [m["code"] for m in page["materials"] if m["kind"] == "masterbatch"]

    with pytest.raises(CommandError, match="already loaded"):
        call_command("load_demo_data", stdout=io.StringIO())


def test_a_tin_typed_in_on_the_pc_is_kept(settings, monkeypatch):
    settings.DEBUG = True
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    parts = load_demo_data.PARTS
    monkeypatch.setattr(load_demo_data, "PARTS", parts[: parts.index("round6_details")])
    call_command("load_demo_data", stdout=io.StringIO())
    Customer.objects.filter(name="Unilever Sri Lanka Ltd").update(tin="999")

    monkeypatch.undo()
    settings.DEBUG = True
    monkeypatch.delenv("APP_ENVIRONMENT", raising=False)
    call_command("load_demo_data", stdout=io.StringIO())
    assert Customer.objects.get(name="Unilever Sri Lanka Ltd").tin == "999"
