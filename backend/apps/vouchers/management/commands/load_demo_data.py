"""Demo data for trying the ERP on a PC or the test server (backlog P1-12).

    python manage.py load_demo_data

Creates a Clerk, Accountant, Director and Cashier, a Sales Executive and a Sales Manager (one
shared authenticator entry), suppliers, a bank account with a cheque book, tax rates, and
vouchers at every stage: draft, returned, waiting for the Accountant, waiting for the Director,
approved, part-paid and paid. For sales (P15-12): customers, materials, machines and costing
rates, and quotations at every stage (draft, waiting for the Director, sent and expiring this
week, won with an open sales order and an advance, lost). For purchasing (P16-14): a Purchasing
Officer, a Stores Manager and a QC Inspector, items, an inspection plan, and purchase orders at
every stage through goods receipt, QC and the supplier invoice. For production (P3): an HR and
Payroll Officer, a Production Planner, a Supervisor and a Production Manager, moulding
employees on a day roster, two presses with hourly rates, a mould, a cap with an approved
moulding BOM, masterbatch and bags in stock, cost rates, a released production order for the
won sales order and a draft one for stock, and the plan for today and the next six days, so the
Supervisor can enter today's shift report. For machining (P3-22 preparation): a Workshop
supervisor for the bandsaw and CNC lathe sections, a bandsaw, a drive shaft with an approved
routing (cut, turn) and BOM, EN8 bar in stock, cost rates, a won quotation with its costing,
the confirmed sales order, and a released job with its bar issued, so the Workshop supervisor
can scan the job card in today's shift report. Everything goes through the normal services,
so every business rule applies.

It refuses to run on a production server. Each part (vouchers, sales, purchasing, production)
loads once per
database: on a PC that already has the earlier demo data, running it again adds only the parts
that are missing, with the same password and authenticator entry.
"""

import io
import os
from datetime import date, timedelta
from decimal import Decimal

import pyotp
import segno
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from openpyxl import Workbook
from reportlab.lib.pagesizes import A5
from reportlab.pdfgen import canvas

from apps.accounting import services as chart
from apps.accounting import taxes
from apps.accounting.models import Account, DetailType, TaxCode, TaxComponent
from apps.core import crypto, organisation
from apps.core.models import AccessOverride, Company, Division, Role, User, UserRole
from apps.inventory import inspections, items, receipts
from apps.inventory.inspections import ParameterInput, ResultInput
from apps.inventory.models import IncomingInspection
from apps.inventory.packages import PackageInput
from apps.masters import banking, costing_rates, customers, suppliers
from apps.masters import services as masters
from apps.masters.models import CompanyAccount, Customer, Section, Supplier
from apps.payments import services as payments
from apps.purchasing import invoices
from apps.purchasing import orders as purchase_orders
from apps.purchasing.invoices import LineInput as InvoiceLine
from apps.purchasing.orders import LineInput as POLine
from apps.sales import advances, orders, workflow
from apps.sales import services as quotations
from apps.sales.orders import Delivery
from apps.sales.orders import LineInput as OrderLine
from apps.sales.services import BreakInput
from apps.sales.services import LineInput as QuoteLine
from apps.vouchers import services
from apps.vouchers.models import VoucherType
from apps.vouchers.services import CodingInput, LineInput, SplitInput

DEMO_DOMAIN = "demo.sml.lk"
# Public on purpose: demo users exist only on a PC or the test server (never production).
PASSWORD = "Demo-SML-2026!"  # noqa: S105
# (sign-in name, full name, role, part of the demo it comes with)
PEOPLE = [
    ("clerk", "Nimal Perera", "clerk", "vouchers"),
    ("accountant", "Kumari Silva", "accountant", "vouchers"),
    ("director", "Ruwan Jayasinghe", "director", "vouchers"),
    ("cashier", "Sunil Fernando", "cashier", "vouchers"),
    ("sales", "Dilini Wijesekara", "sales_executive", "sales"),
    ("salesmanager", "Chaminda Ratnayake", "sales_manager", "sales"),
    ("purchasing", "Priyanka Gunawardena", "purchasing_officer", "purchasing"),
    ("stores", "Kamal Bandara", "store_supervisor", "purchasing"),
    ("qc", "Sanjeewa Dias", "qc_inspector", "purchasing"),
    ("hr", "Nadeeka Herath", "hr_payroll_officer", "production"),
    ("planner", "Asanka Weerasinghe", "production_planner", "production"),
    ("supervisor", "Lasith Kumara", "production_supervisor", "production"),
    ("productionmanager", "Thilini Abeysekara", "production_manager", "production"),
    ("wssupervisor", "Nuwan Silva", "production_supervisor", "machining"),
    # For the owner's retest (test scripts 6.1, 6.2 and 7.8): a second Sales Executive, and a
    # second Accountant so a voucher the Accountant makes herself can still be approved.
    ("sales2", "Kamani Jayawardena", "sales_executive", "retest"),
    ("accountant2", "Shirani Fonseka", "accountant", "retest"),
]
# Each part is there once its first person is (or, for a part without people, its first record).
PARTS = (
    "vouchers",
    "sales",
    "purchasing",
    "production",
    "machining",
    "workshop_operators",
    "workshop_inspection",
    "retest",
    "tax_details",
    "round6_details",
    "round7_details",
    "round8_details",
)
# Round 8 (22 Dec 2026): goods SML makes carry SSCL at the manufactured rate (owner, 2 Nov
# 2026: 2.125%), not the services rate of VAT-SSCL. Each production division's new quotation
# lines start with this code. Tooling is left without a default until the tax advisor says
# which code mould making takes.
MADE_GOODS_TAX_CODE = "VAT-SSCL-M"
# Owner's retest, Round 5 (16 Dec 2026): made-up tax details, so VAT is added by default on
# POs to VAT-registered suppliers and the first tax invoice can be issued straight away.
# (supplier name, VAT registration no.); the company's TIN and VAT no.; division -> tax
# invoice code. Only blanks are filled: anything typed in on this PC is kept.
DEMO_SUPPLIER_VAT = [
    ("Lanka Steel Traders", "114567001-7000"),
    ("Polymer Resins Lanka (Pvt) Ltd", "114567002-7000"),
    ("Ceylon Oxygen Ltd", "114567003-7000"),
    ("Precision Tools Lanka (Pvt) Ltd", "114567004-7000"),
    ("Dialog Axiata PLC", "114567005-7000"),
]
DEMO_COMPANY_TAX = {"tin": "114500001", "vat_no": "114500001-7000"}
DEMO_INVOICE_CODES = {"WS": "W1", "IM": "M1"}
# Owner's retest, Round 6 (16-17 Dec 2026): the costing's masterbatch list was empty and
# Unilever had no TIN. A separate part, so a PC whose sales demo was loaded earlier gets them
# too. (masterbatch for costing, its price per kg); the customer given a TIN and VAT number.
DEMO_STOCK_ITEMS = (("PP-H", "PP-H-25"), ("MB-WHT", "MB-WHT"))  # costing material, stock item
DEMO_MASTERBATCH = {"code": "MB-WHT", "name": "White masterbatch", "kind": "masterbatch"}
DEMO_MASTERBATCH_RATE = "1500"
DEMO_UNILEVER = "Unilever Sri Lanka Ltd"
DEMO_UNILEVER_TAX = {"tin": "114203678", "vat_no": "114203678-7000"}
# Owner's answer to Q3 (12 Nov 2026): made-up workshop operators, so the Operator list of a
# workshop shift report is not empty. (number, name, section)
WORKSHOP_OPERATORS = [
    ("E201", "Chathura Bandara", "M-BSW"),
    ("E202", "Pradeep Senanayake", "M-BSW"),
    ("E203", "Isuru Madushanka", "C-LAT"),
    ("E204", "Dinesh Wickramasinghe", "C-LAT"),
]


