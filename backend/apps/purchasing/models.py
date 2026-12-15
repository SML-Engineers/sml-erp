"""Purchase orders (backlog P16-04, spec 5A.1).

Raised by the Purchasing Officer, approved by the Director, then sent to the supplier. Once it
leaves draft, the database refuses any change to what was ordered (supplier, prices,
quantities, terms, totals); only its status moves on and goods receipts (P16-06) record the
quantity received per line. A change after approval is a revision (Rev 1, 2, …) that goes
through approval again.
"""

from django.conf import settings
from django.db import models
from django.utils import timezone


def money(**extra):
    return models.DecimalField(max_digits=18, decimal_places=2, **extra)


def qty_field(**extra):
    return models.DecimalField(max_digits=18, decimal_places=3, **extra)


class PurchaseOrder(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        AWAITING_APPROVAL = "awaiting_approval", "Waiting for the Director"
        APPROVED = "approved", "Approved"
        PARTLY_RECEIVED = "partly_received", "Partly received"
        RECEIVED = "received", "Received"
        CLOSED = "closed", "Closed short"
        CANCELLED = "cancelled", "Cancelled"
        REVISED = "revised", "Replaced by a revision"

    class PayMode(models.TextChoices):
        ONLINE = "online", "Online"
        CHEQUE = "cheque", "Cheque"
        CASH = "cash", "Cash"

    number = models.CharField(max_length=30, db_index=True)
    revision = models.PositiveSmallIntegerField(default=0)
    parent = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="revisions"
    )
    supplier = models.ForeignKey(
        "masters.Supplier", on_delete=models.PROTECT, related_name="purchase_orders"
    )
    division = models.ForeignKey("core.Division", on_delete=models.PROTECT, related_name="+")
    po_date = models.DateField()
    delivery_date = models.DateField(null=True, blank=True)
    deliver_to = models.TextField(blank=True)
    pay_mode = models.CharField(max_length=10, choices=PayMode.choices, default=PayMode.ONLINE)
    payment_terms = models.CharField(max_length=100, blank=True)
    currency = models.ForeignKey("masters.Currency", on_delete=models.PROTECT, related_name="+")
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=6, default=1)
    rate_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)
    # Owner, 5 Dec 2026 (Accountant's answer A2): the printed and emailed PO leaves VAT off
    # unless this is unticked. The lines keep their tax codes either way.
    leave_vat_off = models.BooleanField("Leave VAT off this PO", default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    subtotal = money(default=0)
    tax_total = money(default=0)
    total_amount = money(default=0)
    total_lkr = money(default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)
    approved_at = models.DateTimeField(null=True, blank=True)
    end_reason = models.TextField(blank=True)  # why it was closed short or cancelled
    # Who cancelled it or closed it short, and when (testing T30, 21 Nov 2026); fixed once set.
    ended_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-po_date", "-number", "-revision"]
        constraints = [
            models.UniqueConstraint(fields=["number", "revision"], name="purchasing_po_revision")
        ]

    def __str__(self):
        return self.label

    @property
    def label(self) -> str:
        return self.number if self.revision == 0 else f"{self.number} Rev {self.revision}"


class PurchaseOrderLine(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    item = models.ForeignKey("inventory.Item", on_delete=models.PROTECT, related_name="+")
    description = models.CharField(max_length=300)
    unit = models.CharField(max_length=10)
    quantity = qty_field()
    unit_price = money()
    amount = money()
    tax_code = models.ForeignKey(
        "accounting.TaxCode", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    tax_amount = money(default=0)
    total = money()
    # Filled by goods receipts (P16-06); never typed.
    received_quantity = qty_field(default=0)

    class Meta:
        ordering = ["order", "line_no"]
        constraints = [
            models.UniqueConstraint(fields=["order", "line_no"], name="purchasing_line_no"),
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="purchasing_qty_pos"),
            models.CheckConstraint(
                condition=models.Q(received_quantity__gte=0), name="purchasing_received_pos"
            ),
        ]

    def __str__(self):
        return f"{self.order} line {self.line_no}"


class SupplierInvoice(models.Model):
    """A supplier's invoice for goods received on purchase orders (backlog P16-10, spec 5A.4),
    entered by Accounts with its scan and matched three ways: each line against the GRN line
    it bills (accepted and not yet invoiced) and the PO (price and tax). No tolerance (owner,
    31 Oct 2026): any difference holds the invoice until the Director approves the exception.
    Posting clears Goods received not invoiced into Accounts payable. A posted or cancelled
    invoice never changes (database guard)."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        HELD = "held", "Held: discrepancy"
        EXCEPTION_REQUESTED = "exception_requested", "Exception waiting for the Director"
        POSTED = "posted", "Matched and posted"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=30, unique=True)
    supplier = models.ForeignKey("masters.Supplier", on_delete=models.PROTECT, related_name="+")
    division = models.ForeignKey("core.Division", on_delete=models.PROTECT, related_name="+")
    invoice_no = models.CharField(max_length=50)  # the supplier's own number
    invoice_date = models.DateField()
    due_date = models.DateField()
    currency = models.ForeignKey("masters.Currency", on_delete=models.PROTECT, related_name="+")
    stated_total = money(null=True, blank=True)  # as printed on the invoice
    subtotal = money(default=0)
    tax_total = money(default=0)
    total_amount = money(default=0)
    total_lkr = money(default=0)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    discrepancies = models.JSONField(default=list, blank=True)
    notes = models.TextField(blank=True)
    exception_reason = models.TextField(blank=True)
    cancel_reason = models.TextField(blank=True)
    # Who cancelled it and when (owner, 16 Nov 2026); fixed once set (database trigger).
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    cancelled_at = models.DateTimeField(null=True, blank=True)
    journal_entry = models.ForeignKey(
        "accounting.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)
    posted_at = models.DateTimeField(null=True, blank=True)
    # The exchange rate on the invoice date, at which the liability is posted (IAS 21,
    # P16-19). Empty on invoices posted before then, which used the PO's rate.
    exchange_rate = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    rate_date = models.DateField(null=True, blank=True)
    # A bill open in QuickBooks at go-live (P2-28): only what was still open, no lines, no
    # entry of its own (the opening balances carry it). It is paid on a voucher as any other.
    opening = models.BooleanField(default=False)

    class Meta:
        ordering = ["-invoice_date", "-number"]

    def __str__(self):
        return f"{self.number} ({self.invoice_no})"


class SupplierInvoiceLine(models.Model):
    invoice = models.ForeignKey(SupplierInvoice, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    grn_line = models.ForeignKey(
        "inventory.GoodsReceiptLine", on_delete=models.PROTECT, related_name="invoice_lines"
    )
    item = models.ForeignKey("inventory.Item", on_delete=models.PROTECT, related_name="+")
    quantity = qty_field()
    unit_price = money()  # as on the invoice
    tax_code = models.ForeignKey(
        "accounting.TaxCode", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    amount = money(default=0)
    tax_amount = money(default=0)
    total = money(default=0)
    # The PO's price and tax code the line was matched against.
    po_unit_price = money(default=0)
    po_tax_code = models.ForeignKey(
        "accounting.TaxCode", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # The job or production order the cost belongs to (P3-13; spec 7.7), if any.
    job = models.ForeignKey(
        "production.JobOrder",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="invoice_lines",
    )
    production_order = models.ForeignKey(
        "production.ProductionOrder",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="invoice_lines",
    )

    class Meta:
        ordering = ["invoice", "line_no"]
        constraints = [
            models.UniqueConstraint(fields=["invoice", "line_no"], name="purchasing_si_line_no"),
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0), name="purchasing_si_line_quantity"
            ),
            models.CheckConstraint(
                condition=models.Q(job__isnull=True) | models.Q(production_order__isnull=True),
                name="purchasing_si_line_one_order",
            ),
        ]

    def __str__(self):
        return f"{self.invoice} line {self.line_no}"


class SupplierInvoiceAttachment(models.Model):
    """The scanned invoice (PDF, JPG or PNG)."""

    invoice = models.ForeignKey(
        SupplierInvoice, on_delete=models.PROTECT, related_name="attachments"
    )
    file = models.FileField(upload_to="supplier-invoices/%Y/%m/")
    file_name = models.CharField(max_length=200)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    uploaded_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return self.file_name


class AdvanceSetOff(models.Model):
    """A paid advance on a PO set off against the supplier's invoice (backlog P16-11a):
    Dr Accounts payable, Cr Advances to suppliers. Never changed or deleted (database
    guard)."""

    invoice = models.ForeignKey(SupplierInvoice, on_delete=models.PROTECT, related_name="set_offs")
    voucher_line = models.ForeignKey(
        "vouchers.VoucherLine", on_delete=models.PROTECT, related_name="set_offs"
    )
    amount = money()
    journal_entry = models.ForeignKey(
        "accounting.JournalEntry", on_delete=models.PROTECT, related_name="+"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(amount__gt=0), name="purchasing_setoff_amount"
            )
        ]

    def __str__(self):
        return f"{self.amount} of {self.voucher_line_id} against {self.invoice}"


class SupplierReturn(models.Model):
    """Goods sent back to the supplier (backlog P16-12), from one GRN, lot by lot:
    - rejected or damaged goods from the rejected store (no value; nothing to post), or
    - goods QC had accepted, from the main store, approved by the Director: their value
      leaves stock against Goods received not invoiced, or, for goods already invoiced,
      against the supplier with a debit note.
    Either way the PO expects the goods again. A confirmed return never changes."""

    class Kind(models.TextChoices):
        REJECTED = "rejected", "Rejected or damaged goods"
        ACCEPTED = "accepted", "Goods QC had accepted"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        AWAITING_APPROVAL = "awaiting_approval", "Waiting for the Director"
        CONFIRMED = "confirmed", "Returned"

    number = models.CharField(max_length=30, unique=True)
    receipt = models.ForeignKey(
        "inventory.GoodsReceipt", on_delete=models.PROTECT, related_name="returns"
    )
    supplier = models.ForeignKey("masters.Supplier", on_delete=models.PROTECT, related_name="+")
    division = models.ForeignKey("core.Division", on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    return_date = models.DateField()
    reason = models.TextField()
    vehicle_no = models.CharField(max_length=30, blank=True)
    # Owner, 5 Dec 2026 (Accountant's answer A1): a debit note includes the input VAT unless
    # the stores person unticks this when making the return.
    debit_note_vat = models.BooleanField("Debit note includes the input VAT", default=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    journal_entry = models.ForeignKey(
        "accounting.JournalEntry", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-return_date", "-number"]

    def __str__(self):
        return self.number


class SupplierReturnLine(models.Model):
    supplier_return = models.ForeignKey(
        SupplierReturn, on_delete=models.CASCADE, related_name="lines"
    )
    line_no = models.PositiveSmallIntegerField()
    grn_line = models.ForeignKey(
        "inventory.GoodsReceiptLine", on_delete=models.PROTECT, related_name="return_lines"
    )
    lot_no = models.CharField(max_length=40)
    quantity = qty_field()
    # For goods QC had accepted: the part not yet invoiced (against GRNI) and the part
    # already invoiced (on the debit note), worked out when the return is confirmed.
    uninvoiced_quantity = qty_field(default=0)
    invoiced_quantity = qty_field(default=0)
    value = money(default=0)  # the stock value that left, LKR

    class Meta:
        ordering = ["supplier_return", "line_no"]
        constraints = [
            models.UniqueConstraint(
                fields=["supplier_return", "line_no"], name="purchasing_return_line_no"
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0), name="purchasing_return_quantity"
            ),
        ]

    def __str__(self):
        return f"{self.supplier_return} line {self.line_no}"


class DebitNote(models.Model):
    """What the supplier owes back for invoiced goods returned (backlog P16-12): Dr Accounts
    payable, Cr Inventory at the PO price, Cr the recoverable tax, Dr/Cr any price
    difference. It reduces what is still to pay on the invoice. Never changed (database
    guard)."""

    number = models.CharField(max_length=30, unique=True)
    supplier_return = models.ForeignKey(
        SupplierReturn, on_delete=models.PROTECT, related_name="debit_notes"
    )
    invoice = models.ForeignKey(
        SupplierInvoice, on_delete=models.PROTECT, related_name="debit_notes"
    )
    return_line = models.ForeignKey(
        SupplierReturnLine, on_delete=models.PROTECT, related_name="debit_notes"
    )
    quantity = qty_field()
    amount = money()  # net, at the invoice price
    tax_amount = money(default=0)
    total_lkr = money()
    journal_entry = models.ForeignKey(
        "accounting.JournalEntry", on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return self.number


class SupplierCreditNote(models.Model):
    """The supplier's own credit note for one of our debit notes (owner, 22 Nov 2026: our debit
    note is raised when the goods leave, and the supplier's credit note is matched to it
    later). It only records and tracks the supplier's document: our debit note has already
    reduced what we owe, so nothing is posted. One supplier credit note may cover several of
    our debit notes. Never changed (database guard); a mistake is removed by the Accountant
    with a reason, which the audit log keeps."""

    debit_note = models.OneToOneField(
        DebitNote, on_delete=models.PROTECT, related_name="supplier_credit"
    )
    credit_note_no = models.CharField(max_length=50)
    credit_note_date = models.DateField()
    file = models.FileField(upload_to="supplier-credit-notes/%Y/%m/")
    file_name = models.CharField(max_length=200)
    content_type = models.CharField(max_length=100)
    size = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    recorded_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["recorded_at", "id"]

    def __str__(self):
        return f"{self.credit_note_no} for {self.debit_note.number}"


# --- Supplier statements (P2-10) -------------------------------------------------------------


class SupplierStatement(models.Model):
    """A supplier's statement of account, typed in or imported from Excel or CSV, to check
    against our records: each of its lines is matched to our invoices, debit notes and
    payments, and the differences are listed. Once the Accountant marks it checked, it never
    changes (database guard)."""

    class Status(models.TextChoices):
        OPEN = "open", "Being checked"
        CHECKED = "checked", "Checked"

    supplier = models.ForeignKey(
        "masters.Supplier", on_delete=models.PROTECT, related_name="statements"
    )
    currency = models.ForeignKey("masters.Currency", on_delete=models.PROTECT, related_name="+")
    from_date = models.DateField(null=True, blank=True)
    statement_date = models.DateField()
    # What the supplier says we owe at the statement date.
    closing_balance = money()
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)
    checked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    checked_at = models.DateTimeField(null=True, blank=True)
    check_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-statement_date", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status="open")
                | (models.Q(checked_by__isnull=False) & models.Q(checked_at__isnull=False)),
                name="purchasing_statement_checked",
            ),
        ]

    def __str__(self):
        return f"{self.supplier} statement {self.statement_date}"


class SupplierStatementLine(models.Model):
    """One line as the supplier printed it: an invoice they charged us (debit) or a payment
    or credit note they received or gave (credit)."""

    statement = models.ForeignKey(SupplierStatement, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveIntegerField()
    date = models.DateField()
    reference = models.CharField(max_length=60, blank=True)
    description = models.CharField(max_length=300, blank=True)
    debit = money(default=0)
    credit = money(default=0)

    class Meta:
        ordering = ["statement", "line_no"]
        constraints = [
            models.UniqueConstraint(
                fields=["statement", "line_no"], name="purchasing_stmt_line_no"
            ),
            models.CheckConstraint(
                condition=(models.Q(debit__gt=0) & models.Q(credit=0))
                | (models.Q(credit__gt=0) & models.Q(debit=0)),
                name="purchasing_stmt_line_one_side",
            ),
        ]

    def __str__(self):
        return f"{self.statement_id}/{self.line_no}"


# --- Reorder levels and purchase requests (backlog P2-13, spec 6 inventory alerts) ----------


class ReorderLevel(models.Model):
    """When the stock of an item in a main store, with what is already ordered or requested,
    is at or below `level`, the stores person and purchasing are told once, and a purchase
    request for `quantity` from the usual supplier is one click away. `alerted_at` is set when
    they are told and cleared when the stock is above the level again."""

    item = models.ForeignKey("inventory.Item", on_delete=models.PROTECT, related_name="+")
    store = models.ForeignKey("inventory.Store", on_delete=models.PROTECT, related_name="+")
    level = qty_field()
    quantity = qty_field()
    usual_supplier = models.ForeignKey(
        "masters.Supplier", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    alerted_at = models.DateTimeField(null=True, blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    updated_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["store__code", "item__code"]
        constraints = [
            models.UniqueConstraint(fields=["item", "store"], name="purchasing_reorder_unique"),
            models.CheckConstraint(condition=models.Q(level__gte=0), name="purchasing_reorder_lvl"),
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0), name="purchasing_reorder_qty"
            ),
        ]

    def __str__(self):
        return f"{self.item} @ {self.store}"


class PurchaseRequest(models.Model):
    """A request to buy (spec 6): raised by the stores person or purchasing, often in one
    click from a reorder alert; approved through the approval engine; then made into a draft
    purchase order by purchasing, which follows its own approval."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        AWAITING_APPROVAL = "awaiting_approval", "Awaiting approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        ORDERED = "ordered", "Purchase order made"
        CANCELLED = "cancelled", "Cancelled"

    number = models.CharField(max_length=30, unique=True)
    division = models.ForeignKey("core.Division", on_delete=models.PROTECT, related_name="+")
    store = models.ForeignKey(
        "inventory.Store", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    supplier = models.ForeignKey(
        "masters.Supplier", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    needed_by = models.DateField(null=True, blank=True)
    reason = models.TextField(blank=True)
    from_reorder = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    end_reason = models.TextField(blank=True)  # why it was cancelled or rejected
    purchase_order = models.OneToOneField(
        PurchaseOrder, null=True, blank=True, on_delete=models.PROTECT, related_name="request"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(status="ordered") | models.Q(purchase_order__isnull=False),
                name="purchasing_request_ordered_po",
            ),
        ]

    def __str__(self):
        return self.number


class PurchaseRequestLine(models.Model):
    request = models.ForeignKey(PurchaseRequest, on_delete=models.CASCADE, related_name="lines")
    line_no = models.PositiveSmallIntegerField()
    item = models.ForeignKey("inventory.Item", on_delete=models.PROTECT, related_name="+")
    quantity = qty_field()
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["request", "line_no"]
        constraints = [
            models.UniqueConstraint(fields=["request", "line_no"], name="purchasing_req_line_no"),
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="purchasing_req_qty"),
        ]

    def __str__(self):
        return f"{self.request_id}/{self.line_no}"
