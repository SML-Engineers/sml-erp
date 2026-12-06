"""Debit note includes the input VAT, ticked by default (owner, 5 Dec 2026; answer A1)."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("purchasing", "0013_po_leave_vat_off")]

    operations = [
        migrations.AddField(
            model_name="supplierreturn",
            name="debit_note_vat",
            field=models.BooleanField(
                default=True, verbose_name="Debit note includes the input VAT"
            ),
        ),
    ]
