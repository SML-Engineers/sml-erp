from django.db import migrations
from django.utils import timezone

# Owner's answer D, Round 5 retest (16 Dec 2026): changing suppliers' and payees' bank details
# is a common fraud route, so it is no longer part of the Accountant role. The Admin gives it
# person by person and the Director confirms it (spec 1.3). Accountants who have it today
# keep it, as a confirmed personal grant the Admin can see and remove, so nobody's work stops.

ACTION = "change_bank_details"
REASON = "Had it with the Accountant role; kept when it became person by person (Round 5)"


def move(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    RoleAction = apps.get_model("core", "RoleAction")
    User = apps.get_model("core", "User")
    AccessOverride = apps.get_model("core", "AccessOverride")
    accountant = Role.objects.filter(code="accountant").first()
    if accountant is None:
        return
    RoleAction.objects.filter(role=accountant, action=ACTION).delete()
    still = set(
        RoleAction.objects.filter(action=ACTION, role__is_active=True).values_list(
            "role_id", flat=True
        )
    )
    director = (
        User.objects.filter(is_active=True, role_assignments__role__code="director")
        .order_by("pk")
        .first()
    )
    now = timezone.now()
    for user in User.objects.filter(role_assignments__role=accountant).distinct():
        if user.role_assignments.filter(role_id__in=still).exists():
            continue
        if AccessOverride.objects.filter(
            user=user, action=ACTION, effect="grant", revoked_at__isnull=True
        ).exists():
            continue
        AccessOverride.objects.create(
            user=user,
            action=ACTION,
            effect="grant",
            reason=REASON,
            is_sensitive=True,
            created_by=director or user,
            created_at=now,
            confirmed_by=director,
            confirmed_at=now,
        )


def back(apps, schema_editor):
    Role = apps.get_model("core", "Role")
    RoleAction = apps.get_model("core", "RoleAction")
    accountant = Role.objects.filter(code="accountant").first()
    if accountant is not None:
        RoleAction.objects.get_or_create(role=accountant, action=ACTION)
    apps.get_model("core", "AccessOverride").objects.filter(action=ACTION, reason=REASON).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0043_raise_purchase_requests"),
    ]

    operations = [migrations.RunPython(move, back)]
