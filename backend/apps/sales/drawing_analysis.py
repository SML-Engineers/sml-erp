"""Workshop quotations from drawings (owner, 24 Dec 2026).

Claude reads the customer's drawings of a quotation line (PDF, JPG or PNG) together with the
workshop's machines (their sizes, what they do and their hourly rates on the quotation's
date), the labour roles and their rates, and the material already entered, and proposes how
the part would be made: the operations in order, the machine for each, setup hours and
minutes per piece, and fitters' and other labour hours. It also lists what it assumed and
what to ask the customer.

It is only a proposal. Nothing is saved to the costing here: the quotation maker loads it
into the costing page, checks and changes it, and saves the costing as usual, so every
figure on a quotation is one a person has accepted. Claude never sees or sets a price; the
costing works the price out from the rate tables (rule 11).

DWG and DXF files cannot be read by Claude: they are listed as skipped, and the person is
asked to attach a PDF printed from the drawing program as well.

Each analysis is kept (DrawingAnalysis) with the files read, the answer and the tokens used,
and is never changed once finished (database guard). Nothing is sent unless the server has
an ANTHROPIC_API_KEY.
"""

import base64
import json
import logging
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from pydantic import BaseModel, Field

from apps.core.audit import audit_context
from apps.core.models import User
from apps.masters import costing_rates
from apps.masters import services as masters
from apps.masters.models import LabourRole, Machine, Material, Section

from . import costing
from .models import DrawingAnalysis, Quotation, QuotationCosting, QuotationFile
from .services import SalesError, can_edit

log = logging.getLogger(__name__)

READABLE = {"application/pdf": "document", "image/jpeg": "image", "image/png": "image"}
# The API takes at most 32 MB a request; base64 makes files a third larger.
MAX_SEND_BYTES = 22 * 1024 * 1024
MAX_INSTRUCTIONS = 2000
# An analysis still "working" after this long is taken as lost (the worker stopped).
DESCRIPTION_LENGTH = 100  # the costing's operation and labour descriptions
STALE_MINUTES = 15
STOCK_KINDS = (Material.Kind.METAL, Material.Kind.OTHER)
QTY = Decimal("0.001")
MAX_PER_LINE_PER_DAY = 10
FALLBACK_BETA = "server-side-fallback-2026-07-01"


# --- What Claude answers (structured output) ---------------------------------------------
# Numbers come back as text and are read as exact decimals (rule 1: never a float).


class PartSummary(BaseModel):
    description: str = Field(description="What the part is, in a few words.")
    material: str = Field(description="Material and grade shown on the drawing, or 'not shown'.")
    overall_size: str = Field(
        description="Largest finished sizes in mm, e.g. 'dia 120 x 250 long'."
    )
    critical_features: str = Field(
        description="Tight tolerances, fits, surface finish, threads, heat treatment."
    )


class ProposedOperation(BaseModel):
    machine_code: str = Field(description="Code of one of the listed machines, exactly as given.")
    description: str = Field(
        description="What is done, at most 90 characters, e.g. 'Face, turn OD 80h7, chamfer'."
    )
    setup_hours: str = Field(
        description="Setup hours for this operation, once per order, e.g. '0.5'."
    )
    minutes_per_piece: str = Field(description="Machining minutes per piece, e.g. '12.5'.")
    reason: str = Field(description="Why this machine, and how the time was estimated.")


class ProposedLabour(BaseModel):
    role_code: str = Field(description="Code of one of the listed labour roles, exactly as given.")
    description: str = Field(
        description="The work, at most 90 characters, e.g. 'Deburr and fit bearings'."
    )
    hours: str = Field(description="Hours, e.g. '0.25'.")
    per_order: bool = Field(description="True if the hours are for the whole order, not per piece.")


