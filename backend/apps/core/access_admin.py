"""Access administration (backlog P0-04b, spec 1.3): overrides, joiners / movers / leavers,
expiry, inactivity and the periodic access review."""

from datetime import date, timedelta

from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from . import access
from .access import AccessError
from .access_defaults import (
    ACTIONS,
    AREAS,
    LEVELS,
    SENSITIVE_ACTIONS,
    SENSITIVE_AREA_LEVELS,
    SENSITIVE_AREAS,
)
from .audit import audit_context, audited
from .models import AccessOverride, AccessReview, Role, User

# --- Overrides --------------------------------------------------------------------------


def is_sensitive(area: str = "", level: str = "", action: str = "") -> bool:
    if action:
        return action in SENSITIVE_ACTIONS
    return (area, level) in SENSITIVE_AREA_LEVELS or area in SENSITIVE_AREAS


def _not_self(actor: User, target: User, what: str = "access") -> None:
    if actor.pk == target.pk:
        raise AccessError(f"You cannot change your own {what}; another administrator must do it.")


@transaction.atomic
def create_override(
    actor: User,
    target: User,
    *,
    effect: str,
    reason: str,
    area: str = "",
    level: str = "",
    action: str = "",
    ends_on: date | None = None,
) -> AccessOverride:
    _not_self(actor, target)
    reason = (reason or "").strip()
    if not reason:
        raise AccessError("A reason is required.")
    if effect not in AccessOverride.Effect.values:
        raise AccessError("Choose grant or remove.")
    if action:
        if action not in ACTIONS or area or level:
            raise AccessError("Unknown special action.")
    elif area not in AREAS or level not in LEVELS:
        raise AccessError("Choose a valid area and access level.")
    if ends_on and ends_on < timezone.localdate():
        raise AccessError("The end date cannot be in the past.")

    event = "access_granted" if effect == AccessOverride.Effect.GRANT else "access_removed"
    with audit_context(event, reason):
        override = _create_override_row(actor, target, effect, reason, area, level, action, ends_on)
    target.__dict__.pop("_effective_access", None)
    return override


def _create_override_row(actor, target, effect, reason, area, level, action, ends_on):
    return AccessOverride.objects.create(
        user=target,
        area=area,
        level=level,
        action=action,
        effect=effect,
        reason=reason,
        ends_on=ends_on,
        is_sensitive=effect == AccessOverride.Effect.GRANT and is_sensitive(area, level, action),
        created_by=actor,
    )


@audited("access_confirmed")
@transaction.atomic
def confirm_override(actor: User, override: AccessOverride) -> AccessOverride:
    """The Director confirms a sensitive grant; only then does it take effect."""
    if not access.effective_access(actor).can("confirm_sensitive_grants"):
        raise AccessError("Only the Director can confirm sensitive access.")
    if override.status != "pending":
        raise AccessError("This override is not waiting for confirmation.")
    if actor.pk in (override.created_by_id, override.user_id):
        raise AccessError("Someone other than the requester and the recipient must confirm it.")
    override.confirmed_by = actor
    override.confirmed_at = timezone.now()
    override.save(update_fields=["confirmed_by", "confirmed_at"])
    return override


@audited("access_ended", reason_arg="reason")
@transaction.atomic
def revoke_override(actor: User, override: AccessOverride, reason: str) -> AccessOverride:
    _not_self(actor, override.user)
    if override.revoked_at:
        raise AccessError("This override has already been ended.")
    override.revoked_by = actor
    override.revoked_at = timezone.now()
    override.revoke_reason = (reason or "").strip() or "Ended by administrator"
    override.save(update_fields=["revoked_by", "revoked_at", "revoke_reason"])
    return override


@audited("access_reset", reason_arg="reason")
@transaction.atomic
def reset_to_role_defaults(actor: User, target: User, reason: str) -> int:
    """End every override, so the user has exactly their roles' access."""
    _not_self(actor, target)
    return _end_open_overrides(target, actor, (reason or "").strip() or "Reset to role defaults")


def _end_open_overrides(target: User, actor: User | None, reason: str) -> int:
    """End each open override (one by one, so every change reaches the audit log)."""
    ended = 0
    for override in target.access_overrides.filter(revoked_at__isnull=True):
        override.revoked_by = actor
        override.revoked_at = timezone.now()
        override.revoke_reason = reason
        override.save(update_fields=["revoked_by", "revoked_at", "revoke_reason"])
        ended += 1
    return ended


