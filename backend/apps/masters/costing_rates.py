"""Costing rates for quotations (backlog P15-02, spec 5.1, rule 11).

Maintained by the Accountant (Accounting: Manage); seen by sales staff for costing.

- Materials priced per kg from a date (steel, resins, masterbatches).
- Per division from a date: overhead % on direct cost, default margin %, setup rate per hour.
  Machine hourly rates are kept with each machine (P0-09).
- A rate starts today or later, never in the past, so a quotation keeps the rates of its
  date. Once in force a rate cannot be changed or removed (database guard); a rate that has
  not started yet can be removed, with a reason.
"""

from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from apps.core.access import effective_access
from apps.core.audit import audit_context
from apps.core.models import Division, User

from .models import CostingRate, LabourRate, LabourRole, Material, MaterialRate
from .services import MastersError, normalise_code

MATERIAL_TEXT = ("name", "grade", "notes")


def can_manage(user: User) -> bool:
    return effective_access(user).has("accounting", "manage")


def can_view(user: User) -> bool:
    access = effective_access(user)
    return access.has("accounting", "view") or access.has("sales", "view")


def _require_manage(user: User) -> None:
    if not can_manage(user):
        raise MastersError("Only the Accountant maintains costing rates.")


def _decimal(value, what: str, *, places: int, maximum: Decimal) -> Decimal:
    """An exact amount or percentage (rule 1): never a float, at most `places` decimals."""
    try:
        amount = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        raise MastersError(f"The {what} must be a number.") from None
    step = Decimal(1).scaleb(-places)
    if not amount.is_finite() or amount < 0:
        raise MastersError(f"The {what} cannot be negative.")
    if amount != amount.quantize(step):
        raise MastersError(f"The {what} can have at most {places} decimal places.")
    if amount > maximum:
        raise MastersError(f"The {what} is too large.")
    return amount.quantize(step)


def _start_date(effective_from: date) -> None:
    if effective_from < timezone.localdate():
        raise MastersError(
            "A new rate cannot start in the past: quotations already made keep the rate they "
            "had. Choose today or a later date."
        )


def _require_reason(reason: str, doing: str) -> None:
    if not (reason or "").strip():
        raise MastersError(f"Give a reason for {doing}.")


# --- Materials --------------------------------------------------------------------------


def _check_material(values: dict) -> dict:
    cleaned = {}
    for field in MATERIAL_TEXT:
        if field in values:
            cleaned[field] = (values[field] or "").strip()
    if "name" in cleaned and not cleaned["name"]:
        raise MastersError("The material name is required.")
    if "kind" in values:
        if values["kind"] not in Material.Kind.values:
            raise MastersError("Choose the kind of material.")
        cleaned["kind"] = values["kind"]
    if "form" in values:
        if values["form"] not in Material.Form.values:
            raise MastersError("Choose the form of the material.")
        cleaned["form"] = values["form"]
    if "stock_item" in values:
        cleaned["stock_item"] = _stock_item(values["stock_item"])
    if "density" in values:
        density = values["density"]
        if density in (None, ""):
            cleaned["density"] = None
        else:
            cleaned["density"] = _decimal(density, "density", places=3, maximum=Decimal("999.999"))
            if cleaned["density"] == 0:
                raise MastersError("The density must be more than 0, for example 7.850 for steel.")
    return cleaned


def _stock_item(value):
    """The stock item a costing material is bought as, by its code; empty for none. Its unit is
    kg, as the costing price is per kg."""
    from apps.inventory.models import Item

    code = str(value or "").strip().upper()
    if not code:
        return None
    item = Item.objects.filter(code=code).first()
    if item is None:
        raise MastersError(f"There is no stock item {code}.")
    if item.unit != Item.Unit.KG:
        raise MastersError(
            f"Stock item {code} is counted in {item.unit}: link an item kept in kg, as the "
            "costing price is per kg."
        )
    return item


# A costing price more than this % away from the last price paid is pointed out.
PRICE_GAP_PCT = Decimal("10")


