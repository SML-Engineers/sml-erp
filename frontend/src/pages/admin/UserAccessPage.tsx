import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";

import { can, canDo, DOWNLOAD_REPORTS, type Level } from "../../api/access";
import {
  confirmOverride,
  copyAccess,
  createOverride,
  deactivateUser,
  getAccessGrid,
  listDivisions,
  listOverrides,
  listRoles,
  listUsers,
  reactivateUser,
  setLoginExpiry,
  resetOverrides,
  revokeOverride,
  setUserReportRights,
  setUserRoles,
  setUserScope,
  type AccessGrid,
  type OverrideInfo,
  type UserRecord,
} from "../../api/admin";
import { getAuditLog } from "../../api/audit";
import type { CurrentUser } from "../../api/auth";
import { ApiError } from "../../api/client";
import AuditTable from "../../components/AuditTable";
import PasswordResetPanel from "../../components/PasswordResetPanel";
import ReportRightsGrid from "../../components/ReportRightsGrid";
import SectionScopePanel from "../../components/SectionScopePanel";
import { factoryToday } from "../../lib/time";

const LEVELS: Level[] = ["view", "enter", "approve", "manage"];

function errorText(error: unknown, fallback: string) {
  return error instanceof ApiError && error.detail ? error.detail : fallback;
}

function warningsOf(error: unknown): string[] {
  const body = error instanceof ApiError ? (error.body as { warnings?: string[] } | null) : null;
  return body?.warnings ?? [];
}

/** One cell of the access grid: what the roles give, any override, and the result. */
function cellMark(fromRoles: boolean, override: OverrideInfo | null, effective: boolean) {
  if (override?.status === "pending") return { mark: "…", kind: "pending" };
  if (override?.effect === "remove") return { mark: "−", kind: "removed" };
  if (override?.effect === "grant" && effective) return { mark: "+", kind: "granted" };
  if (effective && fromRoles) return { mark: "●", kind: "role" };
  return { mark: "", kind: "none" };
}

type Target = { area?: string; level?: Level; action?: string; label: string; held: boolean };

