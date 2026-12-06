"""The proforma advance % of the amount before VAT (Accountant's answer A4, owner 5 Dec 2026).

Proformas made before this keep the advance on the total (rule 11: old documents keep the
rules of their day): the column is added as False for them, and new proformas default to True.
Adding a column with a default fills the existing rows without an UPDATE, so the guards that
keep issued proformas unchanged are not touched."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("sales", "0022_drawing_revision"),
    ]

    operations = [
        migrations.AddField(
            model_name="proformainvoice",
            name="advance_before_vat",
            field=models.BooleanField(default=False, verbose_name="Advance on the amount before VAT"),
        ),
        migrations.AlterField(
            model_name="proformainvoice",
            name="advance_before_vat",
            field=models.BooleanField(default=True, verbose_name="Advance on the amount before VAT"),
        ),
    ]
