"""Login expiry dates (owner, 26 Dec 2026).

Every login except the Admin's carries an expiry date, given when the login is created. The
login works until the end of that day, Sri Lanka time. After it, a correct password is answered
with a message to contact the Admin (a wrong one gets the usual answer, so nothing is revealed
about which accounts exist), and anyone still signed in is signed out on their next request.
The Admin brings the same account back, with its roles and history, by giving a new date.

Logins made before this rule have no date and keep working; the Users page shows the Admin
which of them still need one.
"""

from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone

from .access import AccessError
from .audit import audit_context
from .models import User

ADMIN_ROLE = "system_admin"
WARN_DAYS = 7  # the person and the Admin are told this many days before a login expires

EXPIRED_MESSAGE = (
    "Your login expired on {date}. Please contact the Admin to reactivate your account."
)


def is_admin(user: User) -> bool:
    """The Admin's login never expires."""
    return user.role_assignments.filter(role__code=ADMIN_ROLE, role__is_active=True).exists()


def is_expired(user: User, today: date | None = None) -> bool:
    if user.login_expires_on is None:
        return False
    if user.login_expires_on >= (today or timezone.localdate()):
        return False
    return not is_admin(user)


def expired_message(user: User) -> str:
    return EXPIRED_MESSAGE.format(date=f"{user.login_expires_on:%d %B %Y}".lstrip("0"))


def state(user: User, today: date | None = None) -> str:
    """For the Admin's pages: admin, missing, expired, expiring (within WARN_DAYS) or ok."""
    today = today or timezone.localdate()
    if is_admin(user):
        return "admin"
    if user.login_expires_on is None:
        return "missing"
    if user.login_expires_on < today:
        return "expired"
    if user.login_expires_on <= today + timedelta(days=WARN_DAYS):
        return "expiring"
    return "ok"


def check_new_date(value: date | None) -> date:
    if value is None:
        raise AccessError("Give the date the login expires.")
    if value < timezone.localdate():
        raise AccessError("The expiry date cannot be in the past.")
    return value


@transaction.atomic
def set_expiry(actor: User, target: User, value: date | None) -> User:
    """Give a login a new expiry date. A login that had expired works again at once, with the
    same roles, divisions and history. Recorded in the audit log."""
    if actor.pk == target.pk:
        raise AccessError(
            "You cannot change your own login's expiry date; another administrator must do it."
        )
    check_new_date(value)
    if value == target.login_expires_on:
        return target
    event = "login_reactivated" if is_expired(target) else "login_expiry_set"
    previous = target.login_expires_on
    reason = f"Login expires on {value:%d %b %Y}" + (
        f" (was {previous:%d %b %Y})" if previous else ""
    )
    target.login_expires_on = value
    target.login_expiry_warned_for = None
    with audit_context(event, reason):
        target.save(update_fields=["login_expires_on", "login_expiry_warned_for"])
    return target


def warn_expiring(today: date | None = None) -> int:
    """Tell each person whose login expires within WARN_DAYS, and the Admins, once per date."""
    from .notifications import notify

    today = today or timezone.localdate()
    due = User.objects.filter(
        is_active=True,
        login_expires_on__gte=today,
        login_expires_on__lte=today + timedelta(days=WARN_DAYS),
    ).order_by("login_expires_on", "full_name")
    admins = list(
        User.objects.filter(
            is_active=True,
            role_assignments__role__code=ADMIN_ROLE,
            role_assignments__role__is_active=True,
        ).distinct()
    )
    warned = 0
    for user in due:
        if user.login_expiry_warned_for == user.login_expires_on or is_admin(user):
            continue
        when = f"{user.login_expires_on:%d %B %Y}".lstrip("0")
        with transaction.atomic():
            notify(
                [user],
                "login_expiring",
                title=f"Your login expires on {when}",
                body="Ask the Admin for a new expiry date if you still need to sign in after it.",
            )
            notify(
                [a for a in admins if a.pk != user.pk],
                "login_expiring",
                title=f"{user.full_name}'s login expires on {when}",
                body="Give a new expiry date on their user page if they still need to sign in.",
                link=f"/admin/users/{user.pk}",
            )
            user.login_expiry_warned_for = user.login_expires_on
            user.save(update_fields=["login_expiry_warned_for"])
        warned += 1
    return warned