@audited("access_copied", reason_arg="reason")
@transaction.atomic
def copy_access(actor: User, target: User, source: User, reason: str) -> list[str]:
    """Give `target` the same roles, divisions and current overrides as `source`.

    Sensitive grants are copied as new requests that the Director must confirm again.
    A reason is required (owner, 15 Nov 2026: it replaces the person's roles).
    """
    _not_self(actor, target)
    reason = (reason or "").strip()
    if not reason:
        raise access.AccessError("Give a reason for copying the access.")
    roles = list(Role.objects.filter(assignments__user=source))
    warnings = access.set_user_roles(actor, target, roles, reason)
    access.set_user_scope(actor, target, source.all_divisions, list(source.divisions.all()))
    reset_to_role_defaults(actor, target, f"Replaced by access copied from {source.email}")
    for o in source.access_overrides.filter(revoked_at__isnull=True).exclude(
        ends_on__lt=timezone.localdate()
    ):
        create_override(
            actor,
            target,
            effect=o.effect,
            reason=f"Copied from {source.email}: {o.reason}",
            area=o.area,
            level=o.level,
            action=o.action,
            ends_on=o.ends_on,
        )
    return warnings


# --- Leavers and inactivity -------------------------------------------------------------


def end_sessions(user: User) -> int:
    """Sign the user out everywhere at once."""
    ended = 0
    for session in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if session.get_decoded().get("_auth_user_id") == str(user.pk):
            session.delete()
            ended += 1
    return ended


def not_ready(user: User) -> str:
    """Why an account cannot be switched on yet ("" when it can): a new user stays inactive
    until the Admin has given at least one role and the divisions they work in."""
    missing = []
    if not user.role_assignments.filter(role__is_active=True).exists():
        missing.append("at least one role")
    if not user.all_divisions and not user.divisions.exists():
        missing.append("the divisions they work in")
    if not missing:
        missing += _expiry_missing(user)
    if not missing:
        return ""
    return f"Give {user.full_name} {' and '.join(missing)} before activating the account."


def _expiry_missing(user: User) -> list[str]:
    """Every login but the Admin's needs an expiry date still to come (owner, 26 Dec 2026)."""
    from . import login_expiry

    if login_expiry.is_admin(user):
        return []
    if user.login_expires_on is None or user.login_expires_on < timezone.localdate():
        return ["a login expiry date that has not passed"]
    return []


@audited("user_deactivated", reason_arg="reason")
@transaction.atomic
def deactivate_user(actor: User | None, target: User, reason: str) -> None:
    """A leaver: account off, signed out everywhere, overrides ended. Records stay."""
    if actor is not None:
        _not_self(actor, target, "account")
    target.is_active = False
    target.save(update_fields=["is_active"])
    _end_open_overrides(target, actor, f"Account deactivated: {reason}".strip())
    end_sessions(target)


def _is_last_active_admin(user: User) -> bool:
    admins = User.objects.filter(
        is_active=True,
        role_assignments__role__code="system_admin",
        role_assignments__role__is_active=True,
    ).distinct()
    return admins.count() <= 1 and admins.filter(pk=user.pk).exists()


def deactivate_inactive_accounts(days: int | None = None) -> list[str]:
    """Deactivate accounts unused for `days` (default 90). Never the last administrator."""
    days = days or settings.INACTIVE_ACCOUNT_DAYS
    cutoff = timezone.now() - timedelta(days=days)
    stale = User.objects.filter(is_active=True).filter(last_login__lt=cutoff) | User.objects.filter(
        is_active=True, last_login__isnull=True, date_joined__lt=cutoff
    )
    deactivated = []
    for user in stale.distinct():
        if _is_last_active_admin(user):
            continue
        deactivate_user(None, user, f"not used for {days} days")
        deactivated.append(user.email)
    return deactivated


@audited("access_expired")
def notify_expired_overrides() -> int:
    """Tell users when temporary access has ended (it already stopped working on its date)."""
    today = timezone.localdate()
    due = AccessOverride.objects.filter(
        revoked_at__isnull=True, ends_on__lt=today, expiry_notified_at__isnull=True
    ).select_related("user")
    sent = 0
    for override in due:
        what = ACTIONS.get(override.action) or (
            f"{AREAS.get(override.area, override.area)} ({override.level})"
        )
        verb = "extra access to" if override.effect == "grant" else "restriction on"
        send_mail(
            subject="SML ERP: temporary access ended",
            message=(
                f"Hello {override.user.full_name},\n\nYour temporary {verb} {what} ended on "
                f"{override.ends_on:%d %B %Y}.\n\nIf you still need it, ask the administrator."
            ),
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[override.user.email],
        )
        override.expiry_notified_at = timezone.now()
        override.save(update_fields=["expiry_notified_at"])
        sent += 1
    return sent


# --- Effective access grid --------------------------------------------------------------


