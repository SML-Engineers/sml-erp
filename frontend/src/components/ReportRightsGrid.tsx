import { useState } from "react";
import { useTranslation } from "react-i18next";

import { DOWNLOAD_REPORTS } from "../api/access";
import type { ReportRight, RightChange } from "../api/admin";
import { ApiError } from "../api/client";

/** Report by report, which a role or a person may see and which they may download (owner,
 * 26 Dec 2026). Many ticks are changed together and saved once, with one reason. Ticking
 * Download ticks See too, since a report that cannot be opened cannot be downloaded. The
 * server checks and records every change. */
export default function ReportRightsGrid(props: {
  reports: ReportRight[];
  has: (action: string) => boolean;
  /** Who the ticks are for, e.g. "Accountant" or a person's name. */
  who: string;
  save: (changes: RightChange[], reason: string) => Promise<unknown>;
  /** Shown only, for someone who may not change access. */
  readOnly?: boolean;
}) {
  const { t } = useTranslation();
  const [draft, setDraft] = useState<Record<string, boolean>>({});
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);

  const value = (action: string) => draft[action] ?? props.has(action);
  const set = (next: Record<string, boolean>) => {
    setSaved(false);
    setDraft((d) => ({ ...d, ...next }));
  };
  const tick = (report: ReportRight, column: "see" | "download", on: boolean) => {
    if (column === "download") set(on ? { [report.download]: true, [report.see]: true } : { [report.download]: false });
    else set(on ? { [report.see]: true } : { [report.see]: false, [report.download]: false });
  };
  const tickAll = (column: "see" | "download", on: boolean) => {
    const next: Record<string, boolean> = {};
    for (const r of props.reports) {
      if (column === "download") {
        next[r.download] = on;
        if (on) next[r.see] = true;
      } else {
        next[r.see] = on;
        if (!on) next[r.download] = false;
      }
    }
    set(next);
  };
  const changes: RightChange[] = Object.entries(draft)
    .filter(([action, on]) => on !== props.has(action))
    .map(([action, on]) => ({ action, on }));
  const all = (column: "see" | "download") => props.reports.every((r) => value(r[column]));

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      await props.save(changes, reason);
      setDraft({});
      setReason("");
      setSaved(true);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="report-rights">
      <label className="check">
        <input
          type="checkbox"
          checked={value(DOWNLOAD_REPORTS)}
          disabled={props.readOnly}
          onChange={(e) => set({ [DOWNLOAD_REPORTS]: e.target.checked })}
        />{" "}
        <strong>{t("reportRights.downloadAll")}</strong>
      </label>
      <p className="muted small">{t("reportRights.downloadAllHelp")}</p>
      <div className="table-wrap">
        <table aria-label={t("reportRights.tableOf", { who: props.who })}>
          <thead>
            <tr>
              <th>{t("reportRights.report")}</th>
              <th>
                <label className="check">
                  <input
                    type="checkbox"
                    aria-label={t("reportRights.seeAll")}
                    checked={all("see")}
                    disabled={props.readOnly}
                    onChange={(e) => tickAll("see", e.target.checked)}
                  />{" "}
                  {t("reportRights.see")}
                </label>
              </th>
              <th>
                <label className="check">
                  <input
                    type="checkbox"
                    aria-label={t("reportRights.downloadEach")}
                    checked={all("download")}
                    disabled={props.readOnly}
                    onChange={(e) => tickAll("download", e.target.checked)}
                  />{" "}
                  {t("reportRights.download")}
                </label>
              </th>
            </tr>
          </thead>
          <tbody>
            {props.reports.map((r) => (
              <tr key={r.key}>
                <td>{r.label}</td>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`${t("reportRights.see")}: ${r.label}`}
                    checked={value(r.see)}
                    disabled={props.readOnly}
                    onChange={(e) => tick(r, "see", e.target.checked)}
                  />
                </td>
                <td>
                  <input
                    type="checkbox"
                    aria-label={`${t("reportRights.download")}: ${r.label}`}
                    checked={value(r.download) || value(DOWNLOAD_REPORTS)}
                    disabled={props.readOnly || value(DOWNLOAD_REPORTS)}
                    title={value(DOWNLOAD_REPORTS) ? t("reportRights.coveredByAll") : undefined}
                    onChange={(e) => tick(r, "download", e.target.checked)}
                  />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!props.readOnly && (
      <form
        className="panel inline-form"
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
      >
        <p>
          {changes.length === 0
            ? saved
              ? t("reportRights.saved")
              : t("reportRights.noChanges")
            : t("reportRights.changes", { count: changes.length, who: props.who })}
        </p>
        <label>
          {t("rolesPage.reason")}
          <input value={reason} onChange={(e) => setReason(e.target.value)} />
        </label>
        <button type="submit" disabled={busy || changes.length === 0 || !reason.trim()}>
          {t("rolesPage.save")}
        </button>
        <button type="button" className="secondary" disabled={changes.length === 0} onClick={() => setDraft({})}>
          {t("rolesPage.cancel")}
        </button>
        {error != null && (
          <p className="form-error" role="alert">
            {error instanceof ApiError && error.detail ? error.detail : t("common.error")}
          </p>
        )}
      </form>
      )}
    </div>
  );
}
