"""Excel for workshop quotations (owner, 24 Dec 2026).

- The material list: the quotation maker's Excel of raw material and bought-in parts for a
  line (description, size or grade, quantity, unit, unit cost, per order), read into the
  costing page, where it is checked and saved with the costing. A template to fill in.
- The costing workbook: the offer (lines, prices, discount, taxes, total) and the full
  costing behind it, for every line and quantity, with each line's material, operations,
  labour, setup and subcontract, and what Claude assumed from the drawing. Internal: the
  costing never goes to the customer (spec 5.1), so the workbook says so on every sheet.

Numbers are read as exact decimals (rule 1): Excel stores numbers as binary floats, so a
cell is taken by its shortest decimal form and must fit the places allowed.
"""

import io
import zipfile
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.utils import timezone
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.utils.exceptions import InvalidFileException

from . import costing
from .document_pdf import lead_time_words, tax_rows
from .models import Quotation, QuotationCosting
from .services import SalesError

MAX_BYTES = 5 * 1024 * 1024
MAX_ITEMS = costing.MAX_MATERIAL_ITEMS
MONEY = "#,##0.00"
QTY = "#,##0.###"
WHOLE = "#,##0"  # a whole quantity: "40", not Excel's "40." from QTY
INTERNAL = "INTERNAL – contains costing. Do not send this workbook to the customer."
BOLD = Font(bold=True)
HEADER_FILL = PatternFill("solid", fgColor="DDE4EE")

# The material list's columns: the words a heading may contain, and the field it fills.
ITEM_COLUMNS = [
    ("Description", ("description", "item", "material")),
    ("Size or grade", ("size", "grade", "spec")),
    ("Quantity", ("quantity", "qty")),
    ("Unit", ("unit",)),
    ("Unit cost (LKR)", ("unit cost", "rate", "price", "cost")),
    ("Per order (Y/N)", ("per order", "whole order")),
    # Owner, 25 Dec 2026: the price comes from a supplier's quotation for this enquiry, per
    # unit or as one total for the order.
    ("Price basis (Unit/Total)", ("price basis", "basis")),
    ("Supplier", ("supplier",)),
    ("Supplier quote no.", ("quote no", "quotation no", "ref")),
    ("Supplier quote date", ("quote date", "quotation date")),
]
FIELDS = [
    "description",
    "specification",
    "quantity",
    "unit",
    "unit_cost",
    "per_order",
    "price_basis",
    "supplier_name",
    "supplier_ref",
    "supplier_quote_date",
]
# "Price basis" before the cost (it holds "price"), "Unit cost" before "Unit", and the
# supplier's quote number and date before the supplier's name.
MATCH_ORDER = [
    "price_basis",
    "supplier_ref",
    "supplier_quote_date",
    "supplier_name",
    "description",
    "specification",
    "quantity",
    "unit_cost",
    "per_order",
    "unit",
]


# --- The material list -------------------------------------------------------------------


def material_template() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Materials"
    sheet.append([title for title, _words in ITEM_COLUMNS])
    for cell in sheet[1]:
        cell.font = BOLD
        cell.fill = HEADER_FILL
    sheet.append(
        [
            "MS round bar EN8",
            "Dia 60 x 120 mm",
            1.5,
            "kg",
            450,
            "N",
            "Unit",
            "Lanka Steel",
            "Q-881",
            "24/12/2026",
        ]
    )
    sheet.append(["Hex bolt", "M10 x 40, grade 8.8", 4, "nos", 35, "N", "Unit", "", "", ""])
    sheet.append(
        [
            "MS plate 10 mm, cut to size",
            "",
            26,
            "kg",
            18500,
            "Y",
            "Total",
            "Lanka Steel",
            "Q-882",
            "24/12/2026",
        ]
    )
    for n, width in enumerate((34, 26, 10, 8, 16, 16, 16, 22, 16, 16), start=1):
        sheet.column_dimensions[get_column_letter(n)].width = width
    sheet["L1"] = (
        "Quantity is per piece made. Y under Per order means the quantity is for the whole "
        "order and the cost is shared over the quantity. Price basis Total: the Unit cost "
        "column holds the supplier's total for the whole order. Supplier, quote no. and date "
        "are optional."
    )
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()


