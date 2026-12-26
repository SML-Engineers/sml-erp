import type { NoticeChange } from "./notice";
import type { Level } from "./access";
import { apiGet, apiPost, apiSend } from "./client";

export interface RoleSummary {
  code: string;
  name: string;
  assigned_at: string;
  reason: string;
  conflict_warning: string;
}

export interface UserRecord {
  id: number;
  email: string;
  full_name: string;
  is_active: boolean;
  two_factor_required: boolean;
  two_factor_enabled: boolean;
  must_change_password: boolean;
  all_divisions: boolean;
  divisions: string[];
  roles: RoleSummary[];
  /** Roles given but waiting for the Director (owner, 15 Nov 2026); they do not work yet. */
  pending_roles?: RoleRequestRow[];
  last_login: string | null;
  date_joined: string;
  /** Every login except the Admin's has one (owner, 26 Dec 2026); "YYYY-MM-DD". */
  login_expires_on: string | null;
  login_expiry_state: LoginExpiryState;
}

export type LoginExpiryState = "admin" | "missing" | "expired" | "expiring" | "ok";

export interface Role {
  id: number;
  code: string;
  name: string;
  description: string;
  is_standard: boolean;
  is_active: boolean;
}

export interface Division {
  id: number;
  code: string;
  name: string;
  division_type?: "production" | "shared";
}

export interface OverrideInfo {
  id: number;
  effect: "grant" | "remove";
  status: OverrideStatus;
  ends_on: string | null;
}

export type OverrideStatus = "active" | "pending" | "revoked" | "expired";

export interface AccessGrid {
  user: UserRecord;
  /** The account is switched off: the grid shows what it will have once switched on. */
  inactive?: boolean;
  areas: {
    area: string;
    label: string;
    levels: { level: Level; from_roles: boolean; override: OverrideInfo | null; effective: boolean }[];
  }[];
  actions: {
    action: string;
    label: string;
    from_roles: boolean;
    override: OverrideInfo | null;
    effective: boolean;
  }[];
  reports?: ReportRight[];
}

export interface Override {
  id: number;
  area: string;
  level: string;
  action: string;
  effect: "grant" | "remove";
  reason: string;
  ends_on: string | null;
  is_sensitive: boolean;
  status: OverrideStatus;
  created_by: string;
  created_at: string;
  confirmed_by: string | null;
  revoked_by: string | null;
  revoke_reason: string;
}

export interface ReviewRow {
  user_id: number;
  email: string;
  full_name: string;
  roles: string[];
  conflicts: string[];
  overrides: { id: number; effect: string; target: string; status: string; ends_on: string | null }[];
  pending_sensitive: number;
  sensitive_access: string[];
  last_login: string | null;
  review: { outcome: string; reviewed_at: string; reviewed_by: string; note: string } | null;
}

export interface OverrideRequest {
  effect: "grant" | "remove";
  area?: string;
  level?: string;
  action?: string;
  reason: string;
  ends_on?: string | null;
}

export const listUsers = () => apiGet<UserRecord[]>("/users/");
export const createUser = (email: string, full_name: string, login_expires_on: string) =>
  apiPost<UserRecord & { temporary_password: string }>("/users/", { email, full_name, login_expires_on });
export const listRoles = () => apiGet<Role[]>("/roles/");
export const listDivisions = () => apiGet<Division[]>("/divisions/");
export const getAccessGrid = (id: number) => apiGet<AccessGrid>(`/users/${id}/access/`);
export const listOverrides = (id: number) => apiGet<Override[]>(`/users/${id}/overrides/`);
export const createOverride = (id: number, body: OverrideRequest) =>
  apiPost<Override>(`/users/${id}/overrides/`, body);
export const confirmOverride = (id: number) => apiPost<Override>(`/overrides/${id}/confirm/`);
export const revokeOverride = (id: number, reason: string) =>
  apiPost<Override>(`/overrides/${id}/revoke/`, { reason });
export const setUserRoles = (id: number, roles: string[], reason: string) =>
  apiSend<{ user: UserRecord; warnings: string[] }>("PUT", `/users/${id}/roles/`, {
    roles,
    reason,
  });
export const setUserScope = (id: number, all_divisions: boolean, divisions: string[]) =>
  apiSend<UserRecord>("PUT", `/users/${id}/scope/`, { all_divisions, divisions });
export const resetOverrides = (id: number, reason: string) =>
  apiPost<{ ended: number }>(`/users/${id}/reset-overrides/`, { reason });
export const copyAccess = (id: number, source_user: number, reason: string) =>
  apiPost<{ user: UserRecord; warnings: string[] }>(`/users/${id}/copy-access/`, {
    source_user,
    reason,
  });
