"""Costing of quotation lines: machining (backlog P15-04) and moulding (P15-05), spec 5.1.
Internal only.

Machining, for one piece, in LKR (spec 5.5):

- Material: the stock weight (from its size and the material's density, plus the cutting
  allowance on the length, or a weight entered directly) × the material's price per kg.
- Machining: for each operation, minutes ÷ 60 × that machine's hourly rate.
- Setup: setup hours × the division's setup rate ÷ the quantity ordered.
- Subcontract: heat treatment, plating, transport and so on, per piece, or for the whole
  order and then shared over the quantity.
- Material items (owner, 24 Dec 2026): raw material and bought-in parts from the quotation
  maker's Excel list, quantity × unit cost, per piece or for the whole order.
- Labour (owner, 24 Dec 2026): fitters' and other labour hours × that role's hourly rate on
  the quotation's date, per piece or for the whole order.
- Overhead: the overhead % on the direct cost above. Cost = direct cost + overhead.
- Markup: the margin % entered on the costing is a markup on the cost. Suggested price =
  cost + markup (spec 5.1).

Moulding, for one piece: material = (part weight + runner weight ÷ cavities) × resin price,
plus masterbatch as a % of that weight on top; machine = cycle time ÷ cavities × the press's
hourly rate; rejects add their % to material and machine; packing per piece or per carton;
then setup, subcontract, overhead and margin as for machining.

Tooling (the mould): charged once on its own line (a line marked as tooling), spread over a
quantity (cost ÷ quantity added to the price as it is, without overhead or margin), or owned
by the customer.

The margin of the price actually quoted is on the selling price (owner, retest round 3,
15 Dec 2026): (quoted price in LKR − tooling share − cost) ÷ (quoted price in LKR − tooling
share), the tooling share being passed on as it is. Setup and per-order costs depend on
the quantity, so the figures are worked out for the line's quantity and for every quantity
break.

Rates come from the tables in force on the quotation's date and are copied onto the costing
when it is saved, so a later change of rate never alters it (rule 11). Money is Decimal,
each element rounded half-up to the cent (rule 1).

Who sees the costing (owner's decisions, 31 Oct 2026): the quotation's creator, the Sales
Manager and the Director (Sales: Approve), and the Accountant (Accounting: Enter or more);
not other Sales Executives, and not the Auditor. Only the creator changes it, while the
quotation is a draft. It is never part of anything the customer receives.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.core.access import effective_access
from apps.core.audit import audit_context
from apps.core.models import User
from apps.masters import costing_rates
from apps.masters import services as masters
from apps.masters.models import LabourRole, Machine, Material, Supplier

from . import pricing
from .models import (
    Quotation,
    QuotationCosting,
    QuotationCostingExtra,
    QuotationCostingLabour,
    QuotationCostingMaterialItem,
    QuotationCostingOperation,
    QuotationLine,
)
from .services import SalesError, can_edit, visible

CENT = Decimal("0.01")
KG = Decimal("0.0001")
HUNDRED = Decimal("100")
PI = Decimal("3.14159265358979323846")
HEX_AREA = Decimal("0.86602540378443864676")  # area of a hexagon = 0.866 × across flats²
MAX_OPERATIONS = 30
MAX_EXTRAS = 20
MAX_LABOUR = 20
MAX_MATERIAL_ITEMS = 100
FORMS_BY_SIZE = {
    Material.Form.ROUND_BAR: ("diameter",),
    Material.Form.HEX_BAR: ("size across flats",),
    Material.Form.FLAT_BAR: ("width", "thickness"),
    Material.Form.PLATE: ("width", "thickness"),
    Material.Form.TUBE: ("outside diameter", "inside diameter"),
}


@dataclass
class OperationInput:
    machine: Machine | None
    minutes: object
    description: str = ""


@dataclass
class ExtraInput:
    description: str
    amount: object
    per_order: bool = False


@dataclass
class LabourInput:
    role: LabourRole | None
    hours: object
    description: str = ""
    per_order: bool = False


@dataclass
class MaterialItemInput:
    description: str
    quantity: object
    unit_cost: object
    specification: str = ""
    unit: str = ""
    per_order: bool = False
    # "unit": quantity × unit price; "total": unit_cost is the total for the order.
    price_basis: str = "unit"
    supplier_name: str = ""
    supplier_ref: str = ""
    supplier_quote_date: object = None
    supplier_file: int | None = None


@dataclass
class CostingInput:
    material: Material | None = None
    size_a_mm: object = None
    size_b_mm: object = None
    length_mm: object = None
    cutting_allowance_mm: object = None
    weight_kg: object = None
    setup_hours: object = None
    overhead_pct: object = None
    margin_pct: object = None
    notes: str = ""
    operations: list[OperationInput] = field(default_factory=list)
    extras: list[ExtraInput] = field(default_factory=list)
    labour: list[LabourInput] = field(default_factory=list)
    material_items: list[MaterialItemInput] = field(default_factory=list)
    # Moulding (P15-05). `material` is then the resin.
    method: str | None = None  # machining or moulding; by default from the division
    masterbatch: Material | None = None
    masterbatch_pct: object = None
    part_weight_g: object = None
    runner_weight_g: object = None
    cavities: object = None
    machine: Machine | None = None
    cycle_time_s: object = None
    reject_pct: object = None
    packing_amount: object = None
    packing_per: str = "piece"
    pcs_per_carton: object = None
    # The mould: none, separate (its own line), amortised (spread over tooling_qty pieces)
    # or customer (owned by the customer).
    tooling: str = "none"
    tooling_cost: object = None
    tooling_qty: object = None


# --- Who may see and change it ----------------------------------------------------------


def can_see(user: User, quotation: Quotation) -> bool:
    if not visible(user).filter(pk=quotation.pk).exists():
        return False
    access = effective_access(user)
    return (
        quotation.created_by_id == user.pk
        or access.has("sales", "approve")
        # The Accountant (Accounting: Manage); not the Auditor, who only views (owner, 31
        # Oct 2026).
        or access.has("accounting", "enter")
    )


# --- Working it out ---------------------------------------------------------------------


def _number(value, what: str, places: int, *, positive=False, maximum=Decimal("1e12")):
    """An exact number from text (rule 1); None when left empty."""
    if value is None or str(value).strip() == "":
        return None
    if isinstance(value, float):
        raise SalesError(f"The {what} must be an exact number.")
    typed = str(value).strip()[:30]
    try:
        number = Decimal(typed.replace(",", ""))
    except ArithmeticError:
        # Retest round 7: say what was typed, so a box that looks empty (a dash, a lone
        # dot, a unit such as "4 g") can be found.
        raise SalesError(f'The {what} must be a number, not "{typed}".') from None
    step = Decimal(1).scaleb(-places)
    if not number.is_finite():
        raise SalesError(f'The {what} must be a number, not "{typed}".')
    if number != number.quantize(step):
        if places == 0:
            raise SalesError(f"The {what} must be a whole number.")
        raise SalesError(f"The {what} can have at most {places} decimal places.")
    if number < 0 or (positive and number == 0):
        raise SalesError(
            f"The {what} must be more than 0." if positive else f"The {what} cannot be negative."
        )
    if number > maximum:
        raise SalesError(f"The {what} is too large.")
    return number.quantize(step)


def stock_weight(form: str, density: Decimal, a, b, length, allowance) -> Decimal:
    """Weight in kg of one piece of stock, from its size in mm and the density in g/cm³.
    The cutting allowance is added to the length."""
    if form == Material.Form.ROUND_BAR:
        area = PI / 4 * a * a
    elif form == Material.Form.HEX_BAR:
        area = HEX_AREA * a * a
    elif form in (Material.Form.FLAT_BAR, Material.Form.PLATE):
        area = a * b
    elif form == Material.Form.TUBE:
        area = PI / 4 * (a * a - b * b)
    else:  # pragma: no cover - only forms in FORMS_BY_SIZE are worked out
        raise SalesError("Enter the weight per piece for this material.")
    # mm³ × g/cm³ ÷ 1,000 = g; ÷ 1,000 again = kg.
    return (area * (length + allowance) * density / Decimal(1_000_000)).quantize(KG, ROUND_HALF_UP)


def _cent(value: Decimal) -> Decimal:
    return value.quantize(CENT, ROUND_HALF_UP)


def _moulding(costing: QuotationCosting) -> tuple[Decimal, ...]:
    """Material, machine, rejects and packing for one moulded piece, and the press hours per
    1,000 pieces. The runner is shared by the cavities; masterbatch is added on top of the
    resin as a % of its weight; rejects add their % to material and machine."""
    cavities = Decimal(costing.cavities or 1)
    shot_kg = ((costing.part_weight_g or 0) + (costing.runner_weight_g or 0) / cavities) / 1000
    material = _cent(
        shot_kg * (costing.material_rate or 0)
        + shot_kg * costing.masterbatch_pct / HUNDRED * (costing.masterbatch_rate or 0)
    )
    hours = (costing.cycle_time_s or 0) / cavities / 3600
    machine = _cent(hours * (costing.machine_rate or 0))
    rejects = _cent((material + machine) * costing.reject_pct / HUNDRED)
    packing = costing.packing_amount
    if costing.packing_per == QuotationCosting.PackingPer.CARTON:
        packing = _cent(packing / (costing.pcs_per_carton or 1))
    return material, machine, rejects, packing, (hours * 1000).quantize(CENT, ROUND_HALF_UP)


def figures(costing: QuotationCosting, quantity: Decimal, unit_price, exchange_rate) -> dict:
    """The build-up of one piece for an order of `quantity`, and the margin of the price
    quoted (in the quotation's currency) at that quantity.

    A mould spread over a quantity is added to the price as it is: overhead and margin are
    not charged on it, and the margin of the price quoted leaves it out."""
    extras = list(costing.extras.all())
    rejects = packing = Decimal("0.00")
    hours_per_1000 = None
    if costing.method == QuotationCosting.Method.MOULDING:
        material, machining, rejects, packing, hours_per_1000 = _moulding(costing)
    else:
        operations = list(costing.operations.all())
        material = _cent(costing.weight_kg * (costing.material_rate or 0))
        machining = _cent(sum((op.minutes * op.rate / 60 for op in operations), Decimal(0)))
    setup = _cent(costing.setup_hours * costing.setup_rate / quantity)
    subcontract = _cent(
        sum((e.amount / quantity if e.per_order else e.amount for e in extras), Decimal(0))
    )
    material_items = _cent(
        sum((i.per_piece(quantity) for i in costing.material_items.all()), Decimal(0))
    )
    labour = _cent(
        sum(
            (
                x.hours * x.rate / quantity if x.per_order else x.hours * x.rate
                for x in costing.labour.all()
            ),
            Decimal(0),
        )
    )
    direct = (
        material + material_items + machining + labour + rejects + setup + packing + subcontract
    )
    overhead = _cent(direct * costing.overhead_pct / HUNDRED)
    cost = direct + overhead
    margin = _cent(cost * costing.margin_pct / HUNDRED)
    tooling = Decimal("0.00")
    if costing.tooling == QuotationCosting.Tooling.AMORTISED and costing.tooling_qty:
        tooling = _cent(costing.tooling_cost / costing.tooling_qty)
    suggested = cost + margin + tooling
    quoted_lkr = _cent(Decimal(unit_price) * exchange_rate)
    achieved = None
    selling = quoted_lkr - tooling
    if cost > 0:
        achieved = (
            ((selling - cost) / selling * HUNDRED).quantize(CENT, ROUND_HALF_UP)
            if selling > 0
            else Decimal("-100.00")
        )
    return {
        "quantity": quantity,
        "material": material,
        "material_items": material_items,
        "machining": machining,
        "labour": labour,
        "hours_per_1000": hours_per_1000,
        "rejects": rejects,
        "setup": setup,
        "packing": packing,
        "subcontract": subcontract,
        "direct_cost": direct,
        "overhead": overhead,
        "cost": cost,
        "margin": margin,
        "tooling": tooling,
        "suggested_price_lkr": suggested,
        "suggested_price": _cent(suggested / exchange_rate),
        "quoted_price": Decimal(unit_price),
        "quoted_price_lkr": quoted_lkr,
        "quoted_margin_pct": achieved,
        "below_cost": cost > 0 and quoted_lkr < cost + tooling,
    }


SET_SUMS = (
    "material",
    "material_items",
    "machining",
    "labour",
    "rejects",
    "setup",
    "packing",
    "subcontract",
    "direct_cost",
    "overhead",
    "cost",
    "margin",
    "tooling",
    "suggested_price_lkr",
)


def _parts(line: QuotationLine) -> list[tuple[QuotationLine, QuotationCosting | None]]:
    found = []
    for part in line.set_parts.order_by("line_no"):
        try:
            found.append((part, part.costing))
        except QuotationCosting.DoesNotExist:
            found.append((part, None))
    return found


def set_figures(line: QuotationLine, quantity: Decimal, unit_price, exchange_rate) -> dict:
    """The build-up of one set for an order of `quantity` sets (owner, 25 Dec 2026): each
    part costed for its own pieces (quantity × its quantity per set, so its setup is shared
    over them) and added up, times its quantity per set. Parts not costed yet are listed."""
    sums = dict.fromkeys(SET_SUMS, Decimal("0.00"))
    uncosted = []
    for part, costing in _parts(line):
        if costing is None:
            uncosted.append(part.line_no)
            continue
        each = figures(costing, quantity * part.qty_per_set, 0, exchange_rate)
        for key in SET_SUMS:
            sums[key] += _cent(each[key] * part.qty_per_set)
    cost, tooling = sums["cost"], sums["tooling"]
    quoted_lkr = _cent(Decimal(unit_price) * exchange_rate)
    selling = quoted_lkr - tooling
    achieved = None
    if cost > 0:
        achieved = (
            ((selling - cost) / selling * HUNDRED).quantize(CENT, ROUND_HALF_UP)
            if selling > 0
            else Decimal("-100.00")
        )
    return sums | {
        "quantity": quantity,
        "hours_per_1000": None,
        "suggested_price": _cent(sums["suggested_price_lkr"] / exchange_rate),
        "quoted_price": Decimal(unit_price),
        "quoted_price_lkr": quoted_lkr,
        "quoted_margin_pct": achieved,
        "below_cost": cost > 0 and quoted_lkr < cost + tooling,
        "uncosted_parts": uncosted,
    }


def set_results(line: QuotationLine, exchange_rate) -> list[dict]:
    """As `results`, for a set line: its own quantity, then each quantity break."""
    after = _after_discount(line)
    rows = [set_figures(line, line.quantity, after(line.unit_price), exchange_rate)]
    rows += [
        set_figures(line, b.quantity, after(b.unit_price), exchange_rate) for b in line.breaks.all()
    ]
    return rows


def part_results(costing: QuotationCosting, part: QuotationLine, exchange_rate) -> list[dict]:
    """A part of a set has no price of its own: its cost per piece at the set's quantity and
    at each of the set's quantity breaks."""
    owner = part.set_line
    quantities = [owner.quantity] + [b.quantity for b in owner.breaks.all()]
    rows = []
    for sets in quantities:
        row = figures(costing, sets * part.qty_per_set, 0, exchange_rate)
        row |= {"quoted_price": None, "quoted_price_lkr": None, "quoted_margin_pct": None}
        row["below_cost"] = False
        rows.append(row)
    return rows


def _after_discount(line: QuotationLine):
    quotation = line.quotation
    keep = 1 - quotation.discount_pct / 100

    def after(price):
        price = (Decimal(price) * keep).quantize(CENT, ROUND_HALF_UP)
        # SSCL inside the customer's price (owner, 25 Dec 2026) is not margin.
        if quotation.sscl_in_price:
            price = pricing.without_sscl(line.tax_code, price, quotation.quote_date)
        return price

    return after


def results(costing: QuotationCosting, line: QuotationLine, exchange_rate) -> list[dict]:
    """The figures for the line's quantity, then for each quantity break, at the prices
    after the quotation's discount. For a part of a set, see `part_results`."""
    if line.is_part:
        return part_results(costing, line, exchange_rate)
    after = _after_discount(line)
    rows = [figures(costing, line.quantity, after(line.unit_price), exchange_rate)]
    rows += [
        figures(costing, b.quantity, after(b.unit_price), exchange_rate) for b in line.breaks.all()
    ]
    return rows


# --- Saving -----------------------------------------------------------------------------


def _material(quotation: Quotation, data: CostingInput) -> dict:
    on = quotation.quote_date
    sizes = {
        "size_a_mm": _number(data.size_a_mm, "first size", 2, positive=True),
        "size_b_mm": _number(data.size_b_mm, "second size", 2, positive=True),
        "length_mm": _number(data.length_mm, "length", 2, positive=True),
        "cutting_allowance_mm": _number(data.cutting_allowance_mm, "cutting allowance", 2)
        or Decimal("0"),
    }
    entered = _number(data.weight_kg, "weight per piece", 4, positive=True)
    material = data.material
    if material is None:  # the customer supplies the material, or there is none
        return {
            "material": None,
            "material_rate": None,
            "density": None,
            "form": "",
            "entered_weight_kg": None,
            "weight_kg": Decimal("0"),
            **{k: None for k in ("size_a_mm", "size_b_mm", "length_mm")},
            "cutting_allowance_mm": Decimal("0"),
        }
    if not material.is_active:
        raise SalesError(f"Material {material.code} is inactive.")
    rate = costing_rates.material_rate_on(material, on)
    if rate is None:
        raise SalesError(
            f"Material {material.code} has no price per kg on {on:%d/%m/%Y}. "
            "Ask the Accountant to enter one."
        )
    weight = entered
    if weight is None:
        needed = FORMS_BY_SIZE.get(material.form)
        if needed is None or material.density is None:
            raise SalesError(
                f"Enter the weight per piece: the size of material {material.code} "
                "cannot be turned into a weight (its form or density is not set)."
            )
        for key, what in zip(("size_a_mm", "size_b_mm"), needed, strict=False):
            if sizes[key] is None:
                raise SalesError(f"Enter the {what} of the stock, or the weight per piece.")
        if sizes["length_mm"] is None:
            raise SalesError("Enter the length of stock per piece, or the weight per piece.")
        if material.form == Material.Form.TUBE and sizes["size_b_mm"] >= sizes["size_a_mm"]:
            raise SalesError("The inside diameter must be smaller than the outside diameter.")
        weight = stock_weight(
            material.form,
            material.density,
            sizes["size_a_mm"],
            sizes["size_b_mm"],
            sizes["length_mm"],
            sizes["cutting_allowance_mm"],
        )
        if weight == 0:
            raise SalesError("The stock is too small to weigh. Enter the weight per piece.")
    return {
        "material": material,
        "material_rate": rate,
        "density": material.density,
        "form": material.form,
        "entered_weight_kg": entered,
        "weight_kg": weight,
        **sizes,
    }


def _operations(quotation: Quotation, data: CostingInput) -> list[dict]:
    if len(data.operations) > MAX_OPERATIONS:
        raise SalesError(f"At most {MAX_OPERATIONS} operations.")
    rows = []
    for n, op in enumerate(data.operations, start=1):
        where = f"Operation {n}: "
        machine = op.machine
        if not isinstance(machine, Machine):
            raise SalesError(where + "choose the machine.")
        if machine.section.division_id != quotation.division_id or not machine.is_active:
            raise SalesError(
                where + f"machine {machine.code} is not a working machine of "
                f"{quotation.division.code}."
            )
        try:
            minutes = _number(op.minutes, "minutes per piece", 3, positive=True)
        except SalesError as error:
            raise SalesError(where + str(error)) from None
        if minutes is None:
            raise SalesError(where + "enter the minutes per piece.")
        rate = masters.rate_on(machine, quotation.quote_date)
        if rate is None:
            raise SalesError(
                where + f"machine {machine.code} has no hourly rate on "
                f"{quotation.quote_date:%d/%m/%Y}."
            )
        rows.append(
            {
                "seq": n,
                "machine": machine,
                "minutes": minutes,
                "rate": rate,
                "description": (op.description or "").strip()[:100],
            }
        )
    return rows


def _extras(data: CostingInput) -> list[dict]:
    if len(data.extras) > MAX_EXTRAS:
        raise SalesError(f"At most {MAX_EXTRAS} subcontract costs.")
    rows = []
    for n, extra in enumerate(data.extras, start=1):
        where = f"Subcontract cost {n}: "
        description = (extra.description or "").strip()[:100]
        if not description:
            raise SalesError(where + "say what it is, for example heat treatment.")
        try:
            amount = _number(extra.amount, "amount", 2)
        except SalesError as error:
            raise SalesError(where + str(error)) from None
        if amount is None:
            raise SalesError(where + "enter the amount.")
        rows.append(
            {
                "seq": n,
                "description": description,
                "amount": amount,
                "per_order": bool(extra.per_order),
            }
        )
    return rows


def _labour(quotation: Quotation, data: CostingInput) -> list[dict]:
    if len(data.labour) > MAX_LABOUR:
        raise SalesError(f"At most {MAX_LABOUR} labour rows.")
    rows = []
    for n, item in enumerate(data.labour, start=1):
        where = f"Labour {n}: "
        role = item.role
        if not isinstance(role, LabourRole):
            raise SalesError(where + "choose the kind of labour, for example Fitter.")
        if not role.is_active:
            raise SalesError(where + f"labour role {role.code} is inactive.")
        try:
            hours = _number(item.hours, "hours", 3, positive=True, maximum=Decimal("99999"))
        except SalesError as error:
            raise SalesError(where + str(error)) from None
        if hours is None:
            raise SalesError(where + "enter the hours.")
        rate = costing_rates.labour_rate_on(role, quotation.quote_date)
        if rate is None:
            raise SalesError(
                where + f"{role.name} has no hourly rate on {quotation.quote_date:%d/%m/%Y}. "
                "Ask the Accountant to enter one."
            )
        rows.append(
            {
                "seq": n,
                "role": role,
                "hours": hours,
                "rate": rate,
                "per_order": bool(item.per_order),
                "description": (item.description or "").strip()[:100],
            }
        )
    return rows


def _material_items(quotation: Quotation, data: CostingInput) -> list[dict]:
    if len(data.material_items) > MAX_MATERIAL_ITEMS:
        raise SalesError(f"At most {MAX_MATERIAL_ITEMS} material items.")
    supplier_files = {f.pk: f for f in quotation.files.filter(is_supplier_quote=True)}
    rows = []
    for n, item in enumerate(data.material_items, start=1):
        where = f"Material item {n}: "
        description = (item.description or "").strip()[:200]
        if not description:
            raise SalesError(where + "say what it is, for example MS plate.")
        basis = item.price_basis or QuotationCostingMaterialItem.PriceBasis.UNIT
        if basis not in QuotationCostingMaterialItem.PriceBasis.values:
            raise SalesError(where + "the price is per unit or a total for the order.")
        total = basis == QuotationCostingMaterialItem.PriceBasis.TOTAL
        try:
            quantity = _number(item.quantity, "quantity", 3, positive=True)
            unit_cost = _number(item.unit_cost, "total" if total else "unit cost", 2)
        except SalesError as error:
            raise SalesError(where + str(error)) from None
        if quantity is None:
            if not total:
                raise SalesError(where + "enter the quantity.")
            quantity = Decimal("1")  # a total for the order: the quantity is information only
        if unit_cost is None:
            raise SalesError(
                where + ("enter the total for the order." if total else "enter the unit cost.")
            )
        quote_date = item.supplier_quote_date or None
        if isinstance(quote_date, str):
            try:
                quote_date = date.fromisoformat(quote_date)
            except ValueError:
                raise SalesError(where + "the supplier's quotation date is not a date.") from None
        supplier_file = None
        if item.supplier_file:
            supplier_file = supplier_files.get(int(item.supplier_file))
            if supplier_file is None:
                raise SalesError(where + "the supplier's quotation is not one of this quotation's.")
        rows.append(
            {
                "seq": n,
                "description": description,
                "specification": (item.specification or "").strip()[:200],
                "quantity": quantity,
                "unit": (item.unit or "").strip()[:20],
                "unit_cost": unit_cost,
                "per_order": True if total else bool(item.per_order),
                "price_basis": basis,
                "supplier_name": (item.supplier_name or "").strip()[:200],
                "supplier_ref": (item.supplier_ref or "").strip()[:50],
                "supplier_quote_date": quote_date,
                "supplier_file": supplier_file,
            }
        )
    return rows


MACHINING_CLEARED = {
    "size_a_mm": None,
    "size_b_mm": None,
    "length_mm": None,
    "cutting_allowance_mm": Decimal("0"),
    "entered_weight_kg": None,
    "weight_kg": Decimal("0"),
}
MOULDING_CLEARED = {
    "masterbatch": None,
    "masterbatch_rate": None,
    "masterbatch_pct": Decimal("0"),
    "part_weight_g": None,
    "runner_weight_g": None,
    "cavities": None,
    "machine": None,
    "machine_rate": None,
    "cycle_time_s": None,
    "reject_pct": Decimal("0"),
}


def default_method(quotation: Quotation) -> str:
    """Moulding for a division with moulding sections (IM), machining otherwise (WS)."""
    if quotation.division.sections.filter(section_type="moulding").exists():
        return QuotationCosting.Method.MOULDING
    return QuotationCosting.Method.MACHINING


def _priced(material: Material, on, what: str) -> Decimal:
    if not material.is_active:
        raise SalesError(f"{what.capitalize()} {material.code} is inactive.")
    rate = costing_rates.material_rate_on(material, on)
    if rate is None:
        raise SalesError(
            f"{what.capitalize()} {material.code} has no price per kg on {on:%d/%m/%Y}. "
            "Ask the Accountant to enter one."
        )
    return rate


def _moulding_values(quotation: Quotation, data: CostingInput) -> dict:
    """Resin and masterbatch, the part and runner weights, cavities, the press and its cycle
    time, and the expected rejects."""
    on = quotation.quote_date
    resin = data.material
    if resin is None:
        raise SalesError("Choose the resin.")
    if resin.kind == Material.Kind.MASTERBATCH:
        raise SalesError(f"{resin.code} is a masterbatch: choose the resin.")
    if resin.kind == Material.Kind.METAL:
        # Round 10: a metal bar was offered in the resin list.
        raise SalesError(f"{resin.code} is a metal: choose the resin.")
    values = {
        "material": resin,
        "material_rate": _priced(resin, on, "resin"),
        "density": resin.density,
        "form": resin.form,
        **MACHINING_CLEARED,
    }
    part = _number(data.part_weight_g, "part weight", 3, positive=True)
    if part is None:
        raise SalesError("Enter the part weight in grams.")
    runner = _number(data.runner_weight_g, "runner weight", 3)
    cavities = _number(data.cavities, "number of cavities", 0, positive=True, maximum=Decimal(512))
    if cavities is None:
        raise SalesError("Enter the number of cavities of the mould.")
    pct = _number(data.masterbatch_pct, "masterbatch %", 2, maximum=Decimal("100"))
    masterbatch = data.masterbatch
    if masterbatch is not None:
        if masterbatch.kind != Material.Kind.MASTERBATCH:
            raise SalesError(f"{masterbatch.code} is not a masterbatch.")
        if not pct:
            raise SalesError("Enter the masterbatch %, for example 2.")
        mb_rate = _priced(masterbatch, on, "masterbatch")
    elif pct:
        raise SalesError("Choose the masterbatch for the masterbatch %.")
    else:
        mb_rate = None
    machine = data.machine
    if not isinstance(machine, Machine):
        raise SalesError("Choose the moulding machine.")
    if machine.section.division_id != quotation.division_id or not machine.is_active:
        raise SalesError(
            f"Machine {machine.code} is not a working machine of {quotation.division.code}."
        )
    machine_rate = masters.rate_on(machine, on)
    if machine_rate is None:
        raise SalesError(f"Machine {machine.code} has no hourly rate on {on:%d/%m/%Y}.")
    cycle = _number(data.cycle_time_s, "cycle time", 2, positive=True, maximum=Decimal("99999"))
    if cycle is None:
        raise SalesError("Enter the cycle time in seconds.")
    reject = _number(data.reject_pct, "reject %", 2) or Decimal("0")
    if reject >= 100:
        raise SalesError("The reject % must be below 100.")
    return values | {
        "masterbatch": masterbatch,
        "masterbatch_rate": mb_rate,
        "masterbatch_pct": pct or Decimal("0"),
        "part_weight_g": part,
        "runner_weight_g": runner,
        "cavities": int(cavities),
        "machine": machine,
        "machine_rate": machine_rate,
        "cycle_time_s": cycle,
        "reject_pct": reject,
    }


def _packing_and_tooling(data: CostingInput) -> dict:
    packing = _number(data.packing_amount, "packing cost", 2) or Decimal("0")
    per = data.packing_per or QuotationCosting.PackingPer.PIECE
    if per not in QuotationCosting.PackingPer.values:
        raise SalesError("Packing is per piece or per carton.")
    per_carton = None
    if per == QuotationCosting.PackingPer.CARTON:
        per_carton = _number(data.pcs_per_carton, "pieces per carton", 0, positive=True)
        if per_carton is None:
            raise SalesError("Enter how many pieces go in a carton.")
        per_carton = int(per_carton)
    tooling = data.tooling or QuotationCosting.Tooling.NONE
    if tooling not in QuotationCosting.Tooling.values:
        raise SalesError("Choose how the tooling is charged.")
    cost = _number(data.tooling_cost, "tooling cost", 2) or Decimal("0")
    spread = None
    if tooling == QuotationCosting.Tooling.AMORTISED:
        spread = _number(data.tooling_qty, "quantity to spread the tooling over", 3, positive=True)
        if not cost or spread is None:
            raise SalesError(
                "To spread the tooling, enter its cost and the number of pieces to spread it over."
            )
    elif tooling == QuotationCosting.Tooling.NONE:
        cost = Decimal("0")
    return {
        "packing_amount": packing,
        "packing_per": per,
        "pcs_per_carton": per_carton,
        "tooling": tooling,
        "tooling_cost": cost,
        "tooling_qty": spread,
    }


def save(user: User, quotation: Quotation, line_no: int, data: CostingInput) -> QuotationCosting:
    """Record or change the costing of one line of a draft quotation."""
    with audit_context("quotation_costing_saved"), transaction.atomic():
        quotation = Quotation.objects.select_for_update().get(pk=quotation.pk)
        if not can_edit(user, quotation):
            raise SalesError(
                "Only the person who made the quotation changes its costing, while it is a draft."
            )
        line = quotation.lines.filter(line_no=line_no).first()
        if line is None:
            raise SalesError(f"The quotation has no line {line_no}.")
        if line.is_set:
            raise SalesError(
                f"Line {line_no} is a set: cost each of its parts; the set adds them up."
            )
        rates = costing_rates.costing_rate_on(quotation.division, quotation.quote_date)
        if rates is None:
            raise SalesError(
                f"There are no costing rates for {quotation.division.code} on "
                f"{quotation.quote_date:%d/%m/%Y}. Ask the Accountant to enter them."
            )
        method = data.method or default_method(quotation)
        if method not in QuotationCosting.Method.values:
            raise SalesError("Choose machining or moulding costing.")
        if method == QuotationCosting.Method.MOULDING:
            values = _moulding_values(quotation, data)
            operations = []
        else:
            values = _material(quotation, data) | MOULDING_CLEARED
            operations = _operations(quotation, data)
        values |= _packing_and_tooling(data)
        extras = _extras(data)
        labour = _labour(quotation, data)
        items = _material_items(quotation, data)
        pct = Decimal("999.99")
        overhead = _number(data.overhead_pct, "overhead %", 2, maximum=pct)
        margin = _number(data.margin_pct, "margin %", 2, maximum=pct)
        values |= {
            "method": method,
            "rates_date": quotation.quote_date,
            "setup_hours": _number(data.setup_hours, "setup hours", 2, maximum=Decimal("99999"))
            or Decimal("0"),
            "setup_rate": rates.setup_rate,
            "overhead_pct": rates.overhead_pct if overhead is None else overhead,
            "margin_pct": rates.margin_pct if margin is None else margin,
            "notes": (data.notes or "").strip()[:2000],
            "updated_by": user,
            "updated_at": timezone.now(),
        }
        costing, _created = QuotationCosting.objects.update_or_create(line=line, defaults=values)
        costing.operations.all().delete()
        costing.extras.all().delete()
        costing.labour.all().delete()
        costing.material_items.all().delete()
        QuotationCostingOperation.objects.bulk_create(
            QuotationCostingOperation(costing=costing, **op) for op in operations
        )
        QuotationCostingExtra.objects.bulk_create(
            QuotationCostingExtra(costing=costing, **extra) for extra in extras
        )
        QuotationCostingLabour.objects.bulk_create(
            QuotationCostingLabour(costing=costing, **row) for row in labour
        )
        QuotationCostingMaterialItem.objects.bulk_create(
            QuotationCostingMaterialItem(costing=costing, **row) for row in items
        )
        # T5 (testing, 21 Nov 2026): an empty costing would count the line at no cost and hide
        # the "no costing" warning, so the Director would see a margin that isn't real.
        if is_empty(costing, line, quotation.exchange_rate):
            raise SalesError(
                f"Line {line_no}: the costing has no material, operations or other costs. "
                "Enter them, or use Remove costing to leave the line without one."
            )
        # From now on their codes are fixed (rule 9).
        for material in (costing.material, costing.masterbatch):
            if material is not None:
                masters.mark_used(material)
        for machine in {op["machine"] for op in operations} | {costing.machine} - {None}:
            masters.mark_used(machine)
        for role in {row["role"] for row in labour}:
            masters.mark_used(role)
        return costing


def is_empty(costing: QuotationCosting, line: QuotationLine, exchange_rate) -> bool:
    """No cost at all for the line's quantity: no material, time, setup, extras or tooling."""
    first = figures(costing, line.quantity, line.unit_price, exchange_rate)
    return first["cost"] <= 0 and first["tooling"] <= 0


def remove(user: User, quotation: Quotation, line_no: int) -> None:
    with audit_context("quotation_costing_removed"), transaction.atomic():
        quotation = Quotation.objects.select_for_update().get(pk=quotation.pk)
        if not can_edit(user, quotation):
            raise SalesError(
                "Only the person who made the quotation changes its costing, while it is a draft."
            )
        QuotationCosting.objects.filter(line__quotation=quotation, line__line_no=line_no).delete()


# Rounding the price put on the line (owner, 25 Dec 2026: "the unit price should be able to
# round off when it is needed"): to the nearest, or up to, a whole number of these.
ROUND_STEPS = (Decimal("1"), Decimal("5"), Decimal("10"), Decimal("50"), Decimal("100"))
ROUND_MODES = ("nearest", "up")


def round_price(price: Decimal, step, mode: str = "nearest") -> Decimal:
    """`price` rounded to a whole number of `step` (1, 5, 10, 50 or 100), to the nearest
    (a half goes up) or up; never below one step."""
    try:
        step = Decimal(str(step))
    except InvalidOperation:
        step = None
    if step not in ROUND_STEPS:
        raise SalesError("Round to 1, 5, 10, 50 or 100.")
    if mode not in ROUND_MODES:
        raise SalesError("Round to the nearest or up.")
    how = ROUND_CEILING if mode == "up" else ROUND_HALF_UP
    steps = (Decimal(price) / step).quantize(Decimal("1"), how)
    return (max(steps, Decimal("1")) * step).quantize(CENT)


def use_price(
    user: User, quotation: Quotation, line_no: int, quantity, *, round_to=None, mode="nearest"
) -> Quotation:
    """Put the suggested price for one quantity (the line's own, or one of its quantity
    breaks) on the quotation, as the saved costing works it out (owner, 19 Nov 2026: the
    "Use this price" button). The quotation is saved again as usual (taxes, totals); with a
    quotation discount the price before the discount is set, so the net price is the
    suggested one. With `round_to`, the price put on the line (the one the customer reads,
    SSCL included when it is inside the price) is rounded off; the margin shown follows."""
    from . import services

    with transaction.atomic():
        return _use_price(services, user, quotation, line_no, quantity, round_to, mode)


def _use_price(
    services, user: User, quotation: Quotation, line_no: int, quantity, round_to, mode
) -> Quotation:
    quotation = Quotation.objects.select_for_update().get(pk=quotation.pk)
    if not can_edit(user, quotation):
        raise SalesError(
            "Only the person who made the quotation changes its prices, while it is a draft."
        )
    lines = list(quotation.lines.select_related("tax_code").prefetch_related("breaks"))
    line = next((x for x in lines if x.line_no == line_no), None)
    if line is None:
        raise SalesError(f"The quotation has no line {line_no}.")
    if line.is_part:
        raise SalesError(f"Line {line_no} is a part of a set: the set has the price.")
    quantity = _number(quantity, "quantity", 3, positive=True)
    if quantity != line.quantity and quantity not in {b.quantity for b in line.breaks.all()}:
        raise SalesError(f"Line {line_no} has no price for {quantity.normalize():f} pieces.")
    if line.is_set:
        found = set_figures(line, quantity, 0, quotation.exchange_rate)
        if found["uncosted_parts"]:
            missing = ", ".join(str(n) for n in found["uncosted_parts"])
            raise SalesError(f"Save the costing of every part of the set first (line {missing}).")
        suggested = found["suggested_price"]
    else:
        saved = QuotationCosting.objects.filter(line=line).first()
        if saved is None:
            raise SalesError("Save the costing of this line first.")
        suggested = figures(saved, quantity, 0, quotation.exchange_rate)["suggested_price"]
    if quotation.sscl_in_price:
        # The customer's price has SSCL in it (owner, 25 Dec 2026): 1,069.68 → 1,092.41.
        suggested = pricing.with_sscl(line.tax_code, suggested, quotation.quote_date)
    keep = 1 - quotation.discount_pct / HUNDRED
    price = (suggested / keep).quantize(CENT, ROUND_HALF_UP) if keep > 0 else suggested
    if round_to not in (None, ""):
        price = round_price(price, round_to, mode or "nearest")

    inputs = []
    for x in lines:
        own = price if (x.pk == line.pk and x.quantity == quantity) else x.unit_price
        breaks = [
            services.BreakInput(
                quantity=b.quantity,
                unit_price=price if (x.pk == line.pk and b.quantity == quantity) else b.unit_price,
            )
            for b in x.breaks.all()
        ]
        inputs.append(services.line_input(x, unit_price=own, breaks=breaks))
    return services.save(user, quotation, lines=inputs)


# --- What the costing page shows --------------------------------------------------------


def _text(value) -> str | None:
    return None if value is None else str(value)


def _ref(record) -> dict | None:
    return None if record is None else {"id": record.id, "code": record.code, "name": record.name}


def _costing_body(costing: QuotationCosting) -> dict:
    return {
        "rates_date": costing.rates_date,
        "material": None
        if costing.material is None
        else {
            "id": costing.material_id,
            "code": costing.material.code,
            "name": costing.material.name,
        },
        "material_rate": _text(costing.material_rate),
        # Retest round 7: the last price paid for the material's stock item, against the
        # price this costing used.
        "material_last_paid": None
        if costing.material is None
        else costing_rates.last_paid(costing.material, costing.material_rate),
        "density": _text(costing.density),
        "form": costing.form,
        "size_a_mm": _text(costing.size_a_mm),
        "size_b_mm": _text(costing.size_b_mm),
        "length_mm": _text(costing.length_mm),
        "cutting_allowance_mm": str(costing.cutting_allowance_mm),
        "entered_weight_kg": _text(costing.entered_weight_kg),
        "weight_kg": str(costing.weight_kg),
        "setup_hours": str(costing.setup_hours),
        "setup_rate": str(costing.setup_rate),
        "overhead_pct": str(costing.overhead_pct),
        "margin_pct": str(costing.margin_pct),
        "notes": costing.notes,
        "operations": [
            {
                "machine": {"id": op.machine_id, "code": op.machine.code, "name": op.machine.name},
                "description": op.description,
                "minutes": str(op.minutes),
                "rate": str(op.rate),
            }
            for op in costing.operations.select_related("machine")
        ],
        "extras": [
            {"description": e.description, "amount": str(e.amount), "per_order": e.per_order}
            for e in costing.extras.all()
        ],
        "labour": [
            {
                "role": _ref(x.role),
                "description": x.description,
                "hours": str(x.hours),
                "per_order": x.per_order,
                "rate": str(x.rate),
            }
            for x in costing.labour.select_related("role")
        ],
        "material_items": [
            {
                "description": i.description,
                "specification": i.specification,
                "quantity": str(i.quantity),
                "unit": i.unit,
                "unit_cost": str(i.unit_cost),
                "per_order": i.per_order,
                "price_basis": i.price_basis,
                "supplier_name": i.supplier_name,
                "supplier_ref": i.supplier_ref,
                "supplier_quote_date": i.supplier_quote_date,
                "supplier_file": (
                    {"id": i.supplier_file.id, "name": i.supplier_file.file_name}
                    if i.supplier_file
                    else None
                ),
            }
            for i in costing.material_items.select_related("supplier_file")
        ],
        "method": costing.method,
        "masterbatch": _ref(costing.masterbatch),
        "masterbatch_rate": _text(costing.masterbatch_rate),
        "masterbatch_pct": str(costing.masterbatch_pct),
        "part_weight_g": _text(costing.part_weight_g),
        "runner_weight_g": _text(costing.runner_weight_g),
        "cavities": costing.cavities,
        "machine": _ref(costing.machine),
        "machine_rate": _text(costing.machine_rate),
        "cycle_time_s": _text(costing.cycle_time_s),
        "reject_pct": str(costing.reject_pct),
        "packing_amount": str(costing.packing_amount),
        "packing_per": costing.packing_per,
        "pcs_per_carton": costing.pcs_per_carton,
        "tooling": costing.tooling,
        "tooling_cost": str(costing.tooling_cost),
        "tooling_qty": _text(costing.tooling_qty),
        "updated_by": costing.updated_by.full_name,
        "updated_at": costing.updated_at,
    }


def _analysis_configured() -> bool:
    from . import drawing_analysis

    return drawing_analysis.is_configured()


def page(user: User, quotation: Quotation) -> dict:
    """Everything the costing screen needs: each line's costing and results, and, for the
    creator of a draft, the rates in force on the quotation's date to choose from."""
    on = quotation.quote_date
    editable = can_edit(user, quotation)
    body = {
        "quotation_id": quotation.id,
        "number": quotation.number,
        "revision": quotation.revision,
        "division": quotation.division.code,
        "currency": quotation.currency.code,
        "exchange_rate": str(quotation.exchange_rate),
        "quote_date": on,
        "can_edit": editable,
        "sscl_in_price": quotation.sscl_in_price,
        "default_method": default_method(quotation),
        # Workshop quotations from drawings (owner, 24 Dec 2026): Claude is set up on the
        # server (an API key), so the "Suggest from drawing" button can be offered.
        "drawing_analysis": _analysis_configured(),
        # Supplier prices for each enquiry (owner, 25 Dec 2026): the suppliers' quotations
        # attached to this quotation, and the supplier list to pick a name from (one not in
        # the list yet can be typed).
        "supplier_files": [
            {"id": f.id, "name": f.file_name}
            for f in quotation.files.filter(is_supplier_quote=True)
        ],
        "suppliers": list(
            Supplier.objects.filter(is_active=True).order_by("name").values_list("name", flat=True)
        ),
        "defaults": None,
        "materials": [],
        "machines": [],
        "labour_roles": [],
        "lines": [],
    }
    rates = costing_rates.costing_rate_on(quotation.division, on)
    if rates is not None:
        body["defaults"] = {
            "overhead_pct": str(rates.overhead_pct),
            "margin_pct": str(rates.margin_pct),
            "setup_rate": str(rates.setup_rate),
        }
    if editable:
        for material in Material.objects.filter(is_active=True).select_related("stock_item"):
            rate = costing_rates.material_rate_on(material, on)
            if rate is not None:
                body["materials"].append(
                    {
                        "id": material.id,
                        "code": material.code,
                        "name": material.name,
                        "kind": material.kind,
                        "form": material.form,
                        "density": _text(material.density),
                        "rate": str(rate),
                        # Retest round 7: the last price paid for its stock item.
                        "last_paid": costing_rates.last_paid(material, rate),
                    }
                )
        machines = Machine.objects.filter(section__division=quotation.division).exclude(
            status=Machine.Status.RETIRED
        )
        for machine in machines:
            rate = masters.rate_on(machine, on)
            if rate is not None:
                body["machines"].append(
                    {
                        "id": machine.id,
                        "code": machine.code,
                        "name": machine.name,
                        "rate": str(rate),
                    }
                )
        for role in LabourRole.objects.filter(is_active=True):
            rate = costing_rates.labour_rate_on(role, on)
            if rate is not None:
                body["labour_roles"].append(
                    {"id": role.id, "code": role.code, "name": role.name, "rate": str(rate)}
                )
    lines = quotation.lines.prefetch_related("breaks").select_related(
        "costing__material",
        "costing__masterbatch",
        "costing__machine",
        "costing__updated_by",
    )
    by_id = {}
    for line in lines:
        by_id[line.pk] = line
        costing = getattr(line, "costing", None)
        if line.is_part:
            line.set_line = by_id.get(line.set_line_id) or line.set_line
        rows = None
        if line.is_set:
            rows = set_results(line, quotation.exchange_rate)
        elif costing is not None:
            rows = (
                part_results(costing, line, quotation.exchange_rate)
                if line.is_part
                else results(costing, line, quotation.exchange_rate)
            )
        body["lines"].append(
            {
                "line_no": line.line_no,
                "description": line.description,
                "drawing_no": line.drawing_no,
                "quantity": str(line.quantity),
                "unit": line.unit,
                "unit_price": str(line.unit_price),
                "is_tooling": line.is_tooling,
                # Sets (owner, 25 Dec 2026): a set is costed through its parts.
                "is_set": line.is_set,
                "set_line_no": line.set_line.line_no if line.is_part else None,
                "qty_per_set": _text(line.qty_per_set),
                "costing": None if costing is None else _costing_body(costing),
                "results": None
                if rows is None
                else [
                    {
                        key: value if key in ("below_cost", "uncosted_parts") else _text(value)
                        for key, value in row.items()
                    }
                    for row in rows
                ],
            }
        )
    return body