def _cell_decimal(value, what: str, places: int, row: int) -> str:
    if value is None or str(value).strip() == "":
        raise SalesError(f"Row {row}: enter the {what}.")
    text = repr(value) if isinstance(value, float) else str(value)
    try:
        number = Decimal(text.replace(",", "").strip())
    except InvalidOperation:
        raise SalesError(f'Row {row}: the {what} must be a number, not "{value}".') from None
    step = Decimal(1).scaleb(-places)
    rounded = number.quantize(step)
    # A float such as 0.30000000000000004 is 0.3; anything more precise is refused.
    if abs(number - rounded) > Decimal("0.0000001"):
        raise SalesError(f"Row {row}: the {what} can have at most {places} decimal places.")
    if rounded < 0:
        raise SalesError(f"Row {row}: the {what} cannot be negative.")
    return f"{rounded:f}"


def _cell_date(value, row: int) -> str | None:
    """A date cell, or a date typed as 24/12/2026 or 2026-12-24; empty is no date."""
    if value is None or str(value).strip() == "":
        return None
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value).strip()
    for pattern in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d.%m.%Y"):
        try:
            return datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            continue
    raise SalesError(f'Row {row}: the supplier\'s quote date "{text}" is not a date (dd/mm/yyyy).')


def _column_map(header: tuple) -> dict:
    found = {}
    for index, heading in enumerate(header):
        text = str(heading or "").strip().lower()
        if not text:
            continue
        # "Unit cost" before "Unit", so a list without a Unit column still finds its cost.
        for field in MATCH_ORDER:
            words = ITEM_COLUMNS[FIELDS.index(field)][1]
            if field not in found and any(word in text for word in words):
                found[field] = index
                break
    return found


def read_material_list(content: bytes) -> list[dict]:
    """The rows of the material list, checked, for the costing page to show before saving.
    Refused as a whole when any row is wrong, saying which."""
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, OSError, KeyError, ValueError):
        raise SalesError("The file is not an Excel workbook (.xlsx).") from None
    sheet = workbook.worksheets[0]
    rows = sheet.iter_rows(values_only=True)
    columns, header_row = {}, 0
    for number, row in enumerate(rows, start=1):
        columns = _column_map(row)
        if "description" in columns and "quantity" in columns and "unit_cost" in columns:
            header_row = number
            break
        if number >= 10:
            break
    if not header_row:
        raise SalesError(
            "The first sheet needs a heading row with Description, Quantity and Unit cost. "
            "Download the template to see the layout."
        )
    items = []
    for number, row in enumerate(rows, start=header_row + 1):

        def get(field, row=row):
            index = columns.get(field)
            return row[index] if index is not None and index < len(row) else None

        if all(value is None or str(value).strip() == "" for value in row):
            continue
        description = str(get("description") or "").strip()
        if not description:
            raise SalesError(f"Row {number}: say what the item is.")
        flag = str(get("per_order") or "").strip().lower()
        basis = str(get("price_basis") or "").strip().lower()
        if basis not in ("", "unit", "per unit", "total", "total for the order"):
            raise SalesError(f'Row {number}: the price basis is Unit or Total, not "{basis}".')
        total = basis.startswith("total")
        quantity = get("quantity")
        items.append(
            {
                "description": description[:200],
                "specification": str(get("specification") or "").strip()[:200],
                "quantity": (
                    "1"
                    if total and (quantity is None or str(quantity).strip() == "")
                    else _cell_decimal(quantity, "quantity", 3, number)
                ),
                "unit": str(get("unit") or "").strip()[:20],
                "unit_cost": _cell_decimal(
                    get("unit_cost"), "total" if total else "unit cost", 2, number
                ),
                "per_order": total or flag in ("y", "yes", "true", "1", "order"),
                "price_basis": "total" if total else "unit",
                "supplier_name": str(get("supplier_name") or "").strip()[:200],
                "supplier_ref": str(get("supplier_ref") or "").strip()[:50],
                "supplier_quote_date": _cell_date(get("supplier_quote_date"), number),
            }
        )
        if len(items) > MAX_ITEMS:
            raise SalesError(f"At most {MAX_ITEMS} material items on a line.")
    if not items:
        raise SalesError("The material list has no rows under the headings.")
    return items


# --- The costing workbook ------------------------------------------------------------------


def _heading(sheet, row: int, values: list) -> None:
    for column, value in enumerate(values, start=1):
        cell = sheet.cell(row=row, column=column, value=value)
        cell.font = BOLD
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="top")


def _format(value, number_format: str) -> str:
    if number_format == QTY and isinstance(value, (Decimal, int)) and value == int(value):
        return WHOLE
    return number_format


