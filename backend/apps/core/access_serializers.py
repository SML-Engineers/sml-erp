from rest_framework import serializers

from .access import effective_access, kept_from_money, sees_all_divisions
from .models import AccessOverride, Division, Role, User


class DivisionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Division
        fields = ["id", "code", "name", "division_type", "is_active"]


class RolePermissionInput(serializers.Serializer):
    area = serializers.CharField(max_length=40)
    level = serializers.CharField(max_length=10)
    note = serializers.CharField(max_length=100, required=False, allow_blank=True, default="")


class RoleSerializer(serializers.ModelSerializer):
    permissions = serializers.SerializerMethodField()
    actions = serializers.SerializerMethodField()

    class Meta:
        model = Role
        fields = [
            "id",
            "code",
            "name",
            "description",
            "is_standard",
            "is_active",
            "permissions",
            "actions",
        ]

    def get_permissions(self, role):
        return [
            {"area": p.area, "level": p.level, "note": p.note}
            for p in role.permissions.order_by("area", "level")
        ]

    def get_actions(self, role):
        return sorted(role.actions.values_list("action", flat=True))


class RoleInput(serializers.Serializer):
    code = serializers.SlugField(max_length=50)
    name = serializers.CharField(max_length=100)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    permissions = RolePermissionInput(many=True)
    actions = serializers.ListField(child=serializers.CharField(max_length=40), default=list)


class UserSerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField()
    pending_roles = serializers.SerializerMethodField()
    # admin, missing, expired, expiring or ok (apps.core.login_expiry).
    login_expiry_state = serializers.SerializerMethodField()
    divisions = serializers.SlugRelatedField(many=True, read_only=True, slug_field="code")

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "full_name",
            "is_active",
            "two_factor_required",
            "two_factor_enabled",
            "must_change_password",
            "all_divisions",
            "divisions",
            "roles",
            "pending_roles",
            "last_login",
            "date_joined",
            "login_expires_on",
            "login_expiry_state",
        ]

    def get_login_expiry_state(self, user):
        from .login_expiry import state

        return state(user)

    def get_roles(self, user):
        return [
            {
                "code": a.role.code,
                "name": a.role.name,
                "assigned_at": a.assigned_at,
                "reason": a.reason,
                "conflict_warning": a.conflict_warning,
            }
            for a in user.role_assignments.select_related("role").order_by("role__name")
        ]

    def get_pending_roles(self, user):
        """Roles given but waiting for the Director (owner, 15 Nov 2026); they do not work yet."""
        return [role_request(r) for r in user.role_requests.filter(status="waiting")]


class UserCreateInput(serializers.Serializer):
    email = serializers.EmailField()
    full_name = serializers.CharField(max_length=150)
    # Owner, 26 Dec 2026: given when the login is made; not used once the person is an Admin.
    login_expires_on = serializers.DateField(
        error_messages={
            "required": "Give the date the login expires.",
            "null": "Give the date the login expires.",
        }
    )


class UserUpdateInput(serializers.Serializer):
    full_name = serializers.CharField(max_length=150, required=False)
    is_active = serializers.BooleanField(required=False)
    login_expires_on = serializers.DateField(required=False)


class UserRolesInput(serializers.Serializer):
    roles = serializers.ListField(child=serializers.SlugField(max_length=50))
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class UserScopeInput(serializers.Serializer):
    all_divisions = serializers.BooleanField()
    divisions = serializers.ListField(
        child=serializers.CharField(max_length=2), required=False, default=list
    )


def access_payload(user: User) -> dict:
    data = effective_access(user).as_dict()
    data["divisions"] = (
        "all" if sees_all_divisions(user) else sorted(user.divisions.values_list("code", flat=True))
    )
    # The Admin is kept apart from money: the menu hides supplier invoices and payables.
    data["kept_from_money"] = kept_from_money(user)
    return data


class OverrideSerializer(serializers.ModelSerializer):
    status = serializers.CharField(read_only=True)
    created_by = serializers.SlugRelatedField(read_only=True, slug_field="email")
    confirmed_by = serializers.SlugRelatedField(read_only=True, slug_field="email")
    revoked_by = serializers.SlugRelatedField(read_only=True, slug_field="email")

    class Meta:
        model = AccessOverride
        fields = [
            "id",
            "user",
            "area",
            "level",
            "action",
            "effect",
            "reason",
            "ends_on",
            "is_sensitive",
            "status",
            "created_by",
            "created_at",
            "confirmed_by",
            "confirmed_at",
            "revoked_by",
            "revoked_at",
            "revoke_reason",
        ]


class OverrideInput(serializers.Serializer):
    effect = serializers.ChoiceField(choices=["grant", "remove"])
    area = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    level = serializers.CharField(max_length=10, required=False, allow_blank=True, default="")
    action = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    reason = serializers.CharField()
    ends_on = serializers.DateField(required=False, allow_null=True, default=None)


class ReasonInput(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class CopyAccessInput(serializers.Serializer):
    source_user = serializers.IntegerField()
    reason = serializers.CharField(required=False, allow_blank=True, default="")


class ReviewInput(serializers.Serializer):
    user = serializers.IntegerField()
    outcome = serializers.ChoiceField(choices=["confirmed", "changed"])
    note = serializers.CharField(required=False, allow_blank=True, default="")
    period = serializers.CharField(max_length=7, required=False, default="")


def role_request(r) -> dict:
    return {
        "id": r.id,
        "user_id": r.user_id,
        "user": r.user.full_name,
        "email": r.user.email,
        "code": r.role.code,
        "name": r.role.name,
        "reason": r.reason,
        "conflict_warning": r.conflict_warning,
        "requested_by": r.requested_by.full_name,
        "requested_by_id": r.requested_by_id,
        "requested_at": r.requested_at,
    }