def last_paid(material: Material, costing_rate: Decimal | None = None) -> dict | None:
    """The last price paid for the material's stock item (its latest purchase order that left
    draft, in LKR per kg), and how far the costing price is from it."""
    if material.stock_item_id is None:
        return None
    from apps.purchasing.requests import last_line

    line = last_line(material.stock_item, None)
    out = {
        "item": {"code": material.stock_item.code, "name": material.stock_item.name},
        "price": None,
        "order": None,
        "date": None,
        "gap_pct": None,
        "far": False,
    }
    if line is None:
        return out
    price = (line.unit_price * line.order.exchange_rate).quantize(Decimal("0.01"))
    out |= {"price": str(price), "order": line.order.label, "date": line.order.po_date}
    if costing_rate is not None and price > 0:
        gap = ((costing_rate - price) / price * 100).quantize(Decimal("0.1"))
        out |= {"gap_pct": str(gap), "far": abs(gap) > PRICE_GAP_PCT}
    return out


def create_material(user: User, values: dict) -> Material:
    _require_manage(user)
    code = normalise_code(values.get("code", ""), "material")
    cleaned = _check_material(values)
    if not cleaned.get("name") or not cleaned.get("kind"):
        raise MastersError("Give the material's code, name and kind.")
    if Material.objects.filter(code=code).exists():
        raise MastersError(f"There is already a material {code}.")
    with audit_context("material_created"), transaction.atomic():
        return Material.objects.create(code=code, created_by=user, **cleaned)


def update_material(user: User, material: Material, values: dict, reason: str = "") -> Material:
    """Change a material's details or deactivate it. The code never changes."""
    _require_manage(user)
    with transaction.atomic():
        material = Material.objects.select_for_update().get(pk=material.pk)
        cleaned = _check_material(values)
        event = "material_changed"
        if "is_active" in values and bool(values["is_active"]) != material.is_active:
            if not values["is_active"]:
                _require_reason(reason, "deactivating the material")
            material.is_active = bool(values["is_active"])
            event = "material_deactivated" if not material.is_active else "material_reactivated"
        for key, value in cleaned.items():
            setattr(material, key, value)
        with audit_context(event, reason):
            material.save()
        return material


def add_material_rate(
    user: User, material: Material, *, effective_from: date, rate, reason: str = ""
) -> MaterialRate:
    _require_manage(user)
    amount = _decimal(rate, "price per kg", places=2, maximum=Decimal("9999999999999999.99"))
    _start_date(effective_from)
    if not material.is_active:
        raise MastersError(f"Material {material.code} is inactive.")
    with audit_context("material_rate_added", reason), transaction.atomic():
        if MaterialRate.objects.filter(material=material, effective_from=effective_from).exists():
            raise MastersError(
                f"Material {material.code} already has a price from {effective_from}. "
                "Remove that one first if it has not started yet."
            )
        return MaterialRate.objects.create(
            material=material,
            effective_from=effective_from,
            rate=amount,
            reason=reason or "",
            created_by=user,
        )


def remove_material_rate(user: User, rate: MaterialRate, reason: str) -> None:
    _require_manage(user)
    _require_reason(reason, "removing the price")
    if rate.effective_from <= timezone.localdate():
        raise MastersError("This price is already in force and cannot be removed. Add a new one.")
    with audit_context("material_rate_removed", reason), transaction.atomic():
        rate.delete()


def material_rate_on(material: Material, on_date: date) -> Decimal | None:
    """The price per kg in force on a date, or None if none had started."""
    return (
        material.rates.filter(effective_from__lte=on_date)
        .order_by("-effective_from")
        .values_list("rate", flat=True)
        .first()
    )


# --- Division costing rates -------------------------------------------------------------


def add_costing_rate(
    user: User,
    division: Division,
    *,
    effective_from: date,
    overhead_pct,
    margin_pct,
    setup_rate,
    reason: str = "",
) -> CostingRate:
    _require_manage(user)
    values = {
        "overhead_pct": _decimal(overhead_pct, "overhead %", places=2, maximum=Decimal("999.99")),
        "margin_pct": _decimal(margin_pct, "margin %", places=2, maximum=Decimal("999.99")),
        "setup_rate": _decimal(
            setup_rate, "setup rate", places=2, maximum=Decimal("9999999999999999.99")
        ),
    }
    _start_date(effective_from)
    with audit_context("costing_rate_added", reason), transaction.atomic():
        if CostingRate.objects.filter(division=division, effective_from=effective_from).exists():
            raise MastersError(
                f"{division.code} already has costing rates from {effective_from}. "
                "Remove those first if they have not started yet."
            )
        return CostingRate.objects.create(
            division=division,
            effective_from=effective_from,
            reason=reason or "",
            created_by=user,
            **values,
        )