def invoice_pdf(title: str, lines: list[str]) -> SimpleUploadedFile:
    """A small PDF that stands in for a scanned invoice."""
    out = io.BytesIO()
    page = canvas.Canvas(out, pagesize=A5)
    page.setFont("Helvetica-Bold", 16)
    page.drawString(40, 540, title)
    page.setFont("Helvetica", 11)
    for i, text in enumerate(lines):
        page.drawString(40, 500 - i * 18, text)
    page.setFont("Helvetica-Oblique", 9)
    page.drawString(40, 40, "DEMO INVOICE - for testing the SML ERP only")
    page.save()
    return SimpleUploadedFile(f"{title.lower().replace(' ', '-')}.pdf", out.getvalue())


# Days of production plan the demo makes, from the load day (owner's testing, T5, 11 Nov 2026).
DEMO_PLAN_DAYS = 7


class Command(BaseCommand):
    help = "Load demo users, suppliers, accounts and vouchers (never on production)."

    def handle(self, *args, **options):
        environment = os.environ.get("APP_ENVIRONMENT", "")
        if environment == "production" or not (settings.DEBUG or environment == "test"):
            raise CommandError("Demo data is only for a PC or the test server, never production.")
        missing = [part for part in PARTS if not self.loaded(part)]
        if not missing:
            raise CommandError("The demo data is already loaded.")
        if "vouchers" in missing:
            secret = pyotp.random_base32()
        else:
            clerk = User.objects.get(email=f"clerk@{DEMO_DOMAIN}")
            secret = crypto.decrypt(clerk.totp_secret_encrypted)
        try:
            with transaction.atomic():
                people = self.people(secret, missing)
                self.bank_rights(people, missing)
                if "vouchers" in missing:
                    self.setup(people)
                    self.vouchers(people)
                else:
                    self.existing()
                if "sales" in missing:
                    self.sales(people)
                if "purchasing" in missing:
                    self.purchasing(people)
                if "production" in missing:
                    self.production(people)
                if "machining" in missing:
                    self.machining(people)
                if "workshop_operators" in missing:
                    self.workshop_operators(people)
                if "workshop_inspection" in missing:
                    self.workshop_inspection(people)
                if "retest" in missing:
                    self.retest(people)
                if "tax_details" in missing:
                    self.tax_details(people)
                if "round6_details" in missing:
                    self.round6_details(people)
                if "round7_details" in missing:
                    self.round7_details(people)
                if "round8_details" in missing:
                    self.round8_details(people)
        except CommandError:
            raise
        except Exception as error:  # a clash with data already typed in on this PC
            raise CommandError(
                f"The demo data could not be added, nothing was saved: {error}"
            ) from error
        self.report(secret, missing)

    @staticmethod
    def loaded(part: str) -> bool:
        if part == "workshop_inspection":
            from apps.inventory.models import InspectionPlan

            return InspectionPlan.objects.filter(item__code="SH-600", is_active=True).exists()
        if part == "tax_details":
            return Division.objects.filter(code="IM").exclude(tax_invoice_code="").exists()
        if part == "round6_details":
            from apps.masters.models import Material

            return Material.objects.filter(code=DEMO_MASTERBATCH["code"]).exists() and not (
                Customer.objects.filter(name=DEMO_UNILEVER, tin="").exists()
            )
        if part == "round7_details":
            from apps.masters.models import Material

            linked = Material.objects.filter(code__in=[m for m, _ in DEMO_STOCK_ITEMS])
            return linked.exists() and not linked.filter(stock_item=None).exists()
        if part == "round8_details":
            from apps.sales.models import SalesAccount

            return not SalesAccount.objects.filter(
                division__code__in=["WS", "IM"], tax_code__isnull=True
            ).exists()
        if part == "workshop_operators":
            from apps.payroll.models import Employee

            return Employee.objects.filter(number=WORKSHOP_OPERATORS[0][0]).exists()
        first = next(key for key, _, _, p in PEOPLE if p == part)
        return User.objects.filter(email=f"{first}@{DEMO_DOMAIN}").exists()

    # --- People ---------------------------------------------------------------------------

    def people(self, secret: str, parts: list[str]) -> dict:
        people = {}
        for key, name, role, part in PEOPLE:
            email = f"{key}@{DEMO_DOMAIN}"
            if part not in parts:
                people[key] = User.objects.filter(email=email).first()
                continue
            user = User.objects.create_user(email, name, PASSWORD, all_divisions=True)
            UserRole.objects.create(user=user, role=Role.objects.get(code=role), reason="Demo data")
            user.two_factor_required = True
            user.totp_secret_encrypted = crypto.encrypt(secret)
            user.totp_confirmed_at = timezone.now()
            user.save()
            people[key] = User.objects.get(pk=user.pk)
        return people

    @staticmethod
    def bank_rights(p: dict, parts: list[str]) -> None:
        """Owner's answer D, Round 5: changing bank details is given person by person and
        confirmed by the Director. The demo Accountants have it, as the Admin would give it."""
        director = p.get("director")
        if director is None:
            return
        for key, _, role, part in PEOPLE:
            user = p.get(key)
            if part not in parts or user is None or role != "accountant":
                continue
            AccessOverride.objects.create(
                user=user,
                action="change_bank_details",
                effect=AccessOverride.Effect.GRANT,
                reason="Demo data: the Accountant enters and checks bank details",
                is_sensitive=True,
                created_by=director,
                confirmed_by=director,
                confirmed_at=timezone.now(),
            )

    def existing(self) -> None:
        """The bank account and suppliers of the vouchers part, loaded earlier."""
        self.bank = CompanyAccount.objects.get(code="COM-CUR")
        self.payees = {
            key: Supplier.objects.get(name=name)
            for key, name in (
                ("steel", "Lanka Steel Traders"),
                ("resin", "Polymer Resins Lanka (Pvt) Ltd"),
            )
        }

    # --- Accounts, taxes, suppliers ---------------------------------------------------------

    def setup(self, p: dict) -> None:
        accountant = p["accountant"]
        start = date(timezone.localdate().year - 1, 1, 1)
        for code, rate in (("VAT", "18"), ("SSCL", "2.5"), ("SSCL-M", "2.125"), ("SSCL-R", "1.25")):
            component = TaxComponent.objects.get(code=code)
            if not component.rates.exists():
                taxes.add_rate(accountant, component, effective_from=start, rate=rate)

        ledger = chart.create_account(
            accountant,
            name="Commercial Bank - current account",
            account_type="bank",
            detail_type=DetailType.objects.get(name="Current account"),
            number="1031",
        )
        self.bank = banking.create_account(
            accountant,
            code="com-cur",
            kind="current",
            name="Commercial Bank current",
            bank_name="Commercial Bank of Ceylon",
            branch="Ja-Ela",
            account_number="1000234567",
            ledger_account=ledger.pk,
        )
        banking.add_cheque_book(accountant, self.bank, first=100001, last=100100)
        for code in ("WS", "IM", "HO"):
            banking.set_division_default(accountant, Division.objects.get(code=code), self.bank)

        clerk = p["clerk"]
        rows = [
            ("steel", "Lanka Steel Traders", "supplier", "Commercial Bank", "8001234567"),
            ("resin", "Polymer Resins Lanka (Pvt) Ltd", "supplier", "Sampath Bank", "001234567890"),
            ("oxygen", "Ceylon Oxygen Ltd", "supplier", "Hatton National Bank", "009011223344"),
            ("ceb", "Ceylon Electricity Board", "utility", None, None),
            ("dialog", "Dialog Axiata PLC", "utility", None, None),
        ]
        self.payees = {}
        for key, name, category, bank, number in rows:
            values = {"name": name, "category": category}
            if category == "supplier":
                # Made-up addresses (example.com never receives mail), so the PO email form
                # fills in "To" as it will for real suppliers (testing T27, 21 Nov 2026).
                values["email"] = f"orders@{key}.example.com"
            payee = suppliers.create_supplier(clerk, values)
            if bank:
                suppliers.add_bank_account(
                    accountant,
                    payee,
                    {"bank_name": bank, "account_name": name, "account_number": number},
                )
                suppliers.acknowledge_bank_change(accountant, payee)
            self.payees[key] = payee

    # --- Vouchers -----------------------------------------------------------------------------

    def voucher(self, p, division, type_code, payee, lines, attach=True, description=""):
        clerk = p["clerk"]
        voucher = services.save(
            clerk,
            None,
            voucher_type=VoucherType.objects.get(code=type_code),
            division=Division.objects.get(code=division),
            payee=self.payees[payee],
            description=description,
            lines=lines,
        )
        if attach:
            services.add_attachment(
                clerk,
                voucher,
                invoice_pdf(
                    f"Invoice {lines[0].invoice_no}",
                    [self.payees[payee].name, f"Amount: LKR {lines[0].amount}"],
                ),
            )
        return voucher

    def code(self, accountant, voucher, account, division=None, splits=()):
        voucher = services.code_lines(
            accountant,
            voucher,
            [
                CodingInput(
                    line_no=line.line_no,
                    account=Account.objects.get(number=account),
                    division=None if splits else Division.objects.get(code=division),
                    tax_code=line.tax_code,
                    tax_amount=line.tax_amount,
                    splits=list(splits),
                )
                for line in voucher.lines.all()
            ],
        )
        return voucher

    def vouchers(self, p: dict) -> None:
        clerk, accountant, director, cashier = (
            p["clerk"],
            p["accountant"],
            p["director"],
            p["cashier"],
        )
        vat = TaxCode.objects.get(code="VAT")
        today = timezone.localdate()

        def line(amount, invoice, days_ago, text, tax_code=None):
            return LineInput(amount, invoice, today - timedelta(days=days_ago), text, tax_code)

        def division(code):
            return Division.objects.get(code=code)

        # 1. A draft, not yet submitted.
        self.voucher(p, "WS", "CHQ", "steel", [line("125000.00", "LST-4471", 2, "MS plates 10 mm")])

        # 2. Waiting for the Accountant: a shared electricity bill (to split by division).
        v = self.voucher(
            p, "HO", "ONL", "ceb", [line("48750.00", "CEB-OCT-118", 3, "October electricity")]
        )
        services.submit(clerk, v)

        # 3. Waiting for the Accountant: resin with VAT.
        v = self.voucher(
            p, "IM", "CHQ", "resin", [line("290000.00", "PRL-2210", 4, "PP resin 2 t", vat)]
        )
        services.submit(clerk, v)

        # 4. Returned to the Clerk by the Accountant.
        v = self.voucher(
            p, "HO", "ONL", "dialog", [line("12990.00", "DLG-10-77", 5, "Internet, October")]
        )
        services.submit(clerk, v)
        services.send_back(
            accountant, v, "Please attach the bill page that shows the account number."
        )

        # 5. Waiting for the Director (coded and approved by the Accountant).
        v = self.voucher(
            p, "WS", "CHQ", "oxygen", [line("18400.00", "COX-5521", 6, "Oxygen and acetylene")]
        )
        services.submit(clerk, v)
        v = self.code(accountant, v, "5050", "WS")
        services.approve(accountant, v, "Coded to factory overheads")

        # 6. Approved, not yet paid: electricity split across the divisions.
        v = self.voucher(
            p, "HO", "ONL", "ceb", [line("61200.00", "CEB-SEP-097", 30, "September electricity")]
        )
        services.submit(clerk, v)
        v = self.code(
            accountant,
            v,
            "6100",
            splits=[
                SplitInput(division("WS"), percent="45"),
                SplitInput(division("IM"), percent="45"),
                SplitInput(division("HO"), percent="10"),
            ],
        )
        services.approve(accountant, v, "Split by sub-meter readings")
        services.approve(director, v)

        # 7. Part-paid by cheque.
        v = self.voucher(
            p, "IM", "CHQ", "resin", [line("150000.00", "PRL-2156", 20, "PP resin 1 t")]
        )
        services.submit(clerk, v)
        v = self.code(accountant, v, "5010", "IM")
        services.approve(accountant, v)
        services.approve(director, v)
        payments.record(
            cashier,
            v,
            account=self.bank,
            method="cheque",
            amount="50000.00",
            payment_date=today,
            notes="First instalment",
        )

        # 8. Paid in full by bank transfer.
        v = self.voucher(
            p, "WS", "ONL", "steel", [line("86500.00", "LST-4402", 25, "Round bars EN8")]
        )
        services.submit(clerk, v)
        v = self.code(accountant, v, "5010", "WS")
        services.approve(accountant, v)
        services.approve(director, v)
        payments.record(
            cashier,
            v,
            account=self.bank,
            method="transfer",
            amount=Decimal("86500.00"),
            payment_date=today,
            reference="CEFT 778812",
        )

    # --- Sales (Phase 1.5) ---------------------------------------------------------------------

    def sales(self, p: dict) -> None:
        accountant, director, cashier = p["accountant"], p["director"], p["cashier"]
        executive = p["sales"]
        today = timezone.localdate()

        # Rates the Accountant keeps (Sales -> Costing rates), in force from today.
        en8 = costing_rates.create_material(
            accountant,
            {
                "code": "EN8",
                "name": "EN8 steel bar",
                "kind": "metal",
                "form": "round_bar",
                "density": "7.850",
            },
        )
        costing_rates.add_material_rate(accountant, en8, effective_from=today, rate="450")
        pp = costing_rates.create_material(
            accountant, {"code": "PP-H", "name": "Polypropylene homopolymer", "kind": "resin"}
        )
        costing_rates.add_material_rate(accountant, pp, effective_from=today, rate="520")
        for code, overhead, margin, setup in (
            ("WS", "15", "20", "1500"),
            ("IM", "12", "18", "2500"),
        ):
            costing_rates.add_costing_rate(
                accountant,
                Division.objects.get(code=code),
                effective_from=today,
                overhead_pct=overhead,
                margin_pct=margin,
                setup_rate=setup,
            )
        for code, section, name, rate in (
            ("C-LAT-01", "C-LAT", "CNC lathe 1", "3000"),
            ("IMM-01", "IM-MLD", "Haitian 250", "4200"),
        ):
            machine = masters.create_machine(
                code=code, section=Section.objects.get(code=section), name=name
            )
            masters.add_rate(machine, effective_from=today, rate=rate)

        # Customers (Sales -> Customers).
        def customer(name, address, contact, days=30):
            c = customers.create_customer(executive, {"name": name, "delivery_address": address})
            if days != 30:  # credit terms are the Accountant's (owner, 3 Nov 2026)
                c = customers.set_credit_terms(
                    accountant,
                    c,
                    credit_limit=None,
                    payment_terms_days=days,
                    reason="Terms agreed with the customer",
                )
            customers.add_contact(executive, c, {"name": contact})
            return c

        unilever = customer("Unilever Sri Lanka Ltd", "Grandpass, Colombo 14", "Nimali Perera")
        rhino = customer("Rhino Roofing Products Ltd", "Wattala", "Sunil Gamage", days=45)
        tea = customer("Lanka Tea Machinery (Pvt) Ltd", "Kandy Road, Kadawatha", "Ajith Kumara")

        # Testing T9 (20 Nov 2026): local sales carry VAT and SSCL, not "No tax"; round 8:
        # at the rate for goods SML makes.
        vat_sscl = TaxCode.objects.get(code=MADE_GOODS_TAX_CODE)

        def quote(customer, division, lines, **values):
            for row in lines:
                if row.tax_code is None:
                    row.tax_code = vat_sscl
            return quotations.save(
                executive,
                None,
                customer=customer,
                division=Division.objects.get(code=division),
                lines=lines,
                **values,
            )

        def approved(*args, **values):
            q = quote(*args, **values)
            workflow.submit(executive, q)
            return workflow.approve(director, q, "Prices checked")

        # 1. A draft quotation, not yet sent for approval.
        quote(
            tea,
            "WS",
            [
                QuoteLine(
                    description="Drive shaft, EN8, 40 dia x 600", quantity="50", unit_price="4800"
                )
            ],
        )

        # 2. Waiting for the Director.
        q = quote(
            rhino,
            "IM",
            [
                QuoteLine(
                    description="Roof sheet clip, PP, grey", quantity="100000", unit_price="3.10"
                )
            ],
        )
        workflow.submit(executive, q, "Repeat customer, same price as last year")

        # 3. Approved and sent; it expires within the week.
        q = approved(
            unilever,
            "IM",
            [
                QuoteLine(
                    description="Bottle cap 28 mm, PP, white", quantity="20000", unit_price="2.60"
                )
            ],
            valid_until=today + timedelta(days=5),
        )
        workflow.mark_sent(executive, q)

        # 4. Won: a sales order with three monthly call-offs and an advance received.
        q = approved(
            unilever,
            "IM",
            [
                QuoteLine(
                    description="Cap 38 mm, PP, white",
                    quantity="60000",
                    unit_price="2.35",
                    breaks=[BreakInput("50000", "2.10")],
                )
            ],
        )
        q = workflow.mark_sent(executive, q)
        q = workflow.record_outcome(executive, q, accepted=True, reason="price")
        order = orders.from_quotation(executive, q)
        line = order.lines.get()
        orders.save(
            executive,
            order,
            customer_po="UL/PO/7781",
            po_date=today,
            lines=[
                OrderLine(
                    quantity="60000",
                    quotation_line=line.quotation_line,
                    schedule=[Delivery(today + timedelta(days=d), "20000") for d in (14, 44, 74)],
                )
            ],
        )
        order = orders.confirm(executive, order)
        advance = advances.record(
            cashier,
            customer=unilever,
            account=self.bank,
            method="transfer",
            amount="50000.00",
            receipt_date=today,
            reference="CEFT 901122",
            sales_order=order,
        )
        advances.approve(accountant, advance)

        # 5. Lost on price.
        q = approved(
            tea, "WS", [QuoteLine(description="Gear blank, EN8", quantity="20", unit_price="12500")]
        )
        q = workflow.mark_sent(executive, q)
        workflow.record_outcome(
            executive, q, accepted=False, reason="price", note="A competitor quoted 9,800 each"
        )

    # --- Purchasing, stores and QC (Phase 1.6) -------------------------------------------------

    def purchasing(self, p: dict) -> None:
        buyer, stores, qc = p["purchasing"], p["stores"], p["qc"]
        clerk, accountant, director = p["clerk"], p["accountant"], p["director"]
        today = timezone.localdate()
        ws, im = Division.objects.get(code="WS"), Division.objects.get(code="IM")

        # A tools supplier, with its bank details checked by the Accountant.
        tools = suppliers.create_supplier(
            clerk,
            {
                "name": "Precision Tools Lanka (Pvt) Ltd",
                "category": "supplier",
                "payment_terms_days": 30,
                "email": "orders@tools.example.com",
            },
        )
        suppliers.add_bank_account(
            accountant,
            tools,
            {
                "bank_name": "Seylan Bank",
                "account_name": "Precision Tools Lanka (Pvt) Ltd",
                "account_number": "0450123456789",
            },
        )
        suppliers.acknowledge_bank_change(accountant, tools)
        resin_supplier, steel = self.payees["resin"], self.payees["steel"]

        # Items (Purchasing and stores -> Items).
        resin = items.create_item(
            buyer,
            {
                "code": "PP-H-25",
                "name": "PP homopolymer, natural (25 kg bags)",
                "category": "raw_material",
                "unit": "kg",
                "package_type": "bag",
                "package_tare": "0.1",
                "division": "IM",
            },
        )
        bar = items.create_item(
            buyer,
            {
                "code": "EN8-40",
                "name": "EN8 round bar, 40 mm",
                "category": "raw_material",
                "unit": "kg",
                "package_type": "bar",
                "standard_kg_per_m": "9.865",
                "division": "WS",
            },
        )
        insert = items.create_item(
            buyer,
            {
                "code": "M8-INSERT",
                "name": "M8 brass threaded insert",
                "category": "bought_out",
                "unit": "pcs",
                "division": "IM",
            },
        )
        cutter = items.create_item(
            buyer,
            {
                "code": "CNMG-120408",
                "name": "Carbide turning insert CNMG 120408",
                "category": "consumable",
                "unit": "pcs",
                "inspection_required": False,
                "division": "WS",
            },
        )

        # What QC checks on the resin (Purchasing and stores -> Inspection plans).
        inspections.save_plan(
            qc,
            None,
            {"name": "PP resin", "item": resin, "sampling": "fixed", "sample_value": "2"},
            [
                ParameterInput("Melt flow index", "number", "10", "14", "g/10 min", critical=True),
                ParameterInput("Bag condition", "pass_fail"),
            ],
        )

        def po(supplier, division, item, quantity, price, days, *, submit=True, approve=True):
            order = purchase_orders.create(
                buyer,
                supplier=supplier,
                division=division,
                delivery_date=today + timedelta(days=days),
                lines=[POLine(item, quantity, price)],
            )
            if submit:
                purchase_orders.submit(buyer, order)
            if submit and approve:
                order = purchase_orders.approve(director, order, "Price as agreed")
            return order

        def bags(count):
            return [
                PackageInput(supplier_lot=f"LOT-{n // 10 + 1:02d}", gross_weight="25.1")
                for n in range(count)
            ]

        def scan(grn):
            return invoice_pdf(f"Invoice {grn}", ["Demo supplier invoice"])

        # 1. A draft PO, not yet sent to the Director.
        po(steel, ws, bar, "500", "455", 10, submit=False)

        # 2. A PO waiting for the Director.
        po(tools, ws, cutter, "20", "1850", 7, approve=False)

        # 3. An approved PO for 1,000 kg of resin. 10 bags (250 kg) have arrived and wait for
        #    QC; the other 750 kg are still to come.
        order = po(resin_supplier, im, resin, "1000", "420", 3)
        grn = receipts.create(
            stores, order, delivery_note_no="PRL-DN-5531", vehicle_no="WP LH-4471"
        )
        receipts.set_packages(stores, grn, 1, bags(10))
        receipts.confirm(stores, grn)

        # 4. Resin received, accepted by QC and invoiced: the invoice matched and is ready to pay.
        order = po(resin_supplier, im, resin, "500", "420", 1)
        grn = receipts.create(stores, order, delivery_note_no="PRL-DN-5502")
        receipts.set_packages(stores, grn, 1, bags(20))
        line = receipts.confirm(stores, grn).lines.get()
        inspection = inspections.start(qc, line)
        inspections.save(
            qc,
            inspection,
            results=[ResultInput(1, value="12.1"), ResultInput(2, passed=True)],
        )
        inspections.decide(qc, inspection, IncomingInspection.Decision.ACCEPTED)
        made = invoices.create(
            clerk,
            supplier=resin_supplier,
            division=im,
            invoice_no="PRL-2301",
            lines=[InvoiceLine(line.pk, "500", "420")],
        )
        made = invoices.save(
            clerk,
            made,
            stated_total="210000.00",
            lines=[InvoiceLine(line.pk, "500", "420")],
        )
        invoices.add_attachment(clerk, made, scan("PRL-2301"))
        invoices.match(clerk, made)

        # 5. Inserts: QC rejected 200 of 5,000 (to go back to the supplier), and the invoice
        #    came at 13.00 instead of the PO's 12.50, so it is held for the Accountant.
        order = po(tools, im, insert, "5000", "12.50", 2)
        grn = receipts.create(stores, order, delivery_note_no="PTL-DN-0918")
        line = receipts.confirm(stores, grn).lines.get()
        inspection = inspections.start(qc, line)
        inspections.save(
            qc, inspection, results=[], accepted_quantity="4800", notes="200 with damaged threads"
        )
        inspections.decide(qc, inspection, IncomingInspection.Decision.ACCEPTED)
        made = invoices.create(
            clerk,
            supplier=tools,
            division=im,
            invoice_no="PTL-7702",
            lines=[InvoiceLine(line.pk, "4800", "13.00")],
        )
        made = invoices.save(
            clerk,
            made,
            stated_total="62400.00",
            lines=[InvoiceLine(line.pk, "4800", "13.00")],
        )
        invoices.add_attachment(clerk, made, scan("PTL-7702"))
        invoices.match(clerk, made)

    # --- Production (P3-01 to P3-10) ----------------------------------------------------------

    def production(self, p: dict) -> None:
        from apps.inventory import opening
        from apps.masters import rosters
        from apps.masters.models import Shift
        from apps.payroll import employees
        from apps.production import boms, moulds, plan, rates
        from apps.production import orders as production_orders
        from apps.sales.models import SalesOrder

        hr, planner, supervisor = p["hr"], p["planner"], p["supervisor"]
        manager, buyer = p["productionmanager"], p["purchasing"]
        accountant, director = p["accountant"], p["director"]
        today = timezone.localdate()
        im = Division.objects.get(code="IM")
        section = Section.objects.get(code="IM-MLD")

        # The moulding section, its supervisor, two presses with hourly rates.
        masters.update_section(section, {"supervisors": [supervisor.pk]}, reason="Demo data")
        presses = [
            masters.create_machine(
                code=code,
                section=section,
                name=name,
                clamping_force_t=Decimal(force),
                reason="Demo data",
            )
            for code, name, force in (
                ("IMM-250", "Haitian MA2500 250 t", "250"),
                ("IMM-150", "Haitian MA1600 160 t", "160"),
            )
        ]
        for machine, rate in zip(presses, ("2800", "2200"), strict=True):
            masters.add_rate(
                machine,
                effective_from=today,
                rate=Decimal(rate),
                reason="Demo data",
                user=accountant,
            )

        # Moulding staff on a day roster (crew A works the General shift).
        for number, name in (
            ("E101", "Ruwan Kumara"),
            ("E102", "Saman Priyantha"),
            ("E103", "Malini Rathnayake"),
            ("E104", "Kasun Jayalath"),
        ):
            employees.create(
                hr,
                {
                    "number": number,
                    "full_name": name,
                    "nic": f"1990{number[1:]}45678",
                    "division": "IM",
                    "section": "IM-MLD",
                    "employment_type": "permanent",
                    "join_date": "2024-01-15",
                    "date_of_birth": "1990-05-01",
                },
            )
        pattern = rosters.create_pattern(
            name="Moulding days", days=[Shift.objects.get(code="G").pk], reason="Demo data"
        )
        crew = rosters.create_crew(division=im, code="A", name="Crew A", reason="Demo data")
        rosters.create_assignment(
            pattern=pattern, division=im, start_date=today, crews=[(crew, 0)], reason="Demo data"
        )

        # The cap, its masterbatch and bags; masterbatch and bags in stock (opening stock).
        for values in (
            {"code": "CAP-38", "name": "Cap 38 mm, PP, white", "category": "finished"},
            {"code": "MB-WHT", "name": "White masterbatch", "category": "raw_material"},
            {"code": "BAG-1K", "name": "Polybag for 1,000 caps", "category": "packing"},
        ):
            unit = "kg" if values["category"] == "raw_material" else "pcs"
            items.create_item(
                buyer,
                values | {"unit": unit, "division": "IM", "inspection_required": False},
            )
        sheet = Workbook()
        rows = sheet.active
        rows.title = opening.SHEET
        rows.append(opening.COLUMNS)
        rows.append(["MB-WHT", "IM-MAIN", 50, 1500, "MB-0911"])
        rows.append(["BAG-1K", "IM-MAIN", 500, 25, ""])
        content = io.BytesIO()
        sheet.save(content)
        count, _ = opening.load(
            accountant, None, content=content.getvalue(), count_date=today, notes="Demo data"
        )
        opening.submit(accountant, count)
        opening.approve(director, count)

        # The mould, the approved moulding BOM, and the cost rates.
        moulds.create(
            planner,
            {
                "code": "MD-C38",
                "name": "Cap 38 mm, 8 cavities",
                "parts": "CAP-38 x 8",
                "cycle_time_s": "12",
                "shot_weight_g": "44",
                "runner_weight_g": "4",
                "tonnage_t": "120",
                "pm_interval_shots": "500000",
                "machines": "IMM-250, IMM-150",
            },
        )
        bom = boms.create(
            planner,
            {
                "item": "CAP-38",
                "kind": "moulding",
                "mould": "MD-C38",
                "base_quantity": "1000",
                "reject_pct": "3",
                "outputs": [{"item": "CAP-38", "cavities": 8, "part_weight_g": "5"}],
                "lines": [
                    {"line_type": "raw", "component": "PP-H-25"},
                    {"line_type": "masterbatch", "component": "MB-WHT", "pct_of_resin": "2"},
                    {"line_type": "packing", "component": "BAG-1K", "quantity": "1"},
                ],
            },
        )
        boms.submit(planner, bom)
        boms.decide(manager, bom, "approve")
        for values in (
            {"kind": "labour", "section": "IM-MLD", "rate": "450", "reason": "Demo data"},
            {"kind": "overhead", "section": "IM-MLD", "rate": "300", "reason": "Demo data"},
            {
                "kind": "mould",
                "mould": "MD-C38",
                "mould_cost": "1500000",
                "life_shots": "1000000",
                "reason": "Demo data",
            },
        ):
            rates.add(accountant, values)

        # Orders: the first call-off of the won Unilever order, released; one for stock.
        line = SalesOrder.objects.get(customer_po="UL/PO/7781").lines.get()
        released = production_orders.create(
            planner,
            {"item": "CAP-38", "quantity": "20000", "purpose": "sales", "sales_line": line.pk},
        )
        production_orders.release(planner, released)
        production_orders.create(
            planner,
            {
                "item": "CAP-38",
                "quantity": "10000",
                "due_date": (today + timedelta(days=30)).isoformat(),
                "notes": "Stock for the next call-off",
            },
        )

        # The plan for today and the next six days: the order on the 250 t press for the General
        # shift, so "Planned for this shift" still shows on later testing days (owner's testing,
        # T5).
        for offset in range(DEMO_PLAN_DAYS):
            day = today + timedelta(days=offset)
            plan.add(
                planner,
                {"day": day.isoformat(), "shift": "G", "machine": "IMM-250", "order": released.pk},
            )

    # --- Machining (P3-22 preparation) ----------------------------------------------------------

    def workshop_operators(self, p: dict) -> None:
        """Owner's answer to Q3 (12 Nov 2026): operators for the workshop sections."""
        from apps.payroll import employees

        for number, name, section in WORKSHOP_OPERATORS:
            employees.create(
                p["hr"],
                {
                    "number": number,
                    "full_name": name,
                    "nic": f"1991{number[1:]}45678",
                    "division": "WS",
                    "section": section,
                    "employment_type": "permanent",
                    "join_date": "2024-03-01",
                    "date_of_birth": "1991-07-01",
                },
            )

    def workshop_inspection(self, p: dict) -> None:
        """Owner's testing (W10, 12 Nov 2026): the drive shaft's inspection plan, so QC's
        inspection of the SH-600 job shows its check without anyone typing it in."""
        from apps.inventory.models import Item

        inspections.save_plan(
            p["qc"],
            None,
            {
                "name": "Drive shaft SH-600",
                "item": Item.objects.get(code="SH-600"),
                "sampling": "all",
            },
            [ParameterInput("Diameter", "number", "44.95", "45.05", "mm", critical=True)],
        )

    def machining(self, p: dict) -> None:
        from apps.inventory import opening
        from apps.inventory.models import StockMovement, Store
        from apps.masters.models import Customer, Machine, Material
        from apps.production import boms, jobs, rates, routings
        from apps.sales import costing as quotation_costing
        from apps.sales.costing import CostingInput, OperationInput

        planner, manager, buyer = p["planner"], p["productionmanager"], p["purchasing"]
        accountant, director, executive = p["accountant"], p["director"], p["sales"]
        supervisor, stores = p["wssupervisor"], p["stores"]
        today = timezone.localdate()

        # The Workshop supervisor's sections, and a bandsaw with its hourly rate.
        for code in ("M-BSW", "C-LAT"):
            masters.update_section(
                Section.objects.get(code=code), {"supervisors": [supervisor.pk]}, reason="Demo data"
            )
        saw = masters.create_machine(
            code="M-BSW-01",
            section=Section.objects.get(code="M-BSW"),
            name="Bandsaw 1",
            reason="Demo data",
        )
        masters.add_rate(
            saw, effective_from=today, rate=Decimal("1200"), reason="Demo data", user=accountant
        )

        # The drive shaft and its bar; 300 kg of bar in stock (opening stock).
        items.create_item(
            buyer,
            {
                "code": "SH-600",
                "name": "Drive shaft, EN8, 45 dia x 600",
                "category": "finished",
                "unit": "pcs",
                "division": "WS",
                "inspection_required": False,
            },
        )
        items.create_item(
            buyer,
            {
                "code": "EN8-45",
                "name": "EN8 round bar, 45 mm",
                "category": "raw_material",
                "unit": "kg",
                "division": "WS",
                "inspection_required": False,
            },
        )
        sheet = Workbook()
        rows = sheet.active
        rows.title = opening.SHEET
        rows.append(opening.COLUMNS)
        rows.append(["EN8-45", "WS-MAIN", 300, 480, "H-0912"])
        content = io.BytesIO()
        sheet.save(content)
        count, _ = opening.load(
            accountant, None, content=content.getvalue(), count_date=today, notes="Demo data"
        )
        opening.submit(accountant, count)
        opening.approve(director, count)

        # The approved routing and BOM, and the sections' cost rates.
        routing = routings.create(
            planner,
            {
                "item": "SH-600",
                "drawing_revision": "A",
                "operations": [
                    {
                        "seq": 10,
                        "name": "Cut to length",
                        "machine": "M-BSW-01",
                        "setup_min": "10",
                        "run_min": "2",
                    },
                    {
                        "seq": 20,
                        "name": "Turn and face",
                        "machine": "C-LAT-01",
                        "setup_min": "30",
                        "run_min": "12",
                    },
                ],
            },
        )
        routings.submit(planner, routing)
        routings.decide(manager, routing, "approve")
        bom = boms.create(
            planner,
            {
                "item": "SH-600",
                "kind": "machining",
                "lines": [
                    {
                        "seq": 10,
                        "line_type": "raw",
                        "component": "EN8-45",
                        "quantity": "7.6",
                        "scrap_pct": "5",
                        "operation_seq": 10,
                    }
                ],
            },
        )
        boms.submit(planner, bom)
        boms.decide(manager, bom, "approve")
        for section, labour, overhead in (("M-BSW", "350", "250"), ("C-LAT", "500", "900")):
            for kind, rate in (("labour", labour), ("overhead", overhead)):
                rates.add(
                    accountant,
                    {"kind": kind, "section": section, "rate": rate, "reason": "Demo data"},
                )

        # Won: 30 shafts for Lanka Tea Machinery, costed, and the sales order confirmed.
        tea = Customer.objects.get(name="Lanka Tea Machinery (Pvt) Ltd")
        q = quotations.save(
            executive,
            None,
            customer=tea,
            division=Division.objects.get(code="WS"),
            lines=[
                QuoteLine(
                    description="Drive shaft SH-600, EN8, 45 dia x 600",
                    quantity="30",
                    unit_price="9500",
                    # Retest round 9: local sales carry VAT and SSCL (testing T9), not no tax.
                    tax_code=TaxCode.objects.get(code=MADE_GOODS_TAX_CODE),
                )
            ],
        )
        quotation_costing.save(
            executive,
            q,
            1,
            CostingInput(
                material=Material.objects.get(code="EN8"),
                weight_kg="7.6",
                setup_hours="1",
                overhead_pct="15",
                margin_pct="20",
                operations=[
                    OperationInput(machine=saw, minutes="2", description="Cut"),
                    OperationInput(
                        machine=Machine.objects.get(code="C-LAT-01"),
                        minutes="12",
                        description="Turn",
                    ),
                ],
            ),
        )
        workflow.submit(executive, q)
        q = workflow.approve(director, q, "Prices checked")
        q = workflow.mark_sent(executive, q)
        q = workflow.record_outcome(executive, q, accepted=True, reason="price")
        order = orders.from_quotation(executive, q)
        line = order.lines.get()
        orders.save(
            executive,
            order,
            customer_po="LTM/PO/3310",
            po_date=today,
            lines=[
                OrderLine(
                    quantity="30",
                    quotation_line=line.quotation_line,
                    schedule=[Delivery(today + timedelta(days=10), "30")],
                )
            ],
        )
        order = orders.confirm(executive, order)

        # The released job, with its bar issued for the first 10 shafts (the opening lot).
        bar_lot = (
            StockMovement.objects.filter(item__code="EN8-45", kind="opening")
            .values_list("lot_no", flat=True)
            .first()
        )
        job = jobs.create(
            planner,
            {
                "purpose": "sales",
                "sales_line": order.lines.get().pk,
                "item": "SH-600",
                "quantity": "30",
                "due_date": (today + timedelta(days=9)).isoformat(),
            },
        )
        job = jobs.release(planner, job)
        jobs.issue(
            stores,
            job,
            {
                "store": Store.objects.get(code="WS-MAIN").pk,
                "lines": [{"item": "EN8-45", "quantity": "80", "lot_no": bar_lot}],
            },
        )

    # --- The instructions ----------------------------------------------------------------------

    def retest(self, p: dict) -> None:
        """For the owner's retest (testing 6.1, 6.2, 7.8 and T9): the second Sales Executive's
        own quotation, with VAT and SSCL, waiting for the Director."""
        unilever = Customer.objects.filter(name="Unilever Sri Lanka Ltd").first()
        if unilever is None:
            return
        q = quotations.save(
            p["sales2"],
            None,
            customer=unilever,
            division=Division.objects.get(code="IM"),
            lines=[
                QuoteLine(
                    description="Closure 24 mm, PP, blue",
                    quantity="30000",
                    unit_price="1.95",
                    tax_code=TaxCode.objects.get(code=MADE_GOODS_TAX_CODE),
                )
            ],
        )
        workflow.submit(p["sales2"], q, "New colour for the same customer")

    def tax_details(self, p: dict) -> None:
        """Fill in blank tax details (owner's retest, Round 5): suppliers' VAT numbers, the
        company's TIN and VAT number, and each production division's tax invoice code."""
        for name, vat_no in DEMO_SUPPLIER_VAT:
            supplier = Supplier.objects.filter(name=name, vat_no="").first()
            if supplier is not None:
                suppliers.update_supplier(
                    p["clerk"], supplier, {"vat_no": vat_no}, reason="Demo tax details"
                )
        company = Company.objects.get(pk=1)
        blanks = {k: v for k, v in DEMO_COMPANY_TAX.items() if not getattr(company, k)}
        if blanks:
            organisation.update_company(blanks, reason="Demo tax details")
        for code, invoice_code in DEMO_INVOICE_CODES.items():
            division = Division.objects.filter(code=code, tax_invoice_code="").first()
            taken = Division.objects.filter(tax_invoice_code=invoice_code).exists()
            if division is not None and not taken:
                organisation.update_division(
                    division, {"tax_invoice_code": invoice_code}, reason="Demo tax details"
                )

    def round6_details(self, p: dict) -> None:
        """Owner's retest, Round 6: the white masterbatch for quotation costing, priced from
        today, and Unilever's TIN (a VAT-registered customer; the others show the no-TIN
        warning). Only what is missing is added: anything typed in on this PC is kept."""
        from apps.masters.models import Material

        accountant = p["accountant"]
        if not Material.objects.filter(code=DEMO_MASTERBATCH["code"]).exists():
            mb = costing_rates.create_material(accountant, DEMO_MASTERBATCH)
            costing_rates.add_material_rate(
                accountant,
                mb,
                effective_from=timezone.localdate(),
                rate=DEMO_MASTERBATCH_RATE,
                reason="Demo data",
            )
        Customer.objects.filter(name=DEMO_UNILEVER, tin="").update(**DEMO_UNILEVER_TAX)

    def round8_details(self, p: dict) -> None:
        """Owner's retest, Round 8: the production divisions' new quotation lines start with
        the made-goods tax code (SSCL 2.125%), where no default is set yet."""
        from apps.sales import invoices
        from apps.sales.models import SalesAccount

        code = TaxCode.objects.filter(code=MADE_GOODS_TAX_CODE, is_active=True).first()
        if code is None:
            return
        for row in SalesAccount.objects.filter(
            division__code__in=["WS", "IM"], tax_code__isnull=True
        ).select_related("division", "account", "tooling_account"):
            invoices.set_sales_account(
                p["accountant"], row.division, row.account, row.tooling_account, tax_code=code
            )

    def round7_details(self, p: dict) -> None:
        """Owner's retest, Round 7: each costing material names the stock item it is bought
        as (PP-H is bought as PP-H-25), where none is set yet."""
        from apps.inventory.models import Item
        from apps.masters.models import Material

        for material, item in DEMO_STOCK_ITEMS:
            stock = Item.objects.filter(code=item, unit=Item.Unit.KG).first()
            if stock is not None:
                Material.objects.filter(code=material, stock_item=None).update(stock_item=stock)

    def report(self, secret: str, parts: list[str]) -> None:
        uri = pyotp.TOTP(secret).provisioning_uri(
            name=f"demo@{DEMO_DOMAIN}", issuer_name="SML ERP demo"
        )
        out = self.stdout
        out.write("")
        out.write(self.style.SUCCESS("Demo data loaded: " + ", ".join(parts) + "."))
        out.write("")
        out.write(
            "Sign in at the ERP's address with any of these (password for all: " + PASSWORD + "):"
        )
        for key, name, role, _ in PEOPLE:
            title = Role.objects.get(code=role).name
            out.write(f"  {key + '@' + DEMO_DOMAIN:<28} {name:<22} {title}")
        out.write("")
        out.write("All of them use ONE authenticator entry. In Google or Microsoft Authenticator:")
        out.write("  + > Enter a setup key > Account: SML ERP demo > Key: " + secret)
        out.write("  (time based), or scan this QR code:")
        out.write("")
        buffer = io.StringIO()
        segno.make(uri, error="L").terminal(out=buffer, compact=True)
        out.write(buffer.getvalue())
