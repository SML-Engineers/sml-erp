# Several named templates per printed document (owner, 25 Dec 2026, as in QuickBooks: "VAT
# INVOICE-LKR", "Export invoice" …). Each document starts with one template, "Main", which
# is its default and takes over every version saved so far, so nothing prints differently.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

DOCUMENTS = [
    "delivery_note",
    "tax_invoice",
    "credit_note",
    "quotation",
    "proforma",
    "purchase_order",
    "supplier_return",
    "voucher",
]


def link(apps, schema_editor):
    """Give each document its "Main" template and hang the saved versions on it. The saved
    versions are guarded against change, so the guard is lifted for this one update only (the
    layouts, notes and authors stay as they were; only the new link is filled in)."""
    PrintDesign = apps.get_model("core", "PrintDesign")
    PrintTemplate = apps.get_model("core", "PrintTemplate")
    designs = {}
    for document in DOCUMENTS:
        first = PrintTemplate.objects.filter(document=document).order_by("version").first()
        designs[document] = PrintDesign.objects.create(
            document=document,
            name="Main",
            is_default=True,
            created_by_id=first.created_by_id if first else None,
        )
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(
            "ALTER TABLE core_printtemplate DISABLE TRIGGER core_printtemplate_insert_only"
        )
        for document, design in designs.items():
            cursor.execute(
                "UPDATE core_printtemplate SET design_id = %s WHERE document = %s",
                [design.pk, document],
            )
        cursor.execute(
            "ALTER TABLE core_printtemplate ENABLE TRIGGER core_printtemplate_insert_only"
        )


def unlink(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(
            "ALTER TABLE core_printtemplate DISABLE TRIGGER core_printtemplate_insert_only"
        )
        cursor.execute("UPDATE core_printtemplate SET design_id = NULL")
        cursor.execute(
            "ALTER TABLE core_printtemplate ENABLE TRIGGER core_printtemplate_insert_only"
        )
    apps.get_model("core", "PrintDesign").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0045_admin_kept_from_vouchers"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="PrintDesign",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("document", models.CharField(max_length=30)),
                ("name", models.CharField(max_length=60)),
                ("is_default", models.BooleanField(default=False)),
                ("archived", models.BooleanField(default=False)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["document", "-is_default", "name"],
                "constraints": [
                    models.UniqueConstraint(
                        condition=models.Q(("archived", False)),
                        fields=("document", "name"),
                        name="print_design_name",
                    ),
                    models.UniqueConstraint(
                        condition=models.Q(("is_default", True)),
                        fields=("document",),
                        name="print_design_one_default",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("archived", True), ("is_default", True), _negated=True),
                        name="print_design_default_not_archived",
                    ),
                ],
            },
        ),
        migrations.AddField(
            model_name="printtemplate",
            name="design",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="versions",
                to="core.printdesign",
            ),
        ),
        migrations.RunPython(link, unlink),
    ]
