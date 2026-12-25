from django.db import migrations

# Owner, 25 Dec 2026: the Admin decides who sees each report and who downloads. Every role
# that could open a report page before keeps its "See report" right, so nobody loses a report
# today; the Admin takes reports away in Roles. Downloading starts with the Director and the
# Accountant only. (apps.core.report_rights; the areas below are frozen here as they were.)

REPORT_AREAS = {
    "report_builder": ("dashboard",),
    "report_packs": ("financial_reports",),
    "snapshot": ("dashboard",),
    "financial": ("financial_reports",),
    "accountant": ("financial_reports",),
    "tax": ("accounting", "financial_reports"),
    "wip": ("accounting",),
    "vouchers": ("vouchers",),
    "sales": ("sales",),
    "receivables": ("sales", "accounting"),
    "purchasing": ("purchasing",),
    "payables": ("vouchers", "accounting"),
    "planning": ("production_planning",),
    "production": ("production_approvals",),
    "oee": ("production_approvals",),
    "machine_hours": ("machine_time",),
    "order_profits": ("job_profitability", "accounting"),
    "payroll": ("hr_payroll",),
}
DOWNLOAD = "download_reports"
DOWNLOADERS = ("director", "accountant")


def grant(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    RoleAction = apps.get_model("core", "RoleAction")
    RolePermission = apps.get_model("core", "RolePermission")
    for key, areas in REPORT_AREAS.items():
        codes = set(
            RolePermission.objects.filter(area__in=areas).values_list("role_id", flat=True)
        )
        for role_id in codes:
            RoleAction.objects.get_or_create(role_id=role_id, action=f"report_{key}")
    for role in Role.objects.filter(code__in=DOWNLOADERS):
        RoleAction.objects.get_or_create(role=role, action=DOWNLOAD)


def revoke(apps, schema_editor):
    actions = [f"report_{k}" for k in REPORT_AREAS] + [DOWNLOAD]
    apps.get_model("core", "RoleAction").objects.filter(action__in=actions).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0045_admin_kept_from_vouchers"),
        # The Production Team Leader role and its machine time rights are made there.
        ("production", "0042_team_leader_role"),
    ]

    operations = [migrations.RunPython(grant, revoke)]
