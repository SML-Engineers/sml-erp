"""A tax invoice covers only what has been delivered (owner, 26 Dec 2026): the full invoice of
a set before its last parts are delivered is taken out of use.

- Lines of issued delivery notes never change again (the guard of 0009, without the
  exception 0032 made for the full set invoice).
- A full set invoice recorded but not yet on an issued tax invoice is undone: each counted
  line of that set again invoices only the whole sets it completes. Early invoices already
  issued stay as they are, and still open and print.
"""

from decimal import Decimal

from django.db import migrations


GUARD = """
CREATE OR REPLACE FUNCTION sales_dn_line_guard() RETURNS trigger AS $$
DECLARE
  parent_id bigint;
  parent_status text;
BEGIN
  IF TG_OP = 'DELETE' THEN
    parent_id := OLD.note_id;
  ELSE
    parent_id := NEW.note_id;
  END IF;
  SELECT status INTO parent_status FROM sales_deliverynote WHERE id = parent_id;
  IF parent_status IS NOT NULL AND parent_status <> 'draft' THEN
    RAISE EXCEPTION 'Delivery note % has been issued: its lines cannot be changed', parent_id
      USING ERRCODE = 'restrict_violation';
  END IF;
  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;
"""

COUNTED = ("issued", "received")


def undo_early_set_invoices(apps, schema_editor):
    Line = apps.get_model("sales", "DeliveryNoteLine")
    Invoice = apps.get_model("sales", "TaxInvoiceLine")
    early = Line.objects.filter(whole_set_by__isnull=False).values_list("order_line_id", flat=True)
    order_lines = set(early)
    if not order_lines:
        return
    on_issued = set(
        Invoice.objects.filter(
            delivery_line__order_line_id__in=order_lines, invoice__status="issued"
        ).values_list("delivery_line_id", flat=True)
    )
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("ALTER TABLE sales_deliverynoteline DISABLE TRIGGER sales_dn_line_guard")
    for order_line_id in order_lines:
        rows = list(
            Line.objects.filter(order_line_id=order_line_id, note__status__in=COUNTED)
            .select_related("order_line")
            .order_by("note__issued_at", "note_id", "pk")
        )
        if not rows:
            continue
        left = rows[0].order_line.quantity - sum(
            (r.invoice_quantity for r in rows if r.pk in on_issued), Decimal("0")
        )
        for row in rows:
            if row.pk in on_issued:
                continue
            billed = max(min(row.quantity, left), Decimal("0"))
            left -= billed
            if billed != row.invoice_quantity:
                row.invoice_quantity = billed
                row.save(update_fields=["invoice_quantity"])
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("ALTER TABLE sales_deliverynoteline ENABLE TRIGGER sales_dn_line_guard")


def guard_of_0032(apps, schema_editor):
    module = __import__("apps.sales.migrations.0032_whole_set_invoice", fromlist=["GUARD"])
    text = module.GUARD
    schema_editor.execute(text[: text.index("CREATE OR REPLACE FUNCTION sales_dn_set_part_guard")])


class Migration(migrations.Migration):
    dependencies = [("sales", "0033_proforma_from_order")]

    operations = [
        migrations.RunPython(undo_early_set_invoices, migrations.RunPython.noop),
        migrations.RunSQL(GUARD, migrations.RunSQL.noop),
        migrations.RunPython(migrations.RunPython.noop, guard_of_0032),
    ]