def access_grid(target: User) -> dict:
    """For every area and level: from roles, any override, and the result (spec 1.3)."""
    raw_roles, role_actions = access.role_access(target)
    from_roles = access._expand(raw_roles)
    # An inactive account has no access at all; the grid shows what it will have once
    # activated, and says so (owner, 16 Nov 2026).
    effective = (
        access.effective_access(target) if target.is_active else access.access_once_active(target)
    )
    overrides = list(
        target.access_overrides.filter(revoked_at__isnull=True).exclude(
            ends_on__lt=timezone.localdate()
        )
    )

    def override_for(area="", level="", action=""):
        for o in overrides:
            if (o.area, o.level, o.action) == (area, level, action):
                return {"id": o.id, "effect": o.effect, "status": o.status, "ends_on": o.ends_on}
        return None

    return {
        "inactive": not target.is_active,
        "areas": [
            {
                "area": area,
                "label": label,
                "levels": [
                    {
                        "level": level,
                        "from_roles": level in from_roles.get(area, set()),
                        "override": override_for(area=area, level=level),
                        "effective": effective.has(area, level),
                    }
                    for level in LEVELS
                ],
            }
            for area, label in AREAS.items()
        ],
        "actions": [
            {
                "action": action,
                "label": label,
                "from_roles": action in role_actions,
                "override": override_for(action=action),
                "effective": effective.can(action),
            }
            for action, label in ACTIONS.items()
        ],
        "reports": _report_list(),
    }


# --- Access review ----------------------------------------------------------------------


def current_period(today: date | None = None) -> str:
    today = today or timezone.localdate()
    return f"{today.year}-Q{(today.month - 1) // 3 + 1}"


def sensitive_access(user: User) -> list[str]:
    rights = access.effective_access(user)
    found = [ACTIONS[a] for a in sorted(rights.actions & SENSITIVE_ACTIONS)]
    for area, level in sorted(SENSITIVE_AREA_LEVELS):
        if rights.has(area, level):
            found.append(f"{AREAS[area]} ({level})")
    for area in sorted(SENSITIVE_AREAS):
        if rights.has(area, "view"):
            found.append(AREAS[area])
    return found


def review_rows(period: str) -> list[dict]:
    reviewed = {r.user_id: r for r in AccessReview.objects.filter(period=period)}
    rows = []
    for user in User.objects.filter(is_active=True).order_by("full_name"):
        roles = list(user.role_assignments.select_related("role"))
        overrides = [
            o
            for o in user.access_overrides.filter(revoked_at__isnull=True)
            if o.status in ("active", "pending")
        ]
        review = reviewed.get(user.pk)
        rows.append(
            {
                "user_id": user.pk,
                "email": user.email,
                "full_name": user.full_name,
                "roles": [a.role.name for a in roles],
                "conflicts": [a.conflict_warning for a in roles if a.conflict_warning],
                "overrides": [
                    {
                        "id": o.id,
                        "effect": o.effect,
                        "target": o.action or f"{o.area} {o.level}",
                        "status": o.status,
                        "ends_on": o.ends_on,
                        "reason": o.reason,
                    }
                    for o in overrides
                ],
                "pending_sensitive": sum(o.status == "pending" for o in overrides),
                "sensitive_access": sensitive_access(user),
                "last_login": user.last_login,
                "review": None
                if review is None
                else {
                    "outcome": review.outcome,
                    "reviewed_at": review.reviewed_at,
                    "reviewed_by": review.reviewed_by.email,
                    "note": review.note,
                },
            }
        )
    return rows


@audited("access_reviewed", reason_arg="note")
@transaction.atomic
def record_review(actor: User, target: User, period: str, outcome: str, note: str = ""):
    if not access.effective_access(actor).can("confirm_sensitive_grants"):
        raise AccessError("Only the Director can record the access review.")
    _not_self(actor, target, "access review")
    if outcome not in AccessReview.Outcome.values:
        raise AccessError("Choose confirmed or changed.")
    review, _ = AccessReview.objects.update_or_create(
        user=target,
        period=period,
        defaults={
            "reviewed_by": actor,
            "outcome": outcome,
            "note": note,
            "reviewed_at": timezone.now(),
        },
    )
    return review


# --- Special actions for a whole role (retest round 4) ----------------------------------------

# Never set for a whole role: the sensitive ones go person by person, with the Director's
# confirmation (spec 1.3), and so do the Director's own confirmations and personal data.
NOT_FOR_ROLES = SENSITIVE_ACTIONS | {
    "confirm_sensitive_grants",
    "confirm_limits",
    "confirm_tax_rates",
    "export_personal_data",
}


