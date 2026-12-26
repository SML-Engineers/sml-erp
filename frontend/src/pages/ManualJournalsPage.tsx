import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";

import { can } from "../api/access";
import type { CurrentUser } from "../api/auth";
import { journalStatus, listManualJournals, manualJournalsExportUrl, MJ_STATUSES, mjKey } from "../api/manualJournals";
import { listDeletedManualJournals, withDeleted } from "../api/deletedDrafts";
import DataTable from "../components/DataTable";
import { formatDecimal } from "../lib/decimal";
import { formatDateTime } from "../lib/time";
import Downloadable from "../components/Downloadable";

/** Manual journals (P2-01): typed by the Accountant, posted only after the Director approves. */
export default function ManualJournalsPage({ me }: { me: CurrentUser }) {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const waiting = params.get("waiting") ?? "";
  const rows = useQuery({ queryKey: [...mjKey, "list", status, waiting], queryFn: () => listManualJournals({ status, waiting }) });
  // Owner, 7 Dec 2026: deleted drafts are listed, so every number is accounted for.
  const unfiltered = !status && !waiting;
  const deleted = useQuery({ queryKey: [...mjKey, "deleted"], queryFn: listDeletedManualJournals, enabled: unfiltered });
  const shown = rows.data
    ? withDeleted(
        rows.data,
        unfiltered ? deleted.data : [],
        (r) => r.entry_date,
        (r) => r.number,
      )
    : undefined;
  const set = (name: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(name, value);
    else next.delete(name);
    setParams(next, { replace: true });
  };

  return (
    <main className="page">
      <h1>{t("mj.title")}</h1>
      <p className="muted">{t("mj.help")}</p>
      <div className="toolbar">
        {can(me.access, "accounting", "enter") && (
          <Link className="button-link" to="/journals/manual/new">
            {t("mj.new")}
          </Link>
        )}
        <label>
          {t("vouchers.status")}
          <select value={status} onChange={(e) => set("status", e.target.value)}>
            <option value="">{t("advances.allStatuses")}</option>
            {MJ_STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`mj.statuses.${s}`)}
              </option>
            ))}
          </select>
        </label>
        <label>
          <input type="checkbox" checked={waiting === "me"} onChange={(e) => set("waiting", e.target.checked ? "me" : "")} />{" "}
          {t("quotations.waitingForMe")}
        </label>
        <Downloadable>
          <a className="button-link secondary" href={manualJournalsExportUrl("xlsx")}>
            Excel
          </a>
          <a className="button-link secondary" href={manualJournalsExportUrl("pdf")}>
            PDF
          </a>
        </Downloadable>
      </div>
      {shown && (
        <DataTable
          label={t("mj.title")}
          rows={shown}
          rowKey={(r) => (r.kind === "row" ? r.row.id : `deleted-${r.row.number}`)}
          searchable={false}
          emptyText={t("mj.none")}
          columns={[
            {
              id: "number",
              header: t("mj.number"),
              value: (r) => r.row.number,
              cell: (r) =>
                r.kind === "row" ? (
                  <Link to={`/journals/manual/${r.row.id}`} className="mono">
                    {r.row.number}
                  </Link>
                ) : (
                  <span className="mono muted">{r.row.number}</span>
                ),
            },
            { id: "date", header: t("vouchers.date"), value: (r) => (r.kind === "row" ? r.row.entry_date : (r.row.date ?? "")) },
            { id: "narration", header: t("mj.narration"), value: (r) => (r.kind === "row" ? r.row.narration : r.row.party) },
            {
              id: "amount",
              header: t("mj.amount"),
              value: (r) => (r.kind === "row" ? r.row.total_debit : ""),
              cell: (r) => (r.kind === "row" ? formatDecimal(r.row.total_debit) : ""),
            },
            {
              id: "status",
              header: t("vouchers.status"),
              value: (r) =>
                r.kind === "row"
                  ? journalStatus(t, r.row)
                  : t("deletedDrafts.status", { name: r.row.deleted_by, when: formatDateTime(r.row.deleted_at) }),
            },
            { id: "by", header: t("mj.enteredBy"), value: (r) => (r.kind === "row" ? r.row.created_by : "") },
            { id: "entry", header: t("mj.postedAs"), value: (r) => (r.kind === "row" ? (r.row.journal_entry?.number ?? "") : "") },
          ]}
        />
      )}
      {unfiltered && deleted.data && deleted.data.length > 0 && <p className="muted">{t("deletedDrafts.help")}</p>}
    </main>
  );
}
