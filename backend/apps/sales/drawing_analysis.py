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
from apps.masters.models import LabourRole, Machine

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


class Proposal(BaseModel):
    summary: str = Field(description="Two or three sentences on how the part would be made.")
    part: PartSummary
    operations: list[ProposedOperation]
    labour: list[ProposedLabour]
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
- Use only the machines and labour roles listed, by their exact codes. Choose a machine only \
if the part (or the stock it is cut from) fits within its stated maximum sizes; if a size is \
not stated, say in the assumptions that you assumed it fits. If no listed machine can do an \
operation, leave it out and say so in the warnings (it may need a subcontractor).
- Estimate realistic times for a small jobbing shop with manual and CNC machines, for the \
quantity given: setup once per order for each operation, minutes per piece for cutting time \
plus loading, measuring and unloading.
- Raw material is costed separately; do not include material, prices or rates in your times. \
Never quote a price.
- Fitting, deburring, assembly, welding or marking out that is not machine time goes under \
labour with the right role.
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
    files = list(quotation.files.filter(line_no=line_no))
    files += list(quotation.files.filter(line_no__isnull=True))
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


def start(
    user: User, quotation: Quotation, line_no: int, instructions: str = ""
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
            requested_by=user,
        )
        from .tasks import analyse_drawing

        transaction.on_commit(lambda: analyse_drawing.delay(analysis.id))
        return analysis


# --- Running it (background job) ---------------------------------------------------------


def _size(value) -> str:
    return "not stated" if value is None else f"{value.normalize():f} mm"


def context(quotation: Quotation, line_no: int) -> dict:
    """The facts Claude plans from: the line, the costing entered so far, the division's
    working machines with their sizes and rates, and the labour roles with their rates, all on
    the quotation's date."""
    on = quotation.quote_date
    line = quotation.lines.get(line_no=line_no)
    machines = []
    for m in (
        Machine.objects.filter(section__division=quotation.division)
        .exclude(status=Machine.Status.RETIRED)
        .select_related("section")
        .order_by("code")
    ):
        rate = masters.rate_on(m, on)
        if rate is None:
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
        "machines": machines,
        "labour_roles": roles,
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


def check(quotation: Quotation, proposal: dict) -> dict:
    """Keep only what the costing can use: known machines and roles, exact positive numbers.
    Everything left out is said in the warnings, so nothing disappears silently."""
    on = quotation.quote_date
    warnings = list(proposal.get("warnings") or [])
    machines = {
        m.code: m
        for m in Machine.objects.filter(section__division=quotation.division).exclude(
            status=Machine.Status.RETIRED
        )
    }
    roles = {r.code: r for r in LabourRole.objects.filter(is_active=True)}
    operations, setup_total = [], Decimal("0.00")
    for n, op in enumerate(proposal.get("operations") or [], start=1):
        code = str(op.get("machine_code", "")).strip().upper()
        machine = machines.get(code)
        minutes = _decimal(op.get("minutes_per_piece"), 3)
        setup = _decimal(op.get("setup_hours"), 2) or Decimal("0.00")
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
    return {
        "summary": str(proposal.get("summary", "")),
        "part": proposal.get("part") or {},
        "operations": operations,
        "setup_hours": str(setup_total),
        "labour": labour,
        "assumptions": [str(x) for x in proposal.get("assumptions") or []],
        "questions": [str(x) for x in proposal.get("questions") or []],
        "warnings": [str(x) for x in warnings],
    }


def run(analysis_id: int) -> None:
    """The background job: read the drawings and record the proposal or the failure."""
    analysis = DrawingAnalysis.objects.select_related("quotation").get(pk=analysis_id)
    if analysis.status != DrawingAnalysis.Status.PENDING:
        return
    quotation = analysis.quotation
    values = {"finished_at": timezone.now()}
    try:
        facts = context(quotation, analysis.line_no)
        proposal, tokens_in, tokens_out = call_claude(analysis, facts)
        values |= {
            "status": DrawingAnalysis.Status.DONE,
            "result": check(quotation, proposal),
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