class ProposedMaterial(BaseModel):
    kind: str = Field(
        description="'stock' for raw material cut from bar, plate or tube; 'part' for a "
        "bought-in part such as a bolt or bearing."
    )
    material_code: str = Field(
        description="For stock: code of one of the listed materials that matches the "
        "drawing, exactly as given; empty if none matches. Empty for a part."
    )
    description: str = Field(description="What it is, e.g. 'MS round bar' or 'Bolt M10 x 30'.")
    grade: str = Field(description="Grade or standard if known, e.g. 'EN8', else empty.")
    stock_form: str = Field(
        description="For stock: round_bar, hex_bar, flat_bar, plate or tube. Empty for a part."
    )
    size_a_mm: str = Field(
        description="For stock: bar diameter, size across flats, width, or tube outside "
        "diameter, in mm, the standard stock size the part is cut from."
    )
    size_b_mm: str = Field(
        description="For stock: thickness (flat bar, plate) or tube inside diameter in mm; "
        "empty otherwise."
    )
    length_mm: str = Field(
        description="For stock: length of stock used for one piece, in mm, without the "
        "cutting allowance. For several pieces cut from one length, give the share per piece."
    )
    cutting_allowance_mm: str = Field(
        description="For stock: saw cut and facing allowance per piece in mm, e.g. '3'."
    )
    weight_kg: str = Field(
        description="For stock: your estimate of the weight of stock per piece in kg, "
        "including the allowance (used only when the material is not listed)."
    )
    quantity: str = Field(description="For a part: how many per piece made, e.g. '4'.")
    unit: str = Field(description="For a part: the unit, e.g. 'nos'.")
    per_order: bool = Field(
        description="True if the quantity is for the whole order, not per piece."
    )


class Proposal(BaseModel):
    summary: str = Field(description="Two or three sentences on how the part would be made.")
    part: PartSummary
    operations: list[ProposedOperation]
    labour: list[ProposedLabour]
    materials: list[ProposedMaterial]
    labour_without_role: list[str] = Field(
        description="Work that needs labour (e.g. welding) but has no listed labour role, "
        "each with a rough time, e.g. 'Weld pin to head: about 3 min per piece'."
    )
    assumptions: list[str] = Field(description="Everything assumed that the drawing does not say.")
    questions: list[str] = Field(description="Questions to ask the customer before quoting.")
    warnings: list[str] = Field(
        description="Anything the workshop cannot do with the listed machines, or risky."
    )


SYSTEM = """You are an experienced machining estimator at SML Engineers, a jobbing machine \
shop in Sri Lanka. You prepare the process plan behind a quotation from a customer's \
drawing: the operations in order, the machine for each, the setup time and the machining \
time per piece, and any fitter or other labour time.

Rules:
- Use only the machines and labour roles listed, by their exact codes. The machines listed are \
the ones the quotation maker chose for this job (machines_chosen_for_this_job). If an \
operation needs a kind of machine that is not listed, leave it out and say so in the \
warnings; never put it on a different kind of machine instead. Choose a machine only \
if the part (or the stock it is cut from) fits within its stated maximum sizes; if a size is \
not stated, say in the assumptions that you assumed it fits. If no listed machine can do an \
operation, leave it out and say so in the warnings (it may need a subcontractor).
- Estimate realistic times for a small jobbing shop with manual and CNC machines, for the \
quantity given: setup once per order for each operation, minutes per piece for cutting time \
plus loading, measuring and unloading.
- Do not include material, prices or rates in your times. Never quote a price.
- List the material: the raw stock each part is cut from (a standard stock size a little \
larger than the finished size, the length per piece and a cutting allowance), and any \
bought-in parts. Use a listed material's code when one matches; otherwise leave the code \
empty and estimate the weight. Do not list material the customer supplies or stock already entered \
in material_entered.
- Fitting, deburring, assembly, welding or marking out that is not machine time goes under \
labour with the right role. Work that needs a role that is not listed goes in \
labour_without_role, not in the labour list.
- Read dimensions, tolerances, surface finish, threads, material and notes from the drawing. \
When the drawing is unclear or something is missing, state your assumption and add a \
question for the customer.
- Give numbers as plain decimals in text, such as "0.5" or "12", with no units.
- Keep each operation and labour description short, at most 90 characters; put any \
detail in the reason.
- Write in plain English for a sales person who is not an engineer."""