def remove_costing_rate(user: User, rate: CostingRate, reason: str) -> None:
    _require_manage(user)
    _require_reason(reason, "removing the costing rates")
    if rate.effective_from <= timezone.localdate():
        raise MastersError(
            "These rates are already in force and cannot be removed. Add new ones instead."
        )
    with audit_context("costing_rate_removed", reason), transaction.atomic():
        rate.delete()


def costing_rate_on(division: Division, on_date: date) -> CostingRate | None:
    """The division's costing rates in force on a date, or None if none had started."""
    return (
        division.costing_rates.filter(effective_from__lte=on_date)
        .order_by("-effective_from")
        .first()
    )


# --- Labour roles and their hourly rates (owner, 24 Dec 2026) ---------------------------


def create_labour_role(user: User, values: dict) -> LabourRole:
    _require_manage(user)
    code = normalise_code(values.get("code", ""), "labour role")
    name = (values.get("name") or "").strip()[:100]
    if not name:
        raise MastersError("Give the labour role's name, for example Fitter.")
    if LabourRole.objects.filter(code=code).exists():
        raise MastersError(f"There is already a labour role {code}.")
    with audit_context("labour_role_created"), transaction.atomic():
        return LabourRole.objects.create(
            code=code, name=name, notes=(values.get("notes") or "").strip(), created_by=user
        )


def update_labour_role(user: User, role: LabourRole, values: dict, reason: str = "") -> LabourRole:
    """Change a role's name or notes, or deactivate it. The code never changes."""
    _require_manage(user)
    with transaction.atomic():
        role = LabourRole.objects.select_for_update().get(pk=role.pk)
        event = "labour_role_changed"
        if "name" in values:
            name = (values["name"] or "").strip()[:100]
            if not name:
                raise MastersError("The labour role's name is required.")
            role.name = name
        if "notes" in values:
            role.notes = (values["notes"] or "").strip()
        if "is_active" in values and bool(values["is_active"]) != role.is_active:
            if not values["is_active"]:
                _require_reason(reason, "deactivating the labour role")
            role.is_active = bool(values["is_active"])
            event = "labour_role_deactivated" if not role.is_active else "labour_role_reactivated"
        with audit_context(event, reason):
            role.save()
        return role


def add_labour_rate(
    user: User, role: LabourRole, *, effective_from: date, rate, reason: str = ""
) -> LabourRate:
    _require_manage(user)
    amount = _decimal(rate, "hourly rate", places=2, maximum=Decimal("9999999999999999.99"))
    _start_date(effective_from)
    if not role.is_active:
        raise MastersError(f"Labour role {role.code} is inactive.")
    with audit_context("labour_rate_added", reason), transaction.atomic():
        if LabourRate.objects.filter(role=role, effective_from=effective_from).exists():
            raise MastersError(
                f"Labour role {role.code} already has a rate from {effective_from}. "
                "Remove that one first if it has not started yet."
            )
        return LabourRate.objects.create(
            role=role,
            effective_from=effective_from,
            rate=amount,
            reason=reason or "",
            created_by=user,
        )


def remove_labour_rate(user: User, rate: LabourRate, reason: str) -> None:
    _require_manage(user)
    _require_reason(reason, "removing the rate")
    if rate.effective_from <= timezone.localdate():
        raise MastersError("This rate is already in force and cannot be removed. Add a new one.")
    with audit_context("labour_rate_removed", reason), transaction.atomic():
        rate.delete()


def labour_rate_on(role: LabourRole, on_date: date) -> Decimal | None:
    """The hourly rate in force on a date, or None if none had started."""
    return (
        role.rates.filter(effective_from__lte=on_date)
        .order_by("-effective_from")
        .values_list("rate", flat=True)
        .first()
    )