export const deactivateUser = (id: number, reason: string) =>
  apiPost<UserRecord>(`/users/${id}/deactivate/`, { reason });
export const reactivateUser = (id: number, login_expires_on?: string) =>
  apiSend<UserRecord>("PATCH", `/users/${id}/`, login_expires_on ? { is_active: true, login_expires_on } : { is_active: true });
/** A new expiry date; an expired login works again at once (owner, 26 Dec 2026). */
export const setLoginExpiry = (id: number, login_expires_on: string) =>
  apiSend<UserRecord>("PATCH", `/users/${id}/`, { login_expires_on });
export const getReview = () => apiGet<{ period: string; rows: ReviewRow[] }>("/access-review/");
export const recordReview = (user: number, outcome: "confirmed" | "changed", note = "") =>
  apiPost<{ period: string; rows: ReviewRow[] }>("/access-review/", { user, outcome, note });

// --- Password resets: the Admin asks, the Director approves, the Admin makes the password ---

export interface PasswordResetRow {
  id: number;
  status: "waiting" | "approved" | "refused" | "done" | "lapsed";
  with_authenticator: boolean;
  reason: string;
  requested_by: string;
  requested_at: string;
  decided_by: string | null;
  decided_at: string | null;
  decision_reason: string;
  issued_at: string | null;
  can_decide: boolean;
  can_issue: boolean;
}

export const listPasswordResets = (userId: number) =>
  apiGet<{ can_request: boolean; resets: PasswordResetRow[] }>(`/users/${userId}/password-resets/`);
export const requestPasswordReset = (userId: number, reason: string, withAuthenticator: boolean) =>
  apiPost<PasswordResetRow>(`/users/${userId}/password-resets/`, { reason, with_authenticator: withAuthenticator });
export const decidePasswordReset = (id: number, approve: boolean, reason: string) =>
  apiPost<PasswordResetRow>(`/password-resets/${id}/${approve ? "approve" : "refuse"}/`, { reason });
export const issuePasswordReset = (id: number) =>
  apiPost<PasswordResetRow & { temporary_password: string }>(`/password-resets/${id}/issue/`);

// --- Access waiting for the Director (owner, 15 Nov 2026) ---

export interface RoleRequestRow {
  id: number;
  user_id: number;
  user: string;
  email: string;
  code: string;
  name: string;
  reason: string;
  conflict_warning: string;
  requested_by: string;
  requested_by_id: number;
  requested_at: string;
  mine?: boolean;
}

export interface AccessToConfirm {
  can_confirm: boolean;
  roles: RoleRequestRow[];
  grants: (Override & { user_name: string; user_id: number; mine: boolean; label?: string; created_by_name?: string })[];
  resets: (PasswordResetRow & { user_name: string; user_id: number })[];
  /** A change to the top-bar notice waiting for the Director (owner, 21 Nov 2026). */
  notice?: NoticeChange | null;
}

export const accessToConfirmKey = ["access-to-confirm"];
export const getAccessToConfirm = () => apiGet<AccessToConfirm>("/access-to-confirm/");
export const confirmRole = (id: number) => apiPost<RoleRequestRow>(`/role-requests/${id}/confirm/`);
export const refuseRole = (id: number, reason: string) => apiPost<RoleRequestRow>(`/role-requests/${id}/refuse/`, { reason });

/** Retest round 4 (owner): special actions the Admin sets for a whole role. */
export interface RoleActions {
  actions: { action: string; label: string }[];
  roles: { code: string; name: string; is_standard: boolean; actions: string[] }[];
  per_person_only: { action: string; label: string }[];
  reports: ReportRight[];
}
/** One report's two rights (owner, 26 Dec 2026): the action codes of "See report" and
 * "Download report". */
export interface ReportRight {
  key: string;
  label: string;
  see: string;
  download: string;
}
export type RightChange = { action: string; on: boolean };
export const setRoleReportRights = (role: string, changes: RightChange[], reason: string) =>
  apiSend<RoleActions>("PUT", `/roles/${encodeURIComponent(role)}/report-rights/`, { changes, reason });
export const setUserReportRights = (id: number, changes: RightChange[], reason: string) =>
  apiSend<AccessGrid>("PUT", `/users/${id}/report-rights/`, { changes, reason });
export const roleActionsKey = ["role-actions"];
export const getRoleActions = () => apiGet<RoleActions>("/roles/actions/");
export const setRoleAction = (input: { role: string; action: string; on: boolean; reason: string }) =>
  apiSend<RoleActions>("PUT", "/roles/actions/", input);
