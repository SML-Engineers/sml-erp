"""Login expiry dates (owner, 26 Dec 2026): every login except the Admin's has an expiry date;
an expired login is told to contact the Admin; the Admin brings it back with a new date."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.core import login_expiry
from apps.core.models import AuditEvent, LoginEvent, Notification, User

from .conftest import enable_two_factor, login
from .test_access import as_user, person

pytestmark = pytest.mark.django_db

ME = "/api/v1/auth/me/"
PROTECTED = "/api/v1/auth/login-history/"


def today():
    return timezone.localdate()


def days(n):
    return (today() + timedelta(days=n)).isoformat()


@pytest.fixture
def admin():
    return person("admin@sml.lk", "system_admin", all_divisions=True)


@pytest.fixture
def clerk():
    user = person("clerk@sml.lk", "clerk", all_divisions=True)
    user.login_expires_on = today() + timedelta(days=30)
    user.totp_confirmed_at = None  # signs in with the password alone
    user.save()
    return user


def expire(user, ago=1):
    User.objects.filter(pk=user.pk).update(login_expires_on=today() - timedelta(days=ago))


# --- Creating a login --------------------------------------------------------------------


def test_a_new_login_needs_an_expiry_date(admin):
    response = as_user(admin).post(
        "/api/v1/users/", {"email": "new@sml.lk", "full_name": "New"}, format="json"
    )
    assert response.status_code == 400
    assert response.json()["login_expires_on"] == ["Give the date the login expires."]
    assert not User.objects.filter(email="new@sml.lk").exists()


def test_the_expiry_date_cannot_be_in_the_past(admin):
    response = as_user(admin).post(
        "/api/v1/users/",
        {"email": "new@sml.lk", "full_name": "New", "login_expires_on": days(-1)},
        format="json",
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "The expiry date cannot be in the past."


def test_a_new_login_keeps_its_expiry_date(admin):
    response = as_user(admin).post(
        "/api/v1/users/",
        {"email": "new@sml.lk", "full_name": "New", "login_expires_on": days(90)},
        format="json",
    )
    assert response.status_code == 201
    assert response.json()["login_expires_on"] == days(90)
    assert User.objects.get(email="new@sml.lk").login_expires_on.isoformat() == days(90)


def test_a_login_without_a_date_cannot_be_switched_on(admin):
    """A login made before the rule, or one whose date has passed, needs a date to be activated."""
    user = person("old@sml.lk", "clerk", all_divisions=True)
    User.objects.filter(pk=user.pk).update(is_active=False)
    client = as_user(admin)
    refused = client.patch(f"/api/v1/users/{user.pk}/", {"is_active": True}, format="json")
    assert refused.status_code == 400
    assert "login expiry date" in refused.json()["detail"]

    done = client.patch(
        f"/api/v1/users/{user.pk}/",
        {"is_active": True, "login_expires_on": days(60)},
        format="json",
    )
    assert done.status_code == 200
    assert done.json()["is_active"] is True


def test_an_admin_is_switched_on_without_a_date(admin):
    other = person("admin2@sml.lk", "system_admin", all_divisions=True)
    User.objects.filter(pk=other.pk).update(is_active=False)
    response = as_user(admin).patch(
        f"/api/v1/users/{other.pk}/", {"is_active": True}, format="json"
    )
    assert response.status_code == 200


# --- Signing in --------------------------------------------------------------------------


def test_a_login_works_through_the_last_day(client, clerk):
    User.objects.filter(pk=clerk.pk).update(login_expires_on=today())
    assert login(client, "clerk@sml.lk").json()["status"] == "ok"


def test_an_expired_login_is_told_to_contact_the_admin(client, clerk):
    expire(clerk)
    response = login(client, "clerk@sml.lk")
    assert response.status_code == 403
    body = response.json()
    assert body["status"] == "expired"
    assert body["detail"].startswith("Your login expired on ")
    assert body["detail"].endswith("Please contact the Admin to reactivate your account.")
    assert client.get(ME).json()["authenticated"] is False
    assert client.get(PROTECTED).status_code == 403
    assert LoginEvent.objects.filter(user=clerk, outcome="expired").count() == 1


def test_a_wrong_password_on_an_expired_login_gets_the_usual_answer(client, clerk):
    """The message to contact the Admin only follows a correct password."""
    expire(clerk)
    wrong = login(client, "clerk@sml.lk", password="not-it-at-all")
    unknown = login(client, "nobody@sml.lk", password="not-it-at-all")
    assert wrong.status_code == unknown.status_code == 400
    assert wrong.json() == unknown.json()


def test_the_admin_login_never_expires(client, admin):
    User.objects.filter(pk=admin.pk).update(login_expires_on=today() - timedelta(days=10))
    User.objects.filter(pk=admin.pk).update(totp_confirmed_at=None)
    assert login(client, "admin@sml.lk").json()["status"] == "ok"


def test_a_director_login_expires_too(client):
    director = person("dir@sml.lk", "director", all_divisions=True)
    User.objects.filter(pk=director.pk).update(totp_confirmed_at=None)
    expire(director)
    assert login(client, "dir@sml.lk").json()["status"] == "expired"


def test_a_login_made_before_the_rule_keeps_working(client, make_user):
    make_user(email="old@sml.lk")
    assert login(client, "old@sml.lk").json()["status"] == "ok"


def test_an_expired_login_is_refused_at_the_two_factor_step(client, make_user):
    user = make_user(email="tf@sml.lk", login_expires_on=today() + timedelta(days=5))
    totp, _ = enable_two_factor(client, user)
    assert login(client, "tf@sml.lk").json()["status"] == "two_factor_required"
    expire(user)
    response = client.post("/api/v1/auth/login/verify/", {"code": totp.now()}, format="json")
    assert response.status_code == 403
    assert response.json()["status"] == "expired"
    assert client.get(ME).json()["authenticated"] is False


def test_someone_signed_in_is_signed_out_when_the_date_passes(client, clerk):
    assert login(client, "clerk@sml.lk").json()["status"] == "ok"
    assert client.get(PROTECTED).status_code == 200
    expire(clerk)

    assert client.get(PROTECTED).status_code == 403
    me = client.get(ME).json()
    assert me["authenticated"] is False
    assert me["signed_out_reason"] == "expired"
    assert "contact the Admin" in me["expired_message"]
    assert LoginEvent.objects.filter(user=clerk, outcome="expired").exists()


# --- The Admin gives a new date ----------------------------------------------------------


def test_the_admin_reactivates_an_expired_login_with_a_new_date(client, admin, clerk):
    expire(clerk)
    roles_before = list(clerk.role_assignments.values_list("role__code", flat=True))
    response = as_user(admin).patch(
        f"/api/v1/users/{clerk.pk}/", {"login_expires_on": days(180)}, format="json"
    )
    assert response.status_code == 200
    assert response.json()["login_expires_on"] == days(180)
    assert response.json()["login_expiry_state"] == "ok"

    assert login(client, "clerk@sml.lk").json()["status"] == "ok"
    clerk.refresh_from_db()
    assert list(clerk.role_assignments.values_list("role__code", flat=True)) == roles_before

    event = AuditEvent.objects.filter(related_user=clerk, event="login_reactivated").get()
    assert event.actor == admin
    assert days(180) in str(event.changes["login_expires_on"])


def test_changing_a_date_that_has_not_passed_is_audited_too(admin, clerk):
    as_user(admin).patch(f"/api/v1/users/{clerk.pk}/", {"login_expires_on": days(5)}, format="json")
    assert AuditEvent.objects.filter(related_user=clerk, event="login_expiry_set").exists()


def test_the_new_date_cannot_be_in_the_past(admin, clerk):
    expire(clerk, ago=3)
    response = as_user(admin).patch(
        f"/api/v1/users/{clerk.pk}/", {"login_expires_on": days(-1)}, format="json"
    )
    assert response.status_code == 400
    assert login_expiry.is_expired(User.objects.get(pk=clerk.pk))


def test_nobody_extends_their_own_login(clerk):
    """Someone given the Users area to manage still cannot move their own date."""
    manager = person("manager@sml.lk", "system_admin", "clerk", all_divisions=True)
    response = as_user(manager).patch(
        f"/api/v1/users/{manager.pk}/", {"login_expires_on": days(400)}, format="json"
    )
    assert response.status_code == 403


def test_only_the_users_area_may_set_a_date(clerk):
    other = person("other@sml.lk", "clerk", all_divisions=True)
    response = as_user(clerk).patch(
        f"/api/v1/users/{other.pk}/", {"login_expires_on": days(400)}, format="json"
    )
    assert response.status_code == 403


def test_the_users_list_shows_which_logins_need_a_date(admin, clerk):
    person("old@sml.lk", "clerk", all_divisions=True)
    gone = person("gone@sml.lk", "clerk", all_divisions=True)
    expire(gone)
    soon = person("soon@sml.lk", "clerk", all_divisions=True)
    User.objects.filter(pk=soon.pk).update(login_expires_on=today() + timedelta(days=3))
    rows = {
        u["email"]: u["login_expiry_state"] for u in as_user(admin).get("/api/v1/users/").json()
    }
    assert rows == {
        "admin@sml.lk": "admin",
        "clerk@sml.lk": "ok",
        "old@sml.lk": "missing",
        "gone@sml.lk": "expired",
        "soon@sml.lk": "expiring",
    }


# --- Warning before expiry ---------------------------------------------------------------


def test_the_person_and_the_admin_are_warned_a_week_before(admin, clerk):
    User.objects.filter(pk=clerk.pk).update(login_expires_on=today() + timedelta(days=7))
    later = person("later@sml.lk", "clerk", all_divisions=True)
    User.objects.filter(pk=later.pk).update(login_expires_on=today() + timedelta(days=8))

    assert login_expiry.warn_expiring() == 1
    mine = Notification.objects.get(user=clerk, event="login_expiring")
    assert mine.title.startswith("Your login expires on ")
    told = Notification.objects.get(user=admin, event="login_expiring")
    assert told.link == f"/admin/users/{clerk.pk}"

    assert login_expiry.warn_expiring() == 0  # once per date
    assert Notification.objects.filter(event="login_expiring").count() == 2


def test_a_new_date_is_warned_about_again(admin, clerk):
    User.objects.filter(pk=clerk.pk).update(login_expires_on=today() + timedelta(days=2))
    login_expiry.warn_expiring()
    as_user(admin).patch(f"/api/v1/users/{clerk.pk}/", {"login_expires_on": days(4)}, format="json")
    assert login_expiry.warn_expiring() == 1


def test_admins_are_not_warned_about_their_own_login(admin):
    User.objects.filter(pk=admin.pk).update(login_expires_on=today() + timedelta(days=2))
    assert login_expiry.warn_expiring() == 0
