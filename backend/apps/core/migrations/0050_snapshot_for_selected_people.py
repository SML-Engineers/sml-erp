"""Owner, 26 Dec 2026: the Company snapshot is for selected people only. At the start only
the Director and the Accountant see it; the Admin gives it to others in Roles or on a
person's page. A person's own grant (an access override) is kept."""

from django.db import migrations

KEEP = ("director", "accountant")


def narrow(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    RoleAction = apps.get_model("core", "RoleAction")
    RoleAction.objects.filter(action="report_snapshot").exclude(role__code__in=KEEP).delete()
    for role in Role.objects.filter(code__in=KEEP):
        RoleAction.objects.get_or_create(role=role, action="report_snapshot")


def widen(apps, schema_editor):
    """Back to every role with dashboard access, as migration 0049 left it."""
    RoleAction = apps.get_model("core", "RoleAction")
    RolePermission = apps.get_model("core", "RolePermission")
    for role_id in set(
        RolePermission.objects.filter(area="dashboard").values_list("role_id", flat=True)
    ):
        RoleAction.objects.get_or_create(role_id=role_id, action="report_snapshot")


class Migration(migrations.Migration):
    dependencies = [("core", "0049_report_rights")]

    operations = [migrations.RunPython(narrow, widen)]
