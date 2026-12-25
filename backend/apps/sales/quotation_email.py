"""Emailing a quotation to the customer (backlog P15-07, spec 3B).

Only a quotation approved by the Director is emailed (owner, 31 Oct 2026), by its creator or
the Sales Manager, from the company's document mailbox, with the PDF attached and the
quotation's product pictures (up to three; owner, 4 Nov 2026) unless left out, and the files
under "Drawings and files" that the sender ticks, none by default because some are internal
(owner, 25 Dec 2026). The internal costing workbook is never attached. Every email
sent or attempted is recorded as sent (P0-19). The first email that goes out marks an
approved quotation Sent.
"""

from apps.core import document_email
from apps.core.document_email import EmailError
from apps.core.models import SentEmail, User

from . import printing, workflow
from .models import Quotation
from .services import SalesError

KIND = "quotation"


def can_email(user: User, quotation: Quotation) -> bool:
    return quotation.status in (
        Quotation.Status.APPROVED,
        Quotation.Status.SENT,
    ) and workflow._owner_or_manager(user, quotation)


def _values(quotation: Quotation) -> dict:
    contact = quotation.contact
    return {
        "document_number": quotation.label if quotation.revision else quotation.number,
        "document_date": f"{quotation.quote_date:%d-%b-%Y}",
        "valid_until": f"{quotation.valid_until:%d-%b-%Y}",
        "amount": f"{quotation.total_amount:,.2f}",
        "currency": quotation.currency.code,
        "recipient_name": contact.name if contact else quotation.customer.name,
    }


def recipients(quotation: Quotation) -> list[str]:
    contact = quotation.contact
    found = [contact.email if contact else "", quotation.customer.email]
    return [address for address in found if address][:1]


def draft(user: User, quotation: Quotation) -> dict:
    if not can_email(user, quotation):
        raise SalesError(_refusal(quotation))
    try:
        message = document_email.draft(user, KIND, _values(quotation), to=recipients(quotation))
        return message | {
            "images": [i.file_name for i in quotation.images.all()],
            "files": [
                {"id": f.pk, "name": f.file_name, "line_no": f.line_no, "size": f.size}
                for f in quotation.files.filter(is_supplier_quote=False)
            ],
        }
    except EmailError as error:
        raise SalesError(str(error)) from None


def _refusal(quotation: Quotation) -> str:
    if not workflow.is_final(quotation) or quotation.status == Quotation.Status.ACCEPTED:
        if quotation.status in (Quotation.Status.DRAFT, Quotation.Status.AWAITING_APPROVAL):
            return "Only a quotation approved by the Director can be emailed."
    if quotation.status not in (Quotation.Status.APPROVED, Quotation.Status.SENT):
        return f"A quotation that is {quotation.get_status_display().lower()} is not emailed."
    return "The quotation's creator or the Sales Manager emails it."


def pictures(quotation: Quotation) -> list[tuple[str, bytes, str]]:
    """The quotation's product pictures as email attachments (owner's request, 4 Nov 2026)."""
    out = []
    for n, image in enumerate(quotation.images.all(), start=1):
        with image.file.open("rb") as handle:
            content = handle.read()
        name = image.file_name or f"Picture-{n}"
        out.append((name, content, image.content_type))
    return out


def chosen_files(quotation: Quotation, file_ids) -> list[tuple[str, bytes, str]]:
    """The quotation's own uploaded files the sender ticked, as attachments."""
    wanted = list(dict.fromkeys(file_ids or ()))
    # A supplier's quotation is internal and never goes to the customer.
    found = {f.pk: f for f in quotation.files.filter(pk__in=wanted, is_supplier_quote=False)}
    if len(found) != len(wanted):
        raise SalesError(
            "Only this quotation's own drawings and files can be attached, "
            "never a supplier's quotation."
        )
    out = []
    for pk in wanted:
        record = found[pk]
        with record.file.open("rb") as handle:
            out.append((record.file_name, handle.read(), record.content_type))
    return out


def send(
    user: User,
    quotation: Quotation,
    *,
    to,
    subject: str,
    body: str,
    cc=(),
    include_images: bool = True,
    file_ids=(),
) -> SentEmail:
    """Send the quotation with its PDF, its product pictures unless left out, and the uploaded
    files ticked (`file_ids`; none unless ticked). Returns
    the record; a failed send is recorded too and leaves the quotation as it was."""
    if not can_email(user, quotation):
        raise SalesError(_refusal(quotation))
    name = (quotation.label if quotation.revision else quotation.number).replace(" ", "-")
    files = chosen_files(quotation, file_ids)
    try:
        record = document_email.send(
            user,
            kind=KIND,
            label=f"Quotation {quotation.label}",
            to=to,
            cc=cc,
            subject=subject,
            body=body,
            document_id=quotation.pk,
            attachment=(f"Quotation-{name}.pdf", printing.render(quotation), "application/pdf"),
            others=(pictures(quotation) if include_images else []) + files,
        )
    except EmailError as error:
        raise SalesError(str(error)) from None
    if record.status == SentEmail.Status.SENT and quotation.status == Quotation.Status.APPROVED:
        workflow.mark_sent(user, quotation, when=record.sent_at)
    return record


def history(quotation: Quotation) -> list[dict]:
    return [
        {
            "to": row.to,
            "cc": row.cc,
            "subject": row.subject,
            "status": row.status,
            "error": row.error,
            "sent_at": row.sent_at,
            "by": row.sent_by.full_name if row.sent_by else "",
        }
        for row in document_email.sent_for(KIND, quotation.pk)
    ]
