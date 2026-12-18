from django.db import migrations

# Retest round 7 (18 Dec 2026): a PC set up with its divisions after 0005 ran, or with a
# reason removed before it was used, had no "Flash" among the moulding reject reasons. Add
# any standard reject reason whose code is missing; a reason that exists (even renamed or
# deactivated by the Admin) is left as it is.


def add_missing(apps, schema_editor):
    from importlib import import_module

    seed = import_module("apps.production.migrations.0005_reasons_settings_seed")
    Division = apps.get_model("core", "Division")
    ReasonCode = apps.get_model("production", "ReasonCode")
    for division in Division.objects.filter(code__in=list(seed.REJECTS)):
        for order, (code, name) in enumerate(seed.REJECTS[division.code], start=1):
            if not ReasonCode.objects.filter(division=division, kind="reject", code=code).exists():
                ReasonCode.objects.create(
                    division=division, kind="reject", code=code, name=name, sort_order=order * 10
                )


class Migration(migrations.Migration):
    dependencies = [("production", "0043_shift_lines_from_machine_jobs")]

    operations = [migrations.RunPython(add_missing, migrations.RunPython.noop)]