# --- Starting an analysis ----------------------------------------------------------------


def is_configured() -> bool:
    return bool(getattr(settings, "ANTHROPIC_API_KEY", ""))


def _line_files(quotation: Quotation, line_no: int) -> list[QuotationFile]:
    """The line's own drawings, then the files attached to the whole quotation."""
    drawings = quotation.files.filter(is_supplier_quote=False)  # never a supplier's quotation
    files = list(drawings.filter(line_no=line_no))
    files += list(drawings.filter(line_no__isnull=True))
    return files


def _split(files: list[QuotationFile]) -> tuple[list[QuotationFile], list[dict]]:
    readable, skipped, total = [], [], 0
    for f in files:
        if f.content_type not in READABLE:
            skipped.append(
                {
                    "file": f.file_name,
                    "reason": "Claude cannot read DWG or DXF drawings. Attach a PDF printed "
                    "from the drawing program as well.",
                }
            )
            continue
        if total + f.size > MAX_SEND_BYTES:
            skipped.append(
                {"file": f.file_name, "reason": "Left out: the drawings together are too large."}
            )
            continue
        total += f.size
        readable.append(f)
    return readable, skipped


# --- The machines for the job (owner, 25 Dec 2026) -----------------------------------------
# The maker says which machines this job may use: CNC only, manual only or either, and
# optionally particular sections (Manual Lathe, CNC EDM...). Claude is offered only those, and
# a proposal naming any other machine is cut back to them, with a warning.

ANY = "any"
CONTROLS = {ANY: "", "cnc": Section.Category.CNC, "manual": Section.Category.MANUAL}


def _working_machines(quotation: Quotation) -> list[Machine]:
    """The division's machines that are not retired and have an hourly rate on the quote date."""
    on = quotation.quote_date
    return [
        m
        for m in Machine.objects.filter(section__division=quotation.division)
        .exclude(status=Machine.Status.RETIRED)
        .select_related("section")
        .order_by("code")
        if masters.rate_on(m, on) is not None
    ]


def sections(quotation: Quotation) -> list[dict]:
    """The sections the maker can choose from: those with a working machine with a rate. An
    empty category means the section is not yet set as CNC or manual (Settings, Factory)."""
    found = {}
    for m in _working_machines(quotation):
        s = m.section
        found.setdefault(s.id, {"id": s.id, "name": s.name, "category": s.category})
    return sorted(found.values(), key=lambda s: s["name"].lower())


def _allowed(machine: Machine, choice: dict | None) -> bool:
    choice = choice or {}
    ids = {s["id"] for s in choice.get("sections") or []}
    if ids and machine.section_id not in ids:
        return False
    control = choice.get("control") or ANY
    return control == ANY or machine.section.category == CONTROLS[control]


def choose(quotation: Quotation, control: str = ANY, section_ids=()) -> dict:
    """Check the maker's choice of machines and return it as saved with the reading. Refuses a
    choice no working machine meets, instead of letting Claude pick a wrong one."""
    control = (control or ANY).strip().lower()
    if control not in CONTROLS:
        raise SalesError("Choose CNC machines, manual machines or either.")
    available = {s["id"]: s for s in sections(quotation)}
    chosen = []
    for raw in section_ids or ():
        try:
            section = available[int(raw)]
        except (KeyError, TypeError, ValueError):
            raise SalesError(
                "Choose machine types from the list: a section of this division with a "
                "working machine that has an hourly rate."
            ) from None
        if section in chosen:
            continue
        if control != ANY and section["category"] != CONTROLS[control]:
            kind = (
                "not set as CNC or manual"
                if not section["category"]
                else (f"a {Section.Category(section['category']).label} section")
            )
            raise SalesError(
                f"{section['name']} is {kind}, so it cannot be used with "
                f"{'CNC' if control == 'cnc' else 'manual'} machines only. Untick it, choose "
                "either, or correct the section in Settings, Factory."
            )
        chosen.append(section)
    choice = {"control": control, "sections": chosen}
    if not any(_allowed(m, choice) for m in _working_machines(quotation)):
        raise SalesError(
            "No working machine with an hourly rate matches the machines chosen for this job. "
            "Choose other machines, or check the sections' CNC or manual setting in "
            "Settings, Factory."
        )
    return choice