def _put(sheet, row: int, values: list, formats: dict | None = None) -> None:
    for column, value in enumerate(values, start=1):
        cell = sheet.cell(row=row, column=column, value=value)
        if formats and column in formats:
            cell.number_format = _format(value, formats[column])


def _widths(sheet, widths) -> None:
    for n, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(n)].width = width


def _top(sheet, quotation: Quotation, title: str) -> int:
    sheet["A1"] = title
    sheet["A1"].font = Font(bold=True, size=14)
    sheet["A2"] = INTERNAL
    sheet["A2"].font = Font(bold=True, color="B00020")
    status = quotation.get_status_display()
    if quotation.status == Quotation.Status.DRAFT:
        status += " – not yet approved by the Director"
    facts = [
        ("Quotation", quotation.label),
        ("Date", quotation.quote_date),
        ("Valid until", quotation.valid_until),
        ("Customer", f"{quotation.customer.code} {quotation.customer.name}"),
        ("Division", quotation.division.code),
        ("Currency", quotation.currency.code),
        ("Status", status),
    ]
    if quotation.currency.code != "LKR":
        facts.insert(-1, ("Exchange rate", quotation.exchange_rate))
    for n, (label, value) in enumerate(facts, start=4):
        sheet.cell(row=n, column=1, value=label).font = BOLD
        cell = sheet.cell(row=n, column=2, value=value)
        if label in ("Date", "Valid until"):
            cell.number_format = "dd/mm/yyyy"
    return 4 + len(facts) + 1


def _offer(workbook, quotation: Quotation) -> None:
    sheet = workbook.active
    sheet.title = "Offer"
    row = _top(sheet, quotation, f"Offer – quotation {quotation.label}")
    currency = quotation.currency.code
    _heading(
        sheet,
        row,
        [
            "Line",
            "Description",
            "Drawing",
            "Quantity",
            "Unit",
            f"Unit price ({currency})",
            f"Amount ({currency})",
            "Discount",
            "Tax",
            "Total",
        ],
    )
    money = {6: MONEY, 7: MONEY, 8: MONEY, 9: MONEY, 10: MONEY, 4: QTY}
    for line in quotation.lines.all():
        row += 1
        drawing = " Rev ".join(x for x in (line.drawing_no, line.drawing_rev) if x)
        if line.is_part:
            # Inside a set (owner, 25 Dec 2026): the set has the price.
            text = (
                f"  Part of the set: {line.qty_per_set.normalize():f} per set – {line.description}"
            )
            _put(sheet, row, [line.line_no, text, drawing, line.quantity, line.unit], money)
            sheet.cell(row=row, column=2).alignment = Alignment(wrap_text=True, vertical="top")
            continue
        _put(
            sheet,
            row,
            [
                line.line_no,
                line.description,
                drawing,
                line.quantity,
                line.unit,
                line.unit_price,
                line.amount,
                line.discount,
                line.tax_amount,
                line.total,
            ],
            money,
        )
        sheet.cell(row=row, column=2).alignment = Alignment(wrap_text=True, vertical="top")
        for b in line.breaks.all():
            row += 1
            _put(
                sheet,
                row,
                [
                    "",
                    f"  Price for {b.quantity.normalize():f}",
                    "",
                    b.quantity,
                    line.unit,
                    b.unit_price,
                ],
                money,
            )
    row += 2
    # Each tax with its rate, as on the quotation page and the printed quotation (SSCL is on
    # the net amount, VAT on the net plus SSCL).
    taxes = [
        (f"{t['name']} {t['rate']}%", Decimal(t["amount"]))
        for t in tax_rows(
            quotation.lines.select_related("tax_code"),
            quotation.quote_date,
            # SSCL inside the customer's price (owner, 25 Dec 2026): worked out as priced.
            inside=quotation.sscl_in_price,
            discount_pct=quotation.discount_pct,
        )
    ]
    totals = [
        (f"Discount {quotation.discount_pct.normalize():f}%", quotation.discount_total),
        ("Subtotal", quotation.subtotal),
        *taxes,
        (f"Total ({currency})", quotation.total_amount),
    ]
    if currency != "LKR":
        totals.append(("Total in LKR", quotation.total_lkr))
    for label, value in totals:
        sheet.cell(row=row, column=9, value=label).font = BOLD
        sheet.cell(row=row, column=10, value=value).number_format = MONEY
        row += 1
    row += 1
    for label, value in (
        ("Payment terms", quotation.payment_terms),
        ("Delivery", lead_time_words(quotation.delivery_lead_time)),
        ("Delivery term", quotation.incoterm),
        ("Notes", quotation.notes),
    ):
        sheet.cell(row=row, column=1, value=label).font = BOLD
        sheet.cell(row=row, column=2, value=value)
        row += 1
    _widths(sheet, (14, 44, 16, 11, 7, 15, 15, 12, 12, 15))


