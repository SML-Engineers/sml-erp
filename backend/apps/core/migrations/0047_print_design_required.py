# Every saved version belongs to a named template (0046 linked the old ones); versions are
# now numbered per template.

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0046_print_designs"),
    ]

    operations = [
        migrations.AlterField(
            model_name="printtemplate",
            name="design",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="versions",
                to="core.printdesign",
            ),
        ),
        migrations.RemoveConstraint(model_name="printtemplate", name="print_template_version"),
        migrations.AddConstraint(
            model_name="printtemplate",
            constraint=models.UniqueConstraint(
                fields=("design", "version"), name="print_design_version"
            ),
        ),
        migrations.AlterModelOptions(
            name="printtemplate",
            options={"ordering": ["document", "design", "-version"]},
        ),
    ]
