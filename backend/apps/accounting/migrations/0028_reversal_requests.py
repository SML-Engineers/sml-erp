import django.db.models.deletion
from django.db import migrations, models

# A posted manual journal is reversed only with the Director's approval (round 8, problem 1):
# the reversal is a manual journal of its own that points at the entry it reverses.


class Migration(migrations.Migration):
    dependencies = [("accounting", "0027_bought_out_parts_account")]

    operations = [
        migrations.AddField(
            model_name="manualjournal",
            name="reverses",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="reversal_requests",
                to="accounting.journalentry",
            ),
        ),
    ]