SUMMARY_COLUMNS = [
    ("Bar stock", "material"),
    ("Material items", "material_items"),
    ("Machining", "machining"),
    ("Labour", "labour"),
    ("Setup", "setup"),
    ("Subcontract", "subcontract"),
    ("Packing", "packing"),
    ("Rejects", "rejects"),
    ("Direct cost", "direct_cost"),
    ("Overhead", "overhead"),
    ("Cost", "cost"),
    ("Markup", "margin"),
    ("Tooling share", "tooling"),
    ("Suggested price (LKR)", "suggested_price_lkr"),
    ("Quoted price (LKR)", "quoted_price_lkr"),
]


def _summary(workbook, quotation: Quotation, lines) -> None:
    sheet = workbook.create_sheet("Costing summary")
    row = _top(sheet, quotation, "Costing per piece, in LKR")
    _heading(
        sheet,
        row,
        [
            "Line",
            "Quantity",
            *(t for t, _k in SUMMARY_COLUMNS),
            "Margin of the price quoted (% of the price)",
            "Below cost",
        ],
    )
    formats = {n: MONEY for n in range(3, 3 + len(SUMMARY_COLUMNS))} | {2: QTY}
    for line, saved in lines:
        if line.is_set:
            found = costing.set_results(line, quotation.exchange_rate)
        elif saved is None:
            row += 1
            _put(sheet, row, [line.line_no, line.quantity, "No costing"], {2: QTY})
            continue
        else:
            found = costing.results(saved, line, quotation.exchange_rate)
        for result in found:
            row += 1
            _put(
                sheet,
                row,
                [
                    line.line_no,
                    result["quantity"],
                    *(result[k] for _t, k in SUMMARY_COLUMNS),
                    result["quoted_margin_pct"],
                    "Yes" if result["below_cost"] else "",
                ],
                formats,
            )
    _widths(sheet, (8, 10, *(13 for _ in SUMMARY_COLUMNS), 12, 10))


def _table(sheet, row: int, title: str, headings: list, rows: list, formats: dict) -> int:
    sheet.cell(row=row, column=1, value=title).font = Font(bold=True, size=12)
    row += 1
    if not rows:
        sheet.cell(row=row, column=1, value="None")
        return row + 2
    _heading(sheet, row, headings)
    for values in rows:
        row += 1
        _put(sheet, row, values, formats)
    return row + 2