export default function UserAccessPage({ me }: { me: CurrentUser }) {
  const { t } = useTranslation();
  const id = Number(useParams().id);
  const queryClient = useQueryClient();

  const grid = useQuery({ queryKey: ["user-access", id], queryFn: () => getAccessGrid(id) });
  const overrides = useQuery({ queryKey: ["overrides", id], queryFn: () => listOverrides(id) });
  const canManage = can(me.access, "users", "manage");
  const canConfirm = canDo(me.access, "confirm_sensitive_grants");
  // Kept here: the roles panel starts again after saving, and the message must stay.
  const [rolesSaved, setRolesSaved] = useState(false);

  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ["user-access", id] });
    void queryClient.invalidateQueries({ queryKey: ["overrides", id] });
    void queryClient.invalidateQueries({ queryKey: ["users"] });
    void queryClient.invalidateQueries({ queryKey: ["audit"] });
  };

  if (grid.isPending) return <p className="page-message">{t("common.loading")}</p>;
  if (grid.isError) return <p className="page-message">{errorText(grid.error, t("common.error"))}</p>;

  const user = grid.data.user;
  const own = user.email === me.email;

  return (
    <main className="page">
      <p className="breadcrumb">
        <Link to="/">{t("app.name")}</Link> › <Link to="/admin/users">{t("users.title")}</Link>
      </p>
      <h1>{user.full_name}</h1>
      <p className="muted">
        {user.email} · {user.is_active ? t("users.active") : user.last_login ? t("users.inactive") : t("users.notYetActive")}
        {user.two_factor_required &&
          ` · ${user.two_factor_enabled ? t("access.twoFactorOn") : t("access.twoFactorOwed")}`}
      </p>
      {own && <p className="notice">{t("access.ownAccount")}</p>}

      {canManage && !own && <Lifecycle user={user} onDone={refresh} />}
      {!own && <PasswordResetPanel userId={id} name={user.full_name} />}
      {/* Keyed on what they show, so they start again from the saved values after a change
          elsewhere on the page (copy access, reset, a role waiting or confirmed), not only
          after a page refresh. */}
      <RolesPanel
        key={[...user.roles.map((r) => r.code), ...(user.pending_roles ?? []).map((r) => `${r.code}?`)].join()}
        user={user}
        editable={canManage && !own}
        saved={rolesSaved}
        onSaved={(yes) => setRolesSaved(yes)}
        onDone={refresh}
      />
      <ScopePanel
        key={`${user.all_divisions}:${user.divisions.join()}`}
        user={user}
        editable={canManage && !own}
        onDone={refresh}
      />
      <SectionScopePanel userId={id} editable={canManage && !own} />
      <GridPanel grid={grid.data} userId={id} editable={canManage && !own} onDone={refresh} />
      {grid.data.reports && (
        <section className="panel">
          <h2>{t("reportRights.title")}</h2>
          <p className="muted">{t("reportRights.personHelp")}</p>
          <ReportRightsGrid
            reports={grid.data.reports}
            who={user.full_name}
            readOnly={!(canManage && !own)}
            has={(code) => grid.data.actions.some((a) => a.action === code && a.effective)}
            save={async (changes, why) => {
              await setUserReportRights(id, changes, why);
              refresh();
            }}
          />
        </section>
      )}

      <section className="panel">
        <h2>{t("access.overrides")}</h2>
        {overrides.data?.length === 0 && <p className="muted">{t("access.noOverrides")}</p>}
        {overrides.data && overrides.data.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("access.change")}</th>
                  <th>{t("access.reason")}</th>
                  <th>{t("access.until")}</th>
                  <th>{t("users.status")}</th>
                  <th>{t("access.by")}</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {overrides.data.map((o) => (
                  <tr key={o.id}>
                    <td>
                      {o.effect === "grant" ? "+" : "−"}{" "}
                      {o.action
                        ? (grid.data?.actions.find((a) => a.action === o.action)?.label ?? o.action)
                        : `${grid.data?.areas.find((a) => a.area === o.area)?.label ?? o.area} · ${t(`access.level.${o.level}`)}`}
                    </td>
                    <td>{o.reason}</td>
                    <td>{o.ends_on ?? "—"}</td>
                    <td>{t(`access.status.${o.status}`)}</td>
                    <td>{o.created_by}</td>
                    <td className="row-actions">
                      {o.status === "pending" && canConfirm && (
                        <OverrideButton
                          label={t("access.confirm")}
                          run={() => confirmOverride(o.id)}
                          onDone={refresh}
                        />
                      )}
                      {(o.status === "active" || o.status === "pending") && canManage && !own && (
                        <OverrideButton
                          label={t("access.end")}
                          secondary
                          run={() => revokeOverride(o.id, "Ended by administrator")}
                          onDone={refresh}
                        />
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {can(me.access, "audit_logs") && <AuditTrail userId={id} />}
    </main>
  );
}

function AuditTrail({ userId }: { userId: number }) {
  const { t } = useTranslation();
  const trail = useQuery({
    queryKey: ["audit", { user: userId }],
    queryFn: () => getAuditLog({ user: userId, limit: 50 }),
  });
  return (
    <section className="panel">
      <h2>{t("audit.trail")}</h2>
      {trail.data && <AuditTable rows={trail.data} />}
    </section>
  );
}

function OverrideButton(props: {
  label: string;
  secondary?: boolean;
  run: () => Promise<unknown>;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const action = useMutation({ mutationFn: props.run, onSuccess: props.onDone });
  return (
    <>
      <button
        type="button"
        className={props.secondary ? "secondary small" : "small"}
        disabled={action.isPending}
        onClick={() => action.mutate()}
      >
        {props.label}
      </button>
      {action.isError && (
        <span className="form-error" role="alert">
          {" "}
          {errorText(action.error, t("common.error"))}
        </span>
      )}
    </>
  );
}

/** Where the login's expiry date stands (owner, 26 Dec 2026). */
function LoginExpiry({ user }: { user: UserRecord }) {
  const { t } = useTranslation();
  const date = user.login_expires_on ?? "";
  if (user.login_expiry_state === "admin") return <p className="muted">{t("access.expiryAdminNote")}</p>;
  if (user.login_expiry_state === "missing") return <p className="warning-text">{t("access.expiryNone")}</p>;
  if (user.login_expiry_state === "expired")
    return (
      <p className="form-error" role="status">
        {t("access.expiryExpired", { date, name: user.full_name })}
      </p>
    );
  return (
    <p className={user.login_expiry_state === "expiring" ? "warning-text" : "muted"}>{t("access.expiryOk", { date })}</p>
  );
}

type Change = "deactivate" | "reset" | "copy";

/** Account changes. Deactivate, reset and copy first say exactly what will happen and need a
 * reason, then a second press (owner, 15 Nov 2026: "Copy access" used to change the roles at
 * once, with no confirmation and no reason). Activating stays one press. */
function Lifecycle({ user, onDone }: { user: UserRecord; onDone: () => void }) {
  const { t } = useTranslation();
  const [reason, setReason] = useState("");
  const [source, setSource] = useState("");
  const [asking, setAsking] = useState<Change | null>(null);
  const users = useQuery({ queryKey: ["users"], queryFn: listUsers });
  const from = users.data?.find((u) => String(u.id) === source);
  const [expiresOn, setExpiresOn] = useState("");
  const [expirySaved, setExpirySaved] = useState<string | null>(null);
  const act = useMutation({
    mutationFn: (what: Change | "reactivate" | "expiry"): Promise<unknown> => {
      setExpirySaved(null);
      if (what === "deactivate") return deactivateUser(user.id, reason);
      if (what === "reactivate") return reactivateUser(user.id, expiresOn || undefined);
      if (what === "expiry") return setLoginExpiry(user.id, expiresOn).then(() => setExpirySaved(expiresOn));
      if (what === "reset") return resetOverrides(user.id, reason);
      return copyAccess(user.id, Number(source), reason);
    },
    onSuccess: () => {
      setAsking(null);
      setReason("");
      setSource("");
      setExpiresOn("");
      onDone();
    },
  });
  const names = (roles: { name: string }[]) => roles.map((r) => r.name).join(", ") || t("access.noRoles");

  function ask(what: Change) {
    act.reset();
    setAsking(what);
  }

  return (
    <section className="panel">
      <h2>{t("access.account")}</h2>
      <LoginExpiry user={user} />
      {user.login_expiry_state !== "admin" && (
        <div className="inline-form">
          <label>
            {t("access.newExpiry")}
            <input type="date" value={expiresOn} min={factoryToday()} onChange={(e) => setExpiresOn(e.target.value)} />
          </label>
          {user.is_active && (
            <button type="button" disabled={!expiresOn || act.isPending} onClick={() => act.mutate("expiry")}>
              {user.login_expiry_state === "expired" ? t("access.reactivateLogin") : t("access.saveExpiry")}
            </button>
          )}
        </div>
      )}
      {expirySaved && (
        <p className="notice" role="status">
          {t("access.expirySaved", { date: expirySaved })}
        </p>
      )}
      <div className="inline-form">
        {user.is_active ? (
          <button type="button" className="danger" onClick={() => ask("deactivate")}>
            {t("access.deactivate")}
          </button>
        ) : (
          <button type="button" onClick={() => act.mutate("reactivate")}>
            {user.last_login ? t("access.reactivate") : t("access.activate")}
          </button>
        )}
        <button type="button" className="secondary" onClick={() => ask("reset")}>
          {t("access.reset")}
        </button>
      </div>
      <div className="inline-form">
        <label>
          {t("access.copyFrom")}
          <select
            value={source}
            onChange={(e) => {
              setSource(e.target.value);
              setAsking(null);
            }}
          >
            <option value="">—</option>
            {users.data
              ?.filter((u) => u.id !== user.id)
              .map((u) => (
                <option key={u.id} value={u.id}>
                  {u.full_name} ({u.email})
                </option>
              ))}
          </select>
        </label>
        <button type="button" className="secondary" disabled={!source} onClick={() => ask("copy")}>
          {t("access.copy")}
        </button>
      </div>
      {asking && (
        <div className="confirm-box" role="group" aria-label={t("access.confirmTitle")}>
          <p>
            {asking === "copy" &&
              t("access.copyConfirm", {
                name: user.full_name,
                source: from?.full_name ?? "",
                roles: names(from?.roles ?? []),
                current: names(user.roles),
              })}
            {asking === "reset" && t("access.resetConfirm", { name: user.full_name })}
            {asking === "deactivate" && t("access.deactivateConfirm", { name: user.full_name })}
          </p>
          <div className="inline-form">
            <label>
              {t("access.reasonNeeded")}
              <input value={reason} autoFocus onChange={(e) => setReason(e.target.value)} />
            </label>
            <button
              type="button"
              className={asking === "deactivate" ? "danger" : ""}
              disabled={!reason.trim() || act.isPending}
              onClick={() => act.mutate(asking)}
            >
              {t(`access.confirmChange.${asking}`)}
            </button>
            <button type="button" className="secondary" onClick={() => setAsking(null)}>
              {t("access.cancel")}
            </button>
          </div>
        </div>
      )}
      {act.isError && (
        <p className="form-error" role="alert">
          {errorText(act.error, t("common.error"))}
        </p>
      )}
    </section>
  );
}

function RolesPanel(props: {
  user: UserRecord;
  editable: boolean;
  saved: boolean;
  onSaved: (saved: boolean) => void;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const roles = useQuery({ queryKey: ["roles"], queryFn: listRoles });
  const waiting = props.user.pending_roles ?? [];
  // Roles waiting for the Director stay ticked, so saving again does not withdraw them.
  const [chosen, setChosen] = useState<string[]>([...props.user.roles.map((r) => r.code), ...waiting.map((r) => r.code)]);
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: () => setUserRoles(props.user.id, chosen, reason),
    onSuccess: () => {
      props.onSaved(true); // testing T38: say it was saved
      props.onDone();
    },
  });
  const warnings = warningsOf(save.error);
  // Testing T38: a new role needs a reason, which the Director sees when confirming it.
  const had = [...props.user.roles.map((r) => r.code), ...waiting.map((r) => r.code)];
  const adding = chosen.some((code) => !had.includes(code));

  function toggle(code: string) {
    setChosen((now) => (now.includes(code) ? now.filter((c) => c !== code) : [...now, code]));
    props.onSaved(false);
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }

  return (
    <section className="panel">
      <h2>{t("users.roles")}</h2>
      {waiting.length > 0 && (
        <p className="notice" role="status">
          {t("atc.waitingRoles", { roles: waiting.map((r) => r.name).join(", ") })}
        </p>
      )}
      <form onSubmit={submit}>
        <div className="checks">
          {roles.data
            ?.filter((r) => r.is_active || chosen.includes(r.code))
            .map((r) => (
              <label key={r.code} className="check">
                <input
                  type="checkbox"
                  checked={chosen.includes(r.code)}
                  disabled={!props.editable}
                  onChange={() => toggle(r.code)}
                />
                {r.name}
              </label>
            ))}
        </div>
        {props.editable && (
          <div className="inline-form">
            <label>
              {adding ? t("access.reasonForNewRole") : t("access.reason")}
              <input value={reason} required={adding} onChange={(e) => setReason(e.target.value)} />
            </label>
            <button type="submit" disabled={save.isPending || (adding && !reason.trim())}>
              {t("access.saveRoles")}
            </button>
          </div>
        )}
        {props.saved && !save.isError && (
          <p className="notice" role="status" aria-label={t("access.rolesSaved")}>
            {t("access.rolesSaved")}
          </p>
        )}
        {save.isError && (
          <div className="form-error" role="alert">
            <p>{errorText(save.error, t("common.error"))}</p>
            {warnings.length > 0 && (
              <ul>
                {warnings.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            )}
          </div>
        )}
        {save.isSuccess && save.data.warnings.length > 0 && (
          <p className="notice">{t("access.savedWithWarnings")}</p>
        )}
      </form>
    </section>
  );
}

function ScopePanel(props: { user: UserRecord; editable: boolean; onDone: () => void }) {
  const { t } = useTranslation();
  const divisions = useQuery({ queryKey: ["divisions"], queryFn: listDivisions });
  const [all, setAll] = useState(props.user.all_divisions);
  const [chosen, setChosen] = useState<string[]>(props.user.divisions);
  const save = useMutation({
    mutationFn: () => setUserScope(props.user.id, all, all ? [] : chosen),
    onSuccess: props.onDone,
  });

  return (
    <section className="panel">
      <h2>{t("users.divisions")}</h2>
      <div className="checks">
        <label className="check">
          <input
            type="checkbox"
            checked={all}
            disabled={!props.editable}
            onChange={(e) => setAll(e.target.checked)}
          />
          {t("users.allDivisions")}
        </label>
        {divisions.data?.map((d) => (
          <label key={d.code} className="check">
            <input
              type="checkbox"
              checked={all || chosen.includes(d.code)}
              disabled={!props.editable || all}
              onChange={() =>
                setChosen((now) =>
                  now.includes(d.code) ? now.filter((c) => c !== d.code) : [...now, d.code],
                )
              }
            />
            {d.code} {d.name}
          </label>
        ))}
      </div>
      {props.editable && (
        <button type="button" disabled={save.isPending} onClick={() => save.mutate()}>
          {t("access.saveDivisions")}
        </button>
      )}
      {save.isError && (
        <p className="form-error" role="alert">
          {errorText(save.error, t("common.error"))}
        </p>
      )}
    </section>
  );
}

/** Report rights are set in their own grid (owner, 26 Dec 2026), not in the actions list. */
function reportRight(grid: AccessGrid, action: string) {
  return action === DOWNLOAD_REPORTS || (grid.reports ?? []).some((r) => r.see === action || r.download === action);
}

function GridPanel(props: {
  grid: AccessGrid;
  userId: number;
  editable: boolean;
  onDone: () => void;
}) {
  const { t } = useTranslation();
  const [target, setTarget] = useState<Target | null>(null);
  const [reason, setReason] = useState("");
  const [endsOn, setEndsOn] = useState("");
  const save = useMutation({
    mutationFn: () =>
      createOverride(props.userId, {
        effect: target!.held ? "remove" : "grant",
        area: target!.area ?? "",
        level: target!.level ?? "",
        action: target!.action ?? "",
        reason,
        ends_on: endsOn || null,
      }),
    onSuccess: () => {
      setTarget(null);
      setReason("");
      setEndsOn("");
      props.onDone();
    },
  });

  function pick(next: Target) {
    if (!props.editable) return;
    save.reset();
    setTarget(next);
  }

  return (
    <section className="panel">
      <h2>{t("access.effective")}</h2>
      {props.grid.inactive && (
        <p className="warning-text" role="note">
          {t("access.inactiveGrid")}
        </p>
      )}
      <p className="muted">{t("access.legend")}</p>
      <div className="table-wrap">
        <table className="grid">
          <thead>
            <tr>
              <th>{t("access.area")}</th>
              {LEVELS.map((level) => (
                <th key={level}>{t(`access.level.${level}`)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {props.grid.areas.map((row) => (
              <tr key={row.area}>
                <th scope="row">{row.label}</th>
                {row.levels.map((cell) => {
                  const { mark, kind } = cellMark(cell.from_roles, cell.override, cell.effective);
                  return (
                    <td key={cell.level} className={`cell ${kind}`}>
                      <button
                        type="button"
                        className="cell-button"
                        disabled={!props.editable}
                        aria-label={`${row.label}: ${t(`access.level.${cell.level}`)}`}
                        onClick={() =>
                          pick({
                            area: row.area,
                            level: cell.level,
                            label: `${row.label} · ${t(`access.level.${cell.level}`)}`,
                            held: cell.effective,
                          })
                        }
                      >
                        {mark}
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3>{t("access.actions")}</h3>
      <ul className="action-list">
        {props.grid.actions.filter((a) => !reportRight(props.grid, a.action)).map((a) => {
          const { mark, kind } = cellMark(a.from_roles, a.override, a.effective);
          return (
            <li key={a.action} className={`cell ${kind}`}>
              <button
                type="button"
                className="cell-button"
                disabled={!props.editable}
                onClick={() => pick({ action: a.action, label: a.label, held: a.effective })}
              >
                {mark || "○"}
              </button>{" "}
              {a.label}
            </li>
          );
        })}
      </ul>

      {target && (
        <form
          className="override-form"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <h3>
            {target.held ? t("access.removeTitle") : t("access.grantTitle")}: {target.label}
          </h3>
          <label>
            {t("access.reason")}
            <input value={reason} onChange={(e) => setReason(e.target.value)} required />
          </label>
          <label>
            {t("access.until")}
            <input type="date" value={endsOn} onChange={(e) => setEndsOn(e.target.value)} />
          </label>
          <div className="inline-form">
            <button type="submit" disabled={save.isPending}>
              {target.held ? t("access.remove") : t("access.grant")}
            </button>
            <button type="button" className="secondary" onClick={() => setTarget(null)}>
              {t("access.cancel")}
            </button>
          </div>
          {save.isError && (
            <p className="form-error" role="alert">
              {errorText(save.error, t("common.error"))}
            </p>
          )}
        </form>
      )}
      {save.isSuccess && save.data.status === "pending" && (
        <p className="notice" role="status">
          {t("access.waitingForDirector")}
        </p>
      )}
    </section>
  );
}