def describe(choice: dict | None) -> str:
    """The choice in words, for Claude and for the page."""
    choice = choice or {}
    control = choice.get("control") or ANY
    kinds = {
        ANY: "CNC or manual machines",
        "cnc": "CNC machines only",
        "manual": "manual machines only",
    }
    text = kinds[control]
    names = [s["name"] for s in choice.get("sections") or []]
    if names:
        text += "; only these machine types: " + ", ".join(names)
    return text


def start(
    user: User,
    quotation: Quotation,
    line_no: int,
    instructions: str = "",
    control: str = ANY,
    section_ids=(),
) -> DrawingAnalysis:
    """Ask Claude to read the drawings of one line. Returns the analysis, working; the result
    arrives a minute or two later (background job)."""
    if not is_configured():
        raise SalesError(
            "Suggestions from drawings are not set up: the server has no Claude API key. "
            "Ask the administrator."
        )
    with audit_context("drawing_analysis_requested"), transaction.atomic():
        quotation = Quotation.objects.select_for_update().get(pk=quotation.pk)
        if not can_edit(user, quotation):
            raise SalesError(
                "Only the person who made the quotation asks for suggestions, while it is a draft."
            )
        if costing.default_method(quotation) != QuotationCosting.Method.MACHINING:
            raise SalesError("Suggestions from drawings are for workshop (machining) quotations.")
        if not quotation.lines.filter(line_no=line_no).exists():
            raise SalesError(f"The quotation has no line {line_no}.")
        mine = quotation.drawing_analyses.filter(line_no=line_no)
        stale = timezone.now() - timedelta(minutes=STALE_MINUTES)
        if mine.filter(status=DrawingAnalysis.Status.PENDING, requested_at__gte=stale).exists():
            raise SalesError(
                f"Claude is still reading the drawings of line {line_no}. Wait a moment."
            )
        today = timezone.localdate()
        if mine.filter(requested_at__date=today).count() >= MAX_PER_LINE_PER_DAY:
            raise SalesError(
                f"Line {line_no} has had {MAX_PER_LINE_PER_DAY} suggestions today. "
                "Try again tomorrow."
            )
        choice = choose(quotation, control, section_ids)
        readable, skipped = _split(_line_files(quotation, line_no))
        if not readable:
            raise SalesError(
                f"Attach the drawing of line {line_no} as a PDF, JPG or PNG first. "
                "Claude cannot read DWG or DXF files: print them to PDF."
            )
        analysis = DrawingAnalysis.objects.create(
            quotation=quotation,
            line_no=line_no,
            model_name=settings.DRAWING_ANALYSIS_MODEL,
            instructions=(instructions or "").strip()[:MAX_INSTRUCTIONS],
            files=[{"id": f.id, "file": f.file_name} for f in readable],
            skipped=skipped,
            machine_choice=choice,
            requested_by=user,
        )
        from .tasks import analyse_drawing

        transaction.on_commit(lambda: analyse_drawing.delay(analysis.id))
        return analysis


# --- Running it (background job) ---------------------------------------------------------


def _size(value) -> str:
    return "not stated" if value is None else f"{value.normalize():f} mm"