def _line_sheet(workbook, quotation: Quotation, line, saved: QuotationCosting, analysis) -> None:
    sheet = workbook.create_sheet(f"Line {line.line_no}")
    row = _top(sheet, quotation, f"Line {line.line_no}: {line.description[:80]}")
    sheet.cell(row=row, column=1, value="Quantity").font = BOLD
    sheet.cell(row=row, column=2, value=line.quantity).number_format = _format(line.quantity, QTY)
    sheet.cell(row=row + 1, column=1, value="Rates of").font = BOLD
    sheet.cell(row=row + 1, column=2, value=saved.rates_date).number_format = "dd/mm/yyyy"
    row += 3
    if saved.material is not None:
        size = " × ".join(
            f"{v.normalize():f}"
            for v in (saved.size_a_mm, saved.size_b_mm, saved.length_mm)
            if v is not None
        )
        row = _table(
            sheet,
            row,
            "Bar stock (per piece)",
            ["Material", "Size (mm)", "Weight (kg)", "Price per kg", "Cost"],
            [
                [
                    f"{saved.material.code} {saved.material.name}",
                    size,
                    saved.weight_kg,
                    saved.material_rate,
                    costing._cent(saved.weight_kg * (saved.material_rate or 0)),
                ]
            ],
            {4: MONEY, 5: MONEY},
        )
    row = _table(
        sheet,
        row,
        "Material items",
        [
            "Description",
            "Size or grade",
            "Quantity",
            "Unit cost",
            "Amount",
            "Per",
            "Unit",
            "Price basis",
            "Supplier",
            "Supplier quote no.",
            "Quote date",
            "Supplier's quotation file",
        ],
        [
            [
                i.description,
                i.specification,
                i.quantity,
                None if i.price_basis == "total" else i.unit_cost,
                i.unit_cost
                if i.price_basis == "total"
                else costing._cent(i.quantity * i.unit_cost),
                "order" if i.per_order else "piece",
                i.unit,
                i.get_price_basis_display(),
                i.supplier_name,
                i.supplier_ref,
                i.supplier_quote_date,
                i.supplier_file.file_name if i.supplier_file else "",
            ]
            for i in saved.material_items.select_related("supplier_file")
        ],
        {3: QTY, 4: MONEY, 5: MONEY, 11: "dd/mm/yyyy"},
    )
    row = _table(
        sheet,
        row,
        "Machining (per piece)",
        ["Machine", "Operation", "Minutes", "Hourly rate", "Cost"],
        [
            [
                f"{op.machine.code} {op.machine.name}",
                op.description,
                op.minutes,
                op.rate,
                costing._cent(op.minutes * op.rate / 60),
            ]
            for op in saved.operations.select_related("machine")
        ],
        {3: QTY, 4: MONEY, 5: MONEY},
    )
    row = _table(
        sheet,
        row,
        "Labour",
        ["Role", "Work", "Hours", "Hourly rate", "Amount", "Per"],
        [
            [
                f"{x.role.code} {x.role.name}",
                x.description,
                x.hours,
                x.rate,
                costing._cent(x.hours * x.rate),
                "order" if x.per_order else "piece",
            ]
            for x in saved.labour.select_related("role")
        ],
        {3: QTY, 4: MONEY, 5: MONEY},
    )
    row = _table(
        sheet,
        row,
        "Setup (once per order)",
        ["Hours", "Rate per hour", "Amount"],
        [
            [
                saved.setup_hours,
                saved.setup_rate,
                costing._cent(saved.setup_hours * saved.setup_rate),
            ]
        ],
        {1: QTY, 2: MONEY, 3: MONEY},
    )
    row = _table(
        sheet,
        row,
        "Subcontract and other costs",
        ["Description", "Amount", "Per"],
        [
            [e.description, e.amount, "order" if e.per_order else "piece"]
            for e in saved.extras.all()
        ],
        {2: MONEY},
    )
    for label, value in (
        ("Overhead % on direct cost", saved.overhead_pct),
        ("Markup % on cost", saved.margin_pct),
    ):
        sheet.cell(row=row, column=1, value=label).font = BOLD
        sheet.cell(row=row, column=2, value=value)
        row += 1
    if saved.notes:
        sheet.cell(row=row, column=1, value="Notes").font = BOLD
        sheet.cell(row=row, column=2, value=saved.notes)
        row += 1
    if analysis is not None and analysis.result:
        row += 1
        result = analysis.result
        when = timezone.localtime(analysis.requested_at)
        sheet.cell(row=row, column=1, value="From the drawing (Claude's reading)").font = Font(
            bold=True, size=12
        )
        row += 1
        sheet.cell(
            row=row,
            column=1,
            value=(
                f"Claude's notes when it read the drawing on {when:%d/%m/%Y %H:%M}. They are "
                "not updated afterwards: the costing above may already deal with them."
            ),
        ).font = Font(italic=True)
        row += 1
        for title, entries in (
            ("Summary", [result.get("summary", "")]),
            ("Assumed", result.get("assumptions", [])),
            ("Ask the customer", result.get("questions", [])),
            ("Labour with no role", result.get("labour_without_role", [])),
            ("Warnings", result.get("warnings", [])),
        ):
            for n, text in enumerate(e for e in entries if e):
                sheet.cell(row=row, column=1, value=title if n == 0 else "").font = BOLD
                sheet.cell(row=row, column=2, value=text)
                row += 1
    _widths(sheet, (34, 40, 12, 14, 14, 10, 8))


def costing_workbook(quotation: Quotation) -> bytes:
    """The offer and the costing behind it. Who may download it is checked by the caller
    (costing.can_see)."""
    workbook = Workbook()
    _offer(workbook, quotation)
    lines = [
        (line, getattr(line, "costing", None))
        for line in quotation.lines.prefetch_related("breaks").select_related(
            "costing__material", "costing__machine"
        )
    ]
    _summary(workbook, quotation, lines)
    for line, saved in lines:
        if saved is not None:
            analysis = (
                quotation.drawing_analyses.filter(line_no=line.line_no, status="done")
                .order_by("-requested_at")
                .first()
            )
            _line_sheet(workbook, quotation, line, saved, analysis)
    out = io.BytesIO()
    workbook.save(out)
    return out.getvalue()
