import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";

import { can } from "../api/access";
import type { CurrentUser } from "../api/auth";
import { ApiError } from "../api/client";
import { listVoucherTypes, listVouchers, sendVouchers, voucherStatus, voucherTypesKey, vouchersKey, type VoucherStatus } from "../api/vouchers";
import DataTable from "../components/DataTable";
import { useSure } from "../components/ConfirmDialog";
import ExportLinks from "../components/ExportLinks";
import FilesIcon from "../components/FilesIcon";
import VoucherActions from "../components/VoucherActions";

const STATUSES: VoucherStatus[] = [
  "draft",
  "submitted",
  "accountant_approved",
  "director_approved",
  "returned",
  "rejected",
  "partly_paid",
  "paid",
  "cancelled",
  "amended",
];

/** Payment vouchers: the list (spec 4.4). The Clerk sees their own, approvers all. */
export default function VouchersPage({ me }: { me: CurrentUser }) {
  const { t } = useTranslation();
  const [search] = useSearchParams();
  const [status, setStatus] = useState(search.get("status") ?? "");
  const [division, setDivision] = useState(search.get("division") ?? "");
  const [type, setType] = useState("");
  const [q, setQ] = useState("");
  const [from, setFrom] = useState(search.get("from") ?? "");
  const [to, setTo] = useState(search.get("to") ?? "");
  const filter = { status, type, q, from, to, division };
  const vouchers = useQuery({ queryKey: [...vouchersKey, filter], queryFn: () => listVouchers(filter) });
  const types = useQuery({ queryKey: [...voucherTypesKey, false], queryFn: () => listVoucherTypes(false) });
  const canEnter = can(me.access, "vouchers", "enter");
  // A month of drafts (e.g. catch-up vouchers) sent to the Accountant at once: all or nothing.
  const queryClient = useQueryClient();
  const sure = useSure();
  const drafts = (vouchers.data ?? []).filter((v) => v.status === "draft" || v.status === "returned");
  const sendAll = useMutation({
    mutationFn: () => sendVouchers(drafts.map((v) => v.id)),
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: vouchersKey });
    },
  });
  const refused =
    sendAll.error instanceof ApiError ? (sendAll.error.body as { errors?: Record<string, string> } | null)?.errors : undefined;

  return (
    <main className="page">
      <h1>{t("vouchers.title")}</h1>
      {/* The other voucher pages on a line of their own, so the filters below stay in the same
          place for everyone (testing T52, 22 Nov 2026). */}
      <nav className="page-links" aria-label={t("vouchers.otherPages")}>
        <Link to="/vouchers/reports">{t("voucherReports.title")}</Link>
        <Link to="/vouchers/amendments">{t("amendments.title")}</Link>
        <Link to="/vouchers/cancellations">{t("cancellations.title")}</Link>
        <Link to="/vouchers/deleted">{t("deletedVouchers.title")}</Link>
      </nav>
      <div className="toolbar" role="search" aria-label={t("vouchers.filters")}>
        {canEnter && (
          <Link className="button-link" to="/vouchers/new">
            {t("vouchers.new")}
          </Link>
        )}
        <label>
          {t("vouchers.status")}
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">{t("vouchers.allStatuses")}</option>
            <option value="director_approved,partly_paid">{t("dashboard.unpaidStatus")}</option>
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`vouchers.statuses.${s}`)}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("vouchers.type")}
          <select value={type} onChange={(e) => setType(e.target.value)}>
            <option value="">{t("vouchers.allTypes")}</option>
            {types.data?.map((x) => (
              <option key={x.code} value={x.code}>
                {x.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          {t("vouchers.search")}
          <input value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <label>
          {t("exports.from")}
          <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label>
          {t("exports.to")}
          <input type="date" value={to} onChange={(e) => setTo(e.target.value)} />
        </label>
        {division && (
          <button type="button" className="small secondary" onClick={() => setDivision("")}>
            {t("dashboard.divisionChip", { code: division })} ✕
          </button>
        )}
        <ExportLinks path="/vouchers/" params={filter} label={t("vouchers.title")} />
      </div>
      {canEnter && (status === "draft" || status === "returned") && drafts.length > 0 && (
        <div className="row-actions">
          <button
            type="button"
            className="secondary"
            disabled={sendAll.isPending}
            onClick={() =>
              void sure(t("vouchers.sendAllCheck", { count: String(drafts.length) }), t("vouchers.sendAllYes"), () => sendAll.mutate())
            }
          >
            {t("vouchers.sendAll", { count: String(drafts.length) })}
          </button>
        </div>
      )}
      {sendAll.data && (
        <p className="notice" role="status">
          {t("vouchers.sentAll", { count: String(sendAll.data.sent.length) })}
        </p>
      )}
      {sendAll.error && (
        <div className="form-error" role="alert">
          <p>{refused ? t("vouchers.sendAllRefused") : sendAll.error.message}</p>
          {refused && (
            <ul>
              {Object.entries(refused).map(([id, why]) => (
                <li key={id}>{why}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {vouchers.data && (
        <DataTable
          label={t("vouchers.title")}
          rows={vouchers.data}
          rowKey={(v) => v.id}
          searchable={false}
          emptyText={t("vouchers.none")}
          columns={[
            {
              id: "number",
              header: t("vouchers.number"),
              value: (v) => v.number,
              cell: (v) => (
                <>
                  <Link to={`/vouchers/${v.id}`} className="mono">
                    {v.number}
                  </Link>
                  {v.attachments + (v.invoice_files ?? 0) > 0 && <FilesIcon />}
                </>
              ),
            },
            { id: "date", header: t("vouchers.date"), value: (v) => v.voucher_date },
            { id: "type", header: t("vouchers.type"), value: (v) => v.voucher_type.name },
            { id: "payee", header: t("vouchers.payee"), value: (v) => v.payee?.name ?? "" },
            { id: "total", header: t("vouchers.total"), value: (v) => v.total_amount, money: true },
            { id: "status", header: t("vouchers.status"), value: (v) => voucherStatus(t, v) },
            {
              id: "actions",
              header: t("voucherActions.header"),
              value: () => "",
              sortable: false,
              cell: (v) => <VoucherActions voucher={v} />,
            },
          ]}
        />
      )}
    </main>
  );
}