def context(quotation: Quotation, line_no: int, choice: dict | None = None) -> dict:
    """The facts Claude plans from: the line, the costing entered so far, the division's
    working machines with their sizes and rates, and the labour roles with their rates, all on
    the quotation's date."""
    on = quotation.quote_date
    line = quotation.lines.get(line_no=line_no)
    machines = []
    for m in _working_machines(quotation):
        if not _allowed(m, choice):
            continue
        machines.append(
            {
                "code": m.code,
                "name": m.name,
                "section": m.section.name,
                "kind": m.section.get_category_display() if m.section.category else "",
                "max_diameter": _size(m.max_diameter_mm),
                "max_length": _size(m.max_length_mm),
                "max_width": _size(m.max_width_mm),
                "max_height_or_thickness": _size(m.max_height_mm),
                "capabilities": m.capabilities or "",
                "under_maintenance": m.status == Machine.Status.MAINTENANCE,
            }
        )
    roles = [
        {"code": r.code, "name": r.name, "notes": r.notes}
        for r in LabourRole.objects.filter(is_active=True)
        if costing_rates.labour_rate_on(r, on) is not None
    ]
    materials = [
        {
            "code": m.code,
            "name": m.name,
            "form": m.get_form_display(),
            "grade": m.grade,
        }
        for m in Material.objects.filter(is_active=True, kind__in=STOCK_KINDS).order_by("code")
        if costing_rates.material_rate_on(m, on) is not None
    ]
    material = {}
    saved = QuotationCosting.objects.filter(line=line).first()
    if saved is not None:
        if saved.material is not None:
            material["stock"] = {
                "material": f"{saved.material.code} {saved.material.name}",
                "form": saved.form,
                "size_a_mm": str(saved.size_a_mm or ""),
                "size_b_mm": str(saved.size_b_mm or ""),
                "length_mm": str(saved.length_mm or ""),
            }
        material["items"] = [
            f"{i.quantity.normalize():f} {i.unit} {i.description} {i.specification}".strip()
            for i in saved.material_items.all()
        ]
    return {
        "line": {
            "description": line.description,
            "drawing_no": line.drawing_no,
            "drawing_rev": line.drawing_rev,
            "quantity": f"{line.quantity.normalize():f}",
            "unit": line.unit,
        },
        "material_entered": material,
        "machines_chosen_for_this_job": describe(choice),
        "machines": machines,
        "labour_roles": roles,
        "materials": materials,
    }


def _content(analysis: DrawingAnalysis, facts: dict) -> list[dict]:
    blocks = []
    for ref in analysis.files:
        record = QuotationFile.objects.filter(pk=ref["id"]).first()
        if record is None:
            continue
        with record.file.open("rb") as handle:
            data = base64.standard_b64encode(handle.read()).decode("ascii")
        kind = READABLE[record.content_type]
        blocks.append(
            {
                "type": kind,
                "source": {"type": "base64", "media_type": record.content_type, "data": data},
            }
        )
    text = (
        "Plan the machining of this quotation line from the attached drawing(s).\n\n"
        f"<facts>\n{json.dumps(facts, indent=1, ensure_ascii=False)}\n</facts>"
    )
    if analysis.instructions:
        text += f"\n\nNotes from the quotation maker:\n{analysis.instructions}"
    blocks.append({"type": "text", "text": text})
    return blocks


def call_claude(analysis: DrawingAnalysis, facts: dict):
    """One request to Claude; returns (proposal as a dict, input tokens, output tokens).
    Kept separate so tests replace it and never reach the internet."""
    import anthropic

    client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
    response = client.beta.messages.parse(
        model=analysis.model_name,
        max_tokens=16000,
        system=SYSTEM,
        output_config={"effort": "high"},
        output_format=Proposal,
        # If Claude declines (a safety classifier, rarely), another model answers instead.
        betas=[FALLBACK_BETA],
        fallbacks="default",
        messages=[{"role": "user", "content": _content(analysis, facts)}],
    )
    if response.stop_reason == "refusal":
        raise SalesError("Claude declined to read this drawing.")
    if response.stop_reason != "end_turn" or response.parsed_output is None:
        raise SalesError(f"Claude did not finish its answer ({response.stop_reason}). Try again.")
    usage = response.usage
    return response.parsed_output.model_dump(), usage.input_tokens, usage.output_tokens