def role_actions() -> dict:
    """The special actions the Admin may set for a whole role, and which roles have each."""
    roles = list(Role.objects.filter(is_active=True).prefetch_related("actions").order_by("name"))
    editable = [code for code in ACTIONS if code not in NOT_FOR_ROLES]
    return {
        "actions": [{"action": code, "label": ACTIONS[code]} for code in editable],
        "roles": [
            {
                "code": role.code,
                "name": role.name,
                "is_standard": role.is_standard,
                "actions": sorted(a.action for a in role.actions.all() if a.action in editable),
            }
            for role in roles
        ],
        "per_person_only": [
            {"action": c, "label": ACTIONS[c]} for c in ACTIONS if c not in editable
        ],
        "reports": _report_list(),
    }


def _report_list() -> list[dict]:
    """The reports, for the report-by-report grid of See and Download ticks."""
    from .report_rights import REPORTS, action, download_action

    return [
        {"key": k, "label": v[0], "see": action(k), "download": download_action(k)}
        for k, v in REPORTS.items()
    ]


@transaction.atomic
def set_role_action(actor: User, role: Role, action: str, on: bool, reason: str) -> None:
    """Give or take a special action from everyone holding the role. Recorded in the audit
    log with the reason; a person's own grants and removals still apply on top."""
    if not access.effective_access(actor).has("users", "manage"):
        raise AccessError("Only the Admin changes roles.")
    reason = (reason or "").strip()
    if not reason:
        raise AccessError("A reason is required.")
    if action not in ACTIONS:
        raise AccessError("Unknown special action.")
    if action in NOT_FOR_ROLES:
        raise AccessError(
            f'"{ACTIONS[action]}" is given person by person, with the Director\'s confirmation.'
        )
    if not role.is_active:
        raise AccessError(f"The role {role.name} is switched off.")
    event = "role_action_granted" if on else "role_action_removed"
    with audit_context(event, f"{role.name}: {ACTIONS[action]}. {reason}"):
        found = role.actions.filter(action=action)
        if on and not found.exists():
            role.actions.create(action=action)
        elif not on:
            found.delete()


# --- Report rights, many at once (owner, 26 Dec 2026) --------------------------------------


def _report_changes(changes) -> dict[str, bool]:
    """{action: on} for report rights only ("See report", "Download report" and "Download
    all reports"); anything else is refused, so this cannot be used for other actions."""
    from .report_rights import ACTIONS as REPORT_ACTIONS

    wanted: dict[str, bool] = {}
    for change in changes or []:
        code = str((change or {}).get("action") or "")
        if code not in REPORT_ACTIONS:
            raise AccessError("Only report rights can be changed here.")
        wanted[code] = bool(change.get("on"))
    if not wanted:
        raise AccessError("Nothing to change.")
    return wanted


@transaction.atomic
def set_role_report_rights(actor: User, role: Role, changes, reason: str) -> int:
    """Tick or untick several report rights of one role in one go; each change is recorded
    in the audit log like a single one. Returns how many changed."""
    wanted = _report_changes(changes)
    held = set(role.actions.values_list("action", flat=True))
    changed = 0
    for code, on in wanted.items():
        if on != (code in held):
            set_role_action(actor, role, code, on, reason)
            changed += 1
    return changed


@transaction.atomic
def set_person_report_rights(actor: User, target: User, changes, reason: str) -> int:
    """Give or take several report rights from one person in one go, over what their roles
    give: an earlier grant or removal is ended where that is enough, otherwise a new one is
    made. Each change is recorded in the audit log. Returns how many changed."""
    _not_self(actor, target)
    if not access.effective_access(actor).has("users", "manage"):
        raise AccessError("Only the Admin changes access.")
    reason = (reason or "").strip()
    if not reason:
        raise AccessError("A reason is required.")
    wanted = _report_changes(changes)
    _, from_roles = access.role_access(target)
    open_overrides = list(
        target.access_overrides.filter(revoked_at__isnull=True)
        .exclude(ends_on__lt=timezone.localdate())
        .exclude(action="")
    )
    changed = 0
    for code, on in wanted.items():
        mine = [o for o in open_overrides if o.action == code]
        has = (code in from_roles or any(o.effect == "grant" for o in mine)) and not any(
            o.effect == "remove" for o in mine
        )
        if on == has:
            continue
        for o in mine:  # end what stands in the way
            revoke_override(actor, o, reason)
        if on != (code in from_roles):
            effect = AccessOverride.Effect.GRANT if on else AccessOverride.Effect.REMOVE
            create_override(actor, target, effect=effect, reason=reason, action=code)
        changed += 1
    target.__dict__.pop("_effective_access", None)
    return changed
