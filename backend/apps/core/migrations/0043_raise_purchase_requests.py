from django.db import migrations

# Production retest round 3 (owner, 15 Dec 2026): who raises purchase requests is a special
# action the Admin gives in Roles. By default the stores person, purchasing and the Production
# Planner have it. A custom role that could raise them before (Enter on stores or purchasing)
# keeps it, so nobody loses what they could do.

ACTION = "raise_purchase_requests"
ROLES = ("store_supervisor", "purchasing_officer", "production_planner")


def grant(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    RoleAction = apps.get_model("core", "RoleAction")
    RolePermission = apps.get_model("core", "RolePermission")
    codes = set(ROLES)
    codes |= set(
        RolePermission.objects.filter(
            area__in=("stores", "purchasing"), level__in=("enter", "manage")
        ).values_list("role__code", flat=True)
    )
    for role in Role.objects.filter(code__in=codes):
        RoleAction.objects.get_or_create(role=role, action=ACTION)


def revoke(apps, schema_editor):
    apps.get_model("core", "RoleAction").objects.filter(action=ACTION).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0042_voucher_layout"),
    ]

    operations = [migrations.RunPython(grant, revoke)]