def _short(text: str) -> str:
    """Fit a description into the costing's 100 characters, cut at a word, not mid-word."""
    if len(text) <= DESCRIPTION_LENGTH:
        return text
    cut = text[: DESCRIPTION_LENGTH - 1]
    if " " in cut:
        cut = cut[: cut.rindex(" ")]
    return cut.rstrip(" ,;:-") + "…"


def _decimal(value, places: int) -> Decimal | None:
    try:
        number = Decimal(str(value).strip().replace(",", ""))
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or number < 0 or number > 99999:
        return None
    return number.quantize(Decimal(1).scaleb(-places))


def check(quotation: Quotation, proposal: dict, choice: dict | None = None) -> dict:
    """Keep only what the costing can use: known machines and roles, exact positive numbers.
    Everything left out is said in the warnings, so nothing disappears silently."""
    on = quotation.quote_date
    warnings = list(proposal.get("warnings") or [])
    machines = {
        m.code: m
        for m in Machine.objects.filter(section__division=quotation.division)
        .exclude(status=Machine.Status.RETIRED)
        .select_related("section")
    }
    roles = {r.code: r for r in LabourRole.objects.filter(is_active=True)}
    operations, setup_total = [], Decimal("0.00")
    for n, op in enumerate(proposal.get("operations") or [], start=1):
        code = str(op.get("machine_code", "")).strip().upper()
        machine = machines.get(code)
        minutes = _decimal(op.get("minutes_per_piece"), 3)
        setup = _decimal(op.get("setup_hours"), 2) or Decimal("0.00")
        if machine is not None and not _allowed(machine, choice):
            warnings.append(
                f'Operation {n} ("{op.get("description", "")}") named machine {code}, which '
                f"is not among the machines chosen for this job ({describe(choice)}): left out."
            )
            continue
        if machine is None or masters.rate_on(machine, on) is None:
            warnings.append(
                f'Operation {n} ("{op.get("description", "")}") named machine '
                f"{code or 'none'}, which is not a working machine with a rate: "
                "left out."
            )
            continue
        if not minutes:
            warnings.append(f"Operation {n} on {code} had no usable minutes per piece: left out.")
            continue
        setup_total += setup
        description = str(op.get("description", "")).strip()
        reason = str(op.get("reason", "")).strip()
        if len(description) > DESCRIPTION_LENGTH:
            # The costing keeps 100 characters; the whole text stays in the reason.
            reason = f"{description}. {reason}" if reason else description
        operations.append(
            {
                "machine": {"id": machine.id, "code": machine.code, "name": machine.name},
                "description": _short(description),
                "setup_hours": str(setup),
                "minutes": str(minutes),
                "reason": reason[:1000],
            }
        )
    labour = []
    for n, row in enumerate(proposal.get("labour") or [], start=1):
        code = str(row.get("role_code", "")).strip().upper()
        role = roles.get(code)
        hours = _decimal(row.get("hours"), 3)
        if role is None or costing_rates.labour_rate_on(role, on) is None:
            warnings.append(f"Labour {n} named role {code or 'none'}, which has no rate: left out.")
            continue
        if not hours:
            warnings.append(f"Labour {n} ({role.name}) had no usable hours: left out.")
            continue
        labour.append(
            {
                "role": {"id": role.id, "code": role.code, "name": role.name},
                "description": _short(str(row.get("description", "")).strip()),
                "hours": str(hours),
                "per_order": bool(row.get("per_order")),
            }
        )
    materials = _materials(quotation, proposal.get("materials") or [], warnings)
    return {
        "summary": str(proposal.get("summary", "")),
        "part": proposal.get("part") or {},
        "operations": operations,
        "setup_hours": str(setup_total),
        "labour": labour,
        "materials": materials,
        "labour_without_role": [str(x) for x in proposal.get("labour_without_role") or []],
        "assumptions": [str(x) for x in proposal.get("assumptions") or []],
        "questions": [str(x) for x in proposal.get("questions") or []],
        "warnings": [str(x) for x in warnings],
    }


