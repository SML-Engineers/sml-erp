"""SSCL inside the unit price (owner, 25 Dec 2026): for some customers the quotation,
proforma, sales order, tax invoice and credit note show a unit price with SSCL already in
it, and no SSCL line. VAT is still shown on its own. The books keep SSCL apart as before: the
sale is recorded without it and the SSCL goes to SSCL payable, so the SSCL report and the
ledger are unchanged.

On such a document the unit price saved on each line is the one the customer reads, SSCL
included, so a round price stays round (owner: "the unit price should be able to round
off"). The figures, so that what the customer reads adds up exactly:

1. The customer's line amount is quantity × that price (40 × 1,092.41 = 43,696.40), less the
   document's discount % of it. This is the amount VAT is charged on.
2. The sale recorded (the net amount) is that amount less the SSCL inside it, chosen so that
   net + SSCL on the net = the customer's amount: 42,787.17 + 909.23 = 43,696.40. SSCL thus
   stays the rate × the net amount; any rounding cents fall in the sale, not in the tax.
3. In the rare case no net amount gives exactly the customer's amount (the SSCL on the net
   jumps by a cent, about 2 lines in 100), SSCL takes the one cent left over.

A price worked out without SSCL (the costing's suggestion, 1,069.68) becomes the customer's
price by `with_sscl` (× 1.02125, rounded to the cent: 1,092.41), and back by `without_sscl`
(for the margin). Every document works its lines out here, so the quotation, the order and
the invoice agree.
"""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from apps.accounting import taxes
from apps.accounting.models import TaxCode, TaxCodeLine

CENT = Decimal("0.01")
HUNDRED = Decimal("100")


def _round(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def goes_inside(component) -> bool:
    """SSCL, under whichever code the Accountant gave it (SSCL, SSCL-M…): it prints as SSCL."""
    return component.label.upper().startswith("SSCL")


@dataclass
class Priced:
    """One line worked out. `amount`, `discount` and `taxes` are what is saved and posted
    (without SSCL); the `shown_` figures are what the customer reads."""

    amount: Decimal
    discount: Decimal
    taxes: taxes.TaxResult | None
    shown_unit_price: Decimal
    shown_amount: Decimal
    shown_discount: Decimal
    inside: bool = False

    @property
    def net(self) -> Decimal:
        return self.amount - self.discount

    @property
    def tax(self) -> Decimal:
        return self.taxes.tax if self.taxes else Decimal("0")

    @property
    def shown_net(self) -> Decimal:
        return self.shown_amount - self.shown_discount


def _inside_components(tax_code: TaxCode) -> set[int]:
    return {
        row.component_id
        for row in tax_code.lines.select_related("component")
        if row.base == TaxCodeLine.Base.NET and goes_inside(row.component)
    }


def _inside_rate(tax_code: TaxCode | None, on_date: date) -> tuple[Decimal, set[int]]:
    """The SSCL rate (in %) of a tax code on a date, and its components; 0 without SSCL."""
    if tax_code is None:
        return Decimal("0"), set()
    ids = _inside_components(tax_code)
    if not ids:
        return Decimal("0"), set()
    result = taxes.calculate(tax_code, Decimal("0"), on_date)
    rate = sum((p.rate for p in result.lines if p.component.pk in ids), Decimal("0"))
    return rate, ids


def with_sscl(tax_code: TaxCode | None, unit_price: Decimal, on_date: date) -> Decimal:
    """A price without SSCL as the customer's price with it: 1,069.68 → 1,092.41."""
    rate, _ = _inside_rate(tax_code, on_date)
    return _round(Decimal(unit_price) * (1 + rate / HUNDRED))


def without_sscl(tax_code: TaxCode | None, unit_price: Decimal, on_date: date) -> Decimal:
    """The customer's price less the SSCL in it, for the margin: 1,092.41 → 1,069.68."""
    rate, _ = _inside_rate(tax_code, on_date)
    return _round(Decimal(unit_price) / (1 + rate / HUNDRED))


def price(
    tax_code: TaxCode | None,
    quantity: Decimal,
    unit_price: Decimal,
    discount_pct: Decimal,
    on_date: date,
    *,
    inside: bool = False,
) -> Priced:
    """A line of `quantity` at `unit_price`, with the document's discount %, and its taxes at
    the rates of `on_date`. With `inside`, `unit_price` is the customer's price with SSCL in
    it (see the module's notes); a line without SSCL is worked out as usual."""
    pct = Decimal(discount_pct or 0)
    rate, ids = _inside_rate(tax_code, on_date) if inside else (Decimal("0"), set())
    if not rate:
        amount = _round(quantity * unit_price)
        discount = _round(amount * pct / HUNDRED)
        result = taxes.calculate(tax_code, amount - discount, on_date) if tax_code else None
        return Priced(amount, discount, result, unit_price, amount, discount)

    factor = 1 + rate / HUNDRED
    shown_unit = Decimal(unit_price)
    shown_amount = _round(quantity * shown_unit)
    shown_discount = _round(shown_amount * pct / HUNDRED)
    gross = shown_amount - shown_discount  # what VAT is charged on

    def sscl_of(result) -> Decimal:
        return sum((p.amount for p in result.lines if p.component.pk in ids), Decimal("0"))

    start = _round(gross / factor)
    found = None
    for step in (0, -1, 1, -2, 2):
        net = start + step * CENT
        result = taxes.calculate(tax_code, net, on_date)
        if net + sscl_of(result) == gross:
            found = net, result
            break
    if found is None:
        # Step 3: SSCL takes the cent that no net amount can give.
        net = start
        result = taxes.calculate(tax_code, net, on_date)
        last = [p for p in result.lines if p.component.pk in ids][-1]
        fixed = {last.component.pk: last.amount + gross - net - sscl_of(result)}
        result = taxes.calculate(tax_code, net, on_date, fixed=fixed)
        found = net, result
    net, result = found
    discount = _round(shown_discount / factor)
    return Priced(
        amount=net + discount,
        discount=discount,
        taxes=result,
        shown_unit_price=shown_unit,
        shown_amount=shown_amount,
        shown_discount=shown_discount,
        inside=True,
    )


def line_price(line, on_date: date, *, inside: bool, discount_pct) -> Priced:
    """A saved line (quotation, proforma, order or invoice line) worked out again: its unit
    price is `unit_price`, or `rate` on an invoice."""
    unit = line.unit_price if hasattr(line, "unit_price") else line.rate
    return price(line.tax_code, line.quantity, unit, discount_pct, on_date, inside=inside)
