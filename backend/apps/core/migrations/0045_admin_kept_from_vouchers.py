from django.db import migrations

# Owner's answer G, Round 6 retest (16 Dec 2026): the Admin is kept apart from money and no
# longer sees payment vouchers, not even to delete unpaid ones; the Director does that.


def forward(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    admin = Role.objects.filter(code="system_admin").first()
    if admin is None:
        return
    apps.get_model("core", "RolePermission").objects.filter(role=admin, area="vouchers").delete()
    apps.get_model("core", "RoleAction").objects.filter(
        role=admin, action="delete_submitted_voucher"
    ).delete()


def back(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    admin = Role.objects.filter(code="system_admin").first()
    if admin is None:
        return
    apps.get_model("core", "RolePermission").objects.get_or_create(
        role=admin, area="vouchers", level="view", defaults={"note": "to delete unpaid vouchers"}
    )
    apps.get_model("core", "RoleAction").objects.get_or_create(
        role=admin, action="delete_submitted_voucher"
    )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0044_bank_details_person_by_person"),
    ]

    operations = [migrations.RunPython(forward, back)]