def _materials(quotation: Quotation, proposed: list, warnings: list) -> list[dict]:
    """Material items for the costing. The weight of stock is worked out here from its size,
    the material's density and the cutting allowance. The unit cost is left empty for the maker
    to enter from the supplier's quotation for this enquiry (owner, 25 Dec 2026); a Costing
    rates price per kg is given only as a reference. Claude never sets a price, and the costing
    cannot be saved until every price is filled in."""
    on = quotation.quote_date
    known = {m.code: m for m in Material.objects.filter(is_active=True)}
    items = []
    for n, row in enumerate(proposed[: costing.MAX_MATERIAL_ITEMS], start=1):
        description = _short(str(row.get("description", "")).strip()) or f"Material {n}"
        grade = str(row.get("grade", "")).strip()
        per_order = bool(row.get("per_order"))
        if str(row.get("kind", "")).strip().lower() != "stock":
            quantity = _decimal(row.get("quantity"), 3)
            if not quantity:
                warnings.append(f'Material {n} ("{description}") had no usable quantity: left out.')
                continue
            items.append(
                {
                    "description": description,
                    "specification": grade[:200],
                    "quantity": str(quantity),
                    "unit": str(row.get("unit", "")).strip()[:20] or "nos",
                    "unit_cost": "",
                    "per_order": per_order,
                    "reference_cost": "",
                    "note": "Enter the price from the supplier's quotation for this enquiry.",
                }
            )
            continue
        material = known.get(str(row.get("material_code", "")).strip().upper())
        rate = costing_rates.material_rate_on(material, on) if material else None
        form = material.form if material else str(row.get("stock_form", "")).strip().lower()
        a = _decimal(row.get("size_a_mm"), 2)
        b = _decimal(row.get("size_b_mm"), 2)
        length = _decimal(row.get("length_mm"), 2)
        allowance = _decimal(row.get("cutting_allowance_mm"), 2) or Decimal("0.00")
        needed = costing.FORMS_BY_SIZE.get(form, ())
        weight, worked_out = None, False
        sizes_ok = a and length and (len(needed) < 2 or b)
        if material and material.density and needed and sizes_ok:
            if form != Material.Form.TUBE or b < a:
                weight = costing.stock_weight(form, material.density, a, b, length, allowance)
                worked_out = True
        if not weight:
            weight = _decimal(row.get("weight_kg"), 4)
        if not weight:
            warnings.append(
                f'Material {n} ("{description}") had no usable size or weight: left out.'
            )
            continue
        quantity = max(weight.quantize(QTY), QTY)
        size = " x ".join(f"{x.normalize():f}" for x in (a, b) if x)
        spec = ", ".join(
            x
            for x in (
                dict(Material.Form.choices).get(form, ""),
                f"{size} mm" if size else "",
                f"{(length + allowance).normalize():f} mm long per piece"
                + (f" (with {allowance.normalize():f} mm cutting allowance)" if allowance else "")
                if length
                else "",
                grade or (material.grade if material else ""),
            )
            if x
        )
        # Owner, 25 Dec 2026: raw material is priced from the suppliers' quotations for each
        # enquiry, so the maker enters that price. A Costing rates price is shown only as a
        # reference, never filled in.
        note = "Enter the price from the supplier's quotation for this enquiry."
        if rate is not None:
            note += (
                f" For reference, Costing rates has LKR {rate:,.2f} per kg for {material.code}"
                " (not a supplier quotation for this enquiry)."
            )
        if not worked_out:
            note += " Weight estimated by Claude: check it."
        items.append(
            {
                "description": (f"{material.code} {material.name}" if material else description)[
                    :200
                ],
                "specification": spec[:200],
                "quantity": str(quantity),
                "unit": "kg",
                "unit_cost": "",
                "reference_cost": str(rate) if rate is not None else "",
                "per_order": per_order,
                "note": note,
            }
        )
    return items


