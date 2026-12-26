"""The relationship map of a document: every linked document, its postings and its items,
showing only what the user may open (rule 8)."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.core import relationship_map
from apps.core.models import Division
from apps.core.relationship_map import Edge
from apps.inventory.models import IncomingInspection, Item
from apps.masters.models import Supplier
from apps.production.models import JobOrder
from apps.purchasing import returns
from apps.sales import invoices
from apps.vouchers import services as vouchers
from apps.vouchers.models import VoucherType

from . import test_customer_receipts as sales
from . import test_purchasing_reports as buying
from . import test_tax_invoices as base
from .test_access import as_user, person
from .test_customer_receipts import (  # noqa: F401 (fixtures)
    accountant,
    bank,
    cashier,
    director,
    executive,
    setup,
    stores,
)
from .test_purchasing_reports import memory_storage, supplier  # noqa: F401 (fixtures)

pytestmark = pytest.mark.django_db

TODAY = timezone.localdate()


@pytest.fixture
def people(accountant, director, stores):  # noqa: F811
    return {
        "buyer": person("buyer@sml.lk", "purchasing_officer", all_divisions=True),
        "stores": stores,
        "qc": person("qc@sml.lk", "qc_inspector", all_divisions=True),
        "clerk": person("clerk@sml.lk", "clerk", all_divisions=True),
        "accountant": accountant,
        "director": director,
    }


@pytest.fixture
def chain(executive, director, stores, accountant, cashier, bank):  # noqa: F811
    """Quotation → sales order (with an advance) → delivery note → tax invoice → receipt."""
    order = sales.shafts(executive, director)
    paid = sales.advance(cashier, accountant, order.customer, bank, "50000.00", sales_order=order)
    note = base.deliver(stores, order, "50")
    invoice = invoices.issue(accountant, invoices.create(accountant, order))
    invoice.refresh_from_db()
    receipt = sales.pay(cashier, bank, (invoice, "89487.43"))
    return {"order": order, "advance": paid, "note": note, "invoice": invoice, "receipt": receipt}


def get(user, kind, pk, view="tree"):
    return as_user(user).get(f"/api/v1/relationship-map/{kind}/{pk}/?view={view}")


def boxes(found):
    return {n["id"]: n for n in found["nodes"]}


def arrows(found):
    return {(e["from"], e["to"], e["kind"]) for e in found["edges"]}


def nid(kind, obj):
    return f"{kind}:{obj.pk}"


# --- The document tree -----------------------------------------------------------------------


def test_the_whole_sales_chain_from_the_invoice(chain, accountant, director):  # noqa: F811
    user = person("md@sml.lk", "director", "cashier", all_divisions=True)
    found = get(user, "tax_invoice", chain["invoice"].pk).json()
    order, invoice = chain["order"], chain["invoice"]
    quotation = order.quotation
    shown = boxes(found)
    assert set(shown) == {
        nid("quotation", quotation),
        nid("sales_order", order),
        nid("customer_advance", chain["advance"]),
        nid("delivery_note", chain["note"]),
        nid("tax_invoice", invoice),
        nid("customer_receipt", chain["receipt"]),
    }
    assert arrows(found) == {
        (nid("quotation", quotation), nid("sales_order", order), "flow"),
        (nid("sales_order", order), nid("customer_advance", chain["advance"]), "flow"),
        (nid("sales_order", order), nid("delivery_note", chain["note"]), "flow"),
        (nid("delivery_note", chain["note"]), nid("tax_invoice", invoice), "flow"),
        (nid("customer_advance", chain["advance"]), nid("tax_invoice", invoice), "flow"),
        (nid("tax_invoice", invoice), nid("customer_receipt", chain["receipt"]), "flow"),
    }
    box = shown[nid("tax_invoice", invoice)]
    assert box["start"] is True and found["start"] == box["id"]
    assert (box["number"], box["amount"], box["currency"], box["party"]) == (
        invoice.number,
        "139487.43",
        "LKR",
        "Lanka Tiles PLC",
    )
    assert box["url"] == f"/tax-invoices/{invoice.pk}"
    # Round 10 retest: a paid invoice said "Issued"; the advance and the receipt clear it.
    assert box["status_label"] == "Paid"
    assert box["date"] == invoice.invoice_date.isoformat()
    assert shown[nid("delivery_note", chain["note"])]["amount"] is None  # no money on a note
    assert found["hidden"] == 0 and found["cut"] is False
    assert found["title"] == f"Tax invoice {invoice.number}"


def test_the_map_reads_the_same_from_either_end(chain, director):  # noqa: F811
    user = person("md@sml.lk", "director", "cashier", all_divisions=True)
    from_invoice = get(user, "tax_invoice", chain["invoice"].pk).json()
    from_quote = get(user, "quotation", chain["order"].quotation_id).json()
    assert set(boxes(from_quote)) == set(boxes(from_invoice))
    assert arrows(from_quote) == arrows(from_invoice)
    assert boxes(from_quote)[nid("quotation", chain["order"].quotation)]["start"] is True


def test_production_jobs_sit_between_the_order_and_its_costs(chain, people, supplier):  # noqa: F811
    order = chain["order"]
    shaft = Item.objects.create(
        code="SH-100",
        name="Drive shaft",
        category="finished",
        unit="pcs",
        created_by=people["director"],
    )
    job = JobOrder.objects.create(
        number="JOWS-0001",
        division=Division.objects.get(code="WS"),
        purpose="sales",
        sales_line=order.lines.get(),
        item=shaft,
        description="Drive shaft",
        quantity=Decimal("50"),
        due_date=TODAY + timedelta(days=10),
        status="released",
        created_by=people["director"],
        released_by=people["director"],
        released_at=timezone.now(),
    )
    po = buying.po(people, supplier)
    bill = buying.invoice(people, buying.receive_and_accept(people, po))
    voucher = vouchers.save(
        people["clerk"],
        None,
        voucher_type=VoucherType.objects.get(code="CHQ"),
        division=Division.objects.get(code="IM"),
        payee=supplier,
        lines=[vouchers.LineInput(amount="10000.00", supplier_invoice=bill)],
    )
    voucher.lines.update(job=job)  # the Accountant charged it to the job
    found = get(people["director"], "sales_order", order.pk).json()
    shown = boxes(found)
    assert shown[nid("job_order", job)]["lane"] == "production"
    due = (TODAY + timedelta(days=10)).isoformat()
    assert shown[nid("job_order", job)]["detail"] == f"SH-100 × 50, due {due}"
    # Round 10: the date the job was made, like the other boxes, not its due date.
    assert shown[nid("job_order", job)]["date"] == timezone.localdate(job.created_at).isoformat()
    assert shown[nid("job_order", job)]["url"] == f"/job-orders?job={job.pk}"
    assert (nid("sales_order", order), nid("job_order", job), "flow") in arrows(found)
    # The voucher charged to the job is shown; its own invoice and PO are not followed.
    assert (nid("voucher", voucher), nid("job_order", job), "cost") in arrows(found)
    assert nid("supplier_invoice", bill) not in shown
    assert nid("purchase_order", po) not in shown


def test_the_purchasing_chain(people, supplier):  # noqa: F811
    po = buying.po(people, supplier)
    line = buying.receive_and_accept(people, po, accepted="90")
    bill = buying.invoice(people, line, qty="90")
    voucher = vouchers.save(
        people["clerk"],
        None,
        voucher_type=VoucherType.objects.get(code="CHQ"),
        division=Division.objects.get(code="IM"),
        payee=supplier,
        lines=[vouchers.LineInput(amount="9000.00", supplier_invoice=bill)],
    )
    back = returns.confirm(
        people["stores"],
        returns.create(
            people["stores"],
            line.receipt,
            kind="rejected",
            reason="Rejected by QC",
            lines=[returns.LineInput(line.pk, f"{line.receipt.number}-1", "10")],
        ),
    )
    grn = line.receipt
    qc = IncomingInspection.objects.get(line=line)
    user = person("all@sml.lk", "director", "store_supervisor", "qc_inspector", all_divisions=True)
    found = get(user, "voucher", voucher.pk).json()
    assert arrows(found) >= {
        (nid("purchase_order", po), nid("goods_receipt", grn), "flow"),
        (nid("goods_receipt", grn), nid("inspection", qc), "flow"),
        (nid("goods_receipt", grn), nid("supplier_invoice", bill), "flow"),
        (nid("goods_receipt", grn), nid("supplier_return", back), "flow"),
        (nid("supplier_invoice", bill), nid("voucher", voucher), "flow"),
    }
    shown = boxes(found)
    assert shown[nid("purchase_order", po)]["number"] == po.label
    assert shown[nid("purchase_order", po)]["amount"] == "10000.00"
    assert shown[nid("inspection", qc)]["detail"] == "M8-INSERT: 90 accepted, 10 rejected"
    assert shown[nid("voucher", voucher)]["amount"] == "9000.00"
    assert {n["lane"] for n in found["nodes"]} == {"purchasing"}


# --- Rights ----------------------------------------------------------------------------------


def test_only_documents_the_user_may_open_are_shown(chain, executive):  # noqa: F811
    """The Sales Executive opens quotations, orders, notes and invoices, not receipts or
    advances (Payments): those are left out, and only their number is said."""
    found = get(executive, "tax_invoice", chain["invoice"].pk).json()
    kinds = {n["kind"] for n in found["nodes"]}
    assert kinds == {"quotation", "sales_order", "delivery_note", "tax_invoice"}
    assert found["hidden"] == 2
    assert not any("receipt" in e["to"] or "advance" in e["to"] for e in found["edges"])


def test_a_chain_through_a_hidden_document_is_joined_by_a_dashed_line(chain, cashier):  # noqa: F811
    """The Cashier opens the advance and the receipt, not the invoice between them."""
    found = get(cashier, "customer_receipt", chain["receipt"].pk).json()
    assert set(boxes(found)) == {
        nid("customer_advance", chain["advance"]),
        nid("customer_receipt", chain["receipt"]),
    }
    assert arrows(found) == {
        (
            nid("customer_advance", chain["advance"]),
            nid("customer_receipt", chain["receipt"]),
            "through",
        )
    }
    assert "139487.43" not in str(found)  # nothing of the invoice


def test_a_document_the_user_may_not_open_has_no_map(chain, cashier, stores):  # noqa: F811
    assert get(cashier, "tax_invoice", chain["invoice"].pk).status_code == 404
    assert get(stores, "sales_order", chain["order"].pk).status_code == 404
    assert get(cashier, "no_such_thing", 1).status_code == 404
    assert get(cashier, "customer_receipt", chain["receipt"].pk, "nonsense").status_code == 404
    assert (
        as_user(person("x@sml.lk"))
        .get(f"/api/v1/relationship-map/tax_invoice/{chain['invoice'].pk}/")
        .status_code
        == 404
    )


def test_other_divisions_stay_out(chain):
    """Someone with Sales in the IM division only does not see WS documents."""
    im = person("im@sml.lk", "sales_executive", "sales_manager", divisions=("IM",))
    assert get(im, "tax_invoice", chain["invoice"].pk).status_code == 404


def test_the_admin_is_kept_from_supplier_invoices(people, supplier):  # noqa: F811
    bill = buying.invoice(people, buying.receive_and_accept(people, buying.po(people, supplier)))
    admin = person("admin@sml.lk", "system_admin", "store_supervisor", all_divisions=True)
    assert get(admin, "supplier_invoice", bill.pk).status_code == 404
    grn = bill.lines.get().grn_line.receipt
    found = get(admin, "goods_receipt", grn.pk).json()
    assert "supplier_invoice" not in {n["kind"] for n in found["nodes"]}
    assert found["hidden"] >= 1


def test_the_bridge_joins_across_several_hidden_documents():
    a, b, c, d = ("x", 1), ("x", 2), ("x", 3), ("x", 4)
    kept = relationship_map._bridge([Edge(a, b), Edge(b, c), Edge(c, d)], {a, d})
    assert [(e.source, e.target, e.kind) for e in kept] == [(a, d, "through")]


# --- Postings and items ----------------------------------------------------------------------


def test_posting_details_show_the_invoice_s_entries(chain, accountant):  # noqa: F811
    invoice = chain["invoice"]
    found = get(accountant, "tax_invoice", invoice.pk, "posting").json()
    entries = {n["number"]: n for n in found["nodes"] if n["kind"] == "journal_entry"}
    assert invoice.journal_entry.number in entries
    assert entries[invoice.journal_entry.number]["amount"] == "139487.43"
    assert entries[invoice.journal_entry.number]["url"] == (
        f"/journal?q={invoice.journal_entry.number}"
    )
    # The advance set off against it is posted under the invoice's number too.
    assert len(entries) == 2
    assert all(e["to"].startswith("journal_entry:") for e in found["edges"])
    # Drawn left to right: the invoice, then its entries.
    assert {n["stage"] for n in found["nodes"] if n["kind"] == "journal_entry"} == {1}
    assert boxes(found)[nid("tax_invoice", invoice)]["stage"] == 0


def test_posting_details_need_the_journal(chain, executive):  # noqa: F811
    found = get(executive, "tax_invoice", chain["invoice"].pk, "posting").json()
    assert found["journal_closed"] is True
    assert [n["kind"] for n in found["nodes"]] == ["tax_invoice"]


def test_related_items(chain, people, supplier, executive):  # noqa: F811
    found = get(executive, "quotation", chain["order"].quotation_id, "items").json()
    parts = [n for n in found["nodes"] if n["kind"] == "part"]
    assert [(p["detail"], p["quantity"], p["url"]) for p in parts] == [
        ("Drive shaft, EN8 DS-114", "50", "")
    ]
    grn = buying.receive_and_accept(people, buying.po(people, supplier)).receipt
    found = get(people["stores"], "goods_receipt", grn.pk, "items").json()
    item = next(n for n in found["nodes"] if n["kind"] == "item")
    assert (item["number"], item["detail"], item["quantity"]) == ("M8-INSERT", "Insert", "100")
    assert item["url"] == f"/stock?item={item['pk']}"


def test_supplier_is_named(people, supplier):  # noqa: F811
    po = buying.po(people, supplier)
    found = get(people["buyer"], "purchase_order", po.pk).json()
    assert boxes(found)[nid("purchase_order", po)]["party"] == Supplier.objects.get().name
