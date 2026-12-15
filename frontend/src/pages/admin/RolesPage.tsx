import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { getRoleActions, roleActionsKey, setRoleAction } from "../../api/admin";
import { ApiError } from "../../api/client";

function ErrorLine({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (!error) return null;
  return (
    <p className="form-error" role="alert">
      {error instanceof ApiError && error.detail ? error.detail : t("common.error")}
    </p>
  );
}

/** Roles (retest round 4, owner): the Admin gives a special action, such as raising purchase
 * requests, to everyone holding a role, and can still change it for one person on the
 * person's page. Sensitive actions stay person by person, with the Director's confirmation.
 * The server checks everything and records each change, with its reason, in the audit log. */
export default function RolesPage() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const data = useQuery({ queryKey: roleActionsKey, queryFn: getRoleActions });
  const [action, setAction] = useState("");
  const [pending, setPending] = useState<{ role: string; on: boolean } | null>(null);
  const [reason, setReason] = useState("");
  const save = useMutation({
    mutationFn: () => setRoleAction({ role: pending!.role, action: chosen, on: pending!.on, reason }),
    onSuccess: (fresh) => {
      queryClient.setQueryData(roleActionsKey, fresh);
      setPending(null);
      setReason("");
    },
  });
  const chosen = action || data.data?.actions[0]?.action || "";
  const label = data.data?.actions.find((a) => a.action === chosen)?.label ?? "";
  return (
    <main className="page">
      <h1>{t("rolesPage.title")}</h1>
      <p className="muted">{t("rolesPage.help")}</p>
      <ErrorLine error={data.error} />
      {data.data && (
        <>
          <label>
            {t("rolesPage.action")}
            <select
              value={chosen}
              onChange={(e) => {
                setAction(e.target.value);
                setPending(null);
              }}
            >
              {data.data.actions.map((a) => (
                <option key={a.action} value={a.action}>
                  {a.label}
                </option>
              ))}
            </select>
          </label>
          <div className="table-wrap">
            <table aria-label={label}>
              <thead>
                <tr>
                  <th>{t("rolesPage.role")}</th>
                  <th>{label}</th>
                </tr>
              </thead>
              <tbody>
                {data.data.roles.map((r) => {
                  const has = r.actions.includes(chosen);
                  return (
                    <tr key={r.code}>
                      <td>
                        {r.name}
                        {!r.is_standard && <span className="muted small"> {t("rolesPage.custom")}</span>}
                      </td>
                      <td>
                        <label className="check">
                          <input
                            type="checkbox"
                            aria-label={`${label}: ${r.name}`}
                            checked={pending?.role === r.code ? pending.on : has}
                            onChange={(e) => setPending({ role: r.code, on: e.target.checked })}
                          />{" "}
                          {has ? t("rolesPage.yes") : t("rolesPage.no")}
                        </label>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {pending && (
            <form
              className="panel inline-form"
              onSubmit={(e) => {
                e.preventDefault();
                save.mutate();
              }}
            >
              <p>
                {t(pending.on ? "rolesPage.giving" : "rolesPage.taking", {
                  action: label,
                  role: data.data.roles.find((r) => r.code === pending.role)?.name ?? pending.role,
                })}
              </p>
              <label>
                {t("rolesPage.reason")}
                <input value={reason} required onChange={(e) => setReason(e.target.value)} />
              </label>
              <button type="submit" disabled={save.isPending || !reason.trim()}>
                {t("rolesPage.save")}
              </button>
              <button type="button" className="secondary" onClick={() => setPending(null)}>
                {t("rolesPage.cancel")}
              </button>
              <ErrorLine error={save.error} />
            </form>
          )}
          <h2>{t("rolesPage.perPerson")}</h2>
          <p className="muted">{t("rolesPage.perPersonHelp")}</p>
          <ul>
            {data.data.per_person_only.map((a) => (
              <li key={a.action}>{a.label}</li>
            ))}
          </ul>
        </>
      )}
    </main>
  );
}