def run(analysis_id: int) -> None:
    """The background job: read the drawings and record the proposal or the failure."""
    analysis = DrawingAnalysis.objects.select_related("quotation").get(pk=analysis_id)
    if analysis.status != DrawingAnalysis.Status.PENDING:
        return
    quotation = analysis.quotation
    values = {"finished_at": timezone.now()}
    try:
        facts = context(quotation, analysis.line_no, analysis.machine_choice)
        proposal, tokens_in, tokens_out = call_claude(analysis, facts)
        values |= {
            "status": DrawingAnalysis.Status.DONE,
            "result": check(quotation, proposal, analysis.machine_choice),
            "input_tokens": tokens_in,
            "output_tokens": tokens_out,
        }
    except SalesError as error:
        values |= {"status": DrawingAnalysis.Status.FAILED, "error": str(error)}
    except Exception as error:  # noqa: BLE001 - any failure is shown to the person, not lost
        log.exception("Drawing analysis %s failed", analysis_id)
        values |= {"status": DrawingAnalysis.Status.FAILED, "error": _plain(error)}
    with audit_context("drawing_analysis_finished"), transaction.atomic():
        DrawingAnalysis.objects.filter(
            pk=analysis.pk, status=DrawingAnalysis.Status.PENDING
        ).update(**values)


def _plain(error: Exception) -> str:
    """A failure in words a sales person can act on."""
    name = type(error).__name__
    if name == "AuthenticationError":
        return "The server's Claude API key was refused. Ask the administrator to check it."
    if name in ("RateLimitError", "InternalServerError", "APIConnectionError", "APITimeoutError"):
        return "Claude could not be reached just now. Try again in a few minutes."
    if name == "BadRequestError":
        return "Claude could not read these files. Try a smaller PDF or a clear picture."
    return "Something went wrong while Claude read the drawings. Try again."


# --- Showing it ---------------------------------------------------------------------------


def body(analysis: DrawingAnalysis) -> dict:
    stale = (
        analysis.status == DrawingAnalysis.Status.PENDING
        and analysis.requested_at < timezone.now() - timedelta(minutes=STALE_MINUTES)
    )
    return {
        "id": analysis.id,
        "line_no": analysis.line_no,
        "status": "failed" if stale else analysis.status,
        "error": "No answer came back. Try again." if stale else analysis.error,
        "files": [f["file"] for f in analysis.files],
        "skipped": analysis.skipped,
        "instructions": analysis.instructions,
        "machine_choice": {
            "control": (analysis.machine_choice or {}).get("control") or ANY,
            "sections": (analysis.machine_choice or {}).get("sections") or [],
            "text": describe(analysis.machine_choice),
        },
        "result": analysis.result,
        "requested_by": analysis.requested_by.full_name,
        "requested_at": analysis.requested_at,
        "finished_at": analysis.finished_at,
        "model": analysis.model_name,
        "input_tokens": analysis.input_tokens,
        "output_tokens": analysis.output_tokens,
    }


def latest(quotation: Quotation, line_no: int) -> DrawingAnalysis | None:
    return quotation.drawing_analyses.filter(line_no=line_no).select_related("requested_by").first()


MAX_EARLIER = 20


def earlier(quotation: Quotation, line_no: int) -> list[dict]:
    """The line's earlier readings, newest first after the latest (owner, 25 Dec 2026: each
    reading is kept as it was, and can be looked at again)."""
    rows = quotation.drawing_analyses.filter(line_no=line_no).select_related("requested_by")
    return [body(a) for a in rows[1 : MAX_EARLIER + 1]]


def original(quotation: Quotation, line_no: int) -> dict | None:
    """For a revision or a copy: the quotation it came from whose line has readings, to link
    back to (readings are not copied)."""
    seen, source = set(), quotation.parent or quotation.copied_from
    while source is not None and source.pk not in seen and len(seen) < 20:
        seen.add(source.pk)
        if source.drawing_analyses.filter(line_no=line_no).exists():
            return {"id": source.pk, "label": source.label}
        source = source.parent or source.copied_from
    return None
