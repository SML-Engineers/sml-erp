"""Leave VAT off the printed PO, ticked by default (owner, 5 Dec 2026; answer A2).

POs made before this keep printing their VAT, as they were sent; new ones leave it off.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("purchasing", "0012_supplier_credit_notes")]

    operations = [
        migrations.AddField(
            model_name="purchaseorder",
            name="leave_vat_off",
            field=models.BooleanField(default=False, verbose_name="Leave VAT off this PO"),
        ),
        migrations.AlterField(
            model_name="purchaseorder",
            name="leave_vat_off",
            field=models.BooleanField(default=True, verbose_name="Leave VAT off this PO"),
        ),
    ]
