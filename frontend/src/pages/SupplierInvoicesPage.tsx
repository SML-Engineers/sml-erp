import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";

import { can } from "../api/access";
import type { CurrentUser } from "../api/auth";
import { INVOICE_STATUSES, listSupplierInvoices, siKey, supplierInvoiceStatus } from "../api/supplierInvoices";
import { listDeletedSupplierInvoices, withDeleted } from "../api/deletedDrafts";
import DataTable from "../components/DataTable";
import { formatDecimal } from "../lib/decimal";
import { formatDateTime } from "../lib/time";

/** Supplier invoices (spec 5A.4): entered by Accounts and matched against the PO and GRN. */
export default function SupplierInvoicesPage({ me }: { me: CurrentUser }) {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const waiting = params.get("waiting") ?? "";
  const rows = useQuery({ queryKey: [...siKey, "list", status, waiting], queryFn: () => listSupplierInvoices({ status, waiting }) });
  // Owner, 7 Dec 2026: deleted drafts are listed, so every entry number is accounted for.
  const unfiltered = !status && !waiting;
  const deleted = useQuery({ queryKey: [...siKey, "deleted"], queryFn: listDeletedSupplierInvoices, enabled: unfiltered });
  const shown = rows.data
    ? withDeleted(
        rows.data,
        unfiltered ? deleted.data : [],
        (r) => r.invoice_date,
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
      <h1>{t("si.title")}</h1>
      <p className="muted">{t("si.help")}</p>
      <div className="toolbar">
        {can(me.access, "vouchers", "enter") && (
          <Link className="button-link" to="/supplier-invoices/new">
            {t("si.new")}
          </Link>
        )}
        <label>
          {t("vouchers.status")}
          <select value={status} onChange={(e) => set("status", e.target.value)}>
            <option value="">{t("advances.allStatuses")}</option>
            {INVOICE_STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`si.statuses.${s}`)}
              </option>
            ))}
          </select>
        </label>
        <label>
          <input type="checkbox" checked={waiting === "me"} onChange={(e) => set("waiting", e.target.checked ? "me" : "")} />{" "}
          {t("quotations.waitingForMe")}
        </label>
      </div>
      {shown && (
        <DataTable
          label={t("si.title")}
          rows={shown}
          rowKey={(r) => (r.kind === "row" ? r.row.id : `deleted-${r.row.number}`)}
          searchable={false}
          emptyText={t("si.none")}
          columns={[
            {
              id: "no",
              header: t("si.invoiceNo"),
              value: (r) => (r.kind === "row" ? r.row.invoice_no : (r.row.reference ?? "")),
              cell: (r) =>
                r.kind === "row" ? <Link to={`/supplier-invoices/${r.row.id}`}>{r.row.invoice_no}</Link> : <span className="muted">{r.row.reference}</span>,
            },
            { id: "number", header: t("si.number"), value: (r) => r.row.number },
            { id: "date", header: t("vouchers.date"), value: (r) => (r.kind === "row" ? r.row.invoice_date : (r.row.date ?? "")) },
            { id: "supplier", header: t("po.supplier"), value: (r) => (r.kind === "row" ? r.row.supplier.name : r.row.party) },
            { id: "due", header: t("si.due"), value: (r) => (r.kind === "row" ? r.row.due_date : "") },
            {
              id: "total",
              header: t("vouchers.total"),
              value: (r) => (r.kind === "row" ? r.row.total_amount : ""),
              cell: (r) => (r.kind === "row" ? `${r.row.currency} ${formatDecimal(r.row.total_amount)}` : ""),
            },
            {
              id: "status",
              header: t("vouchers.status"),
              value: (r) => (r.kind === "row" ? supplierInvoiceStatus(t, r.row) : t("deletedDrafts.status", { name: r.row.deleted_by, when: formatDateTime(r.row.deleted_at) })),
            },
          ]}
        />
      )}
      {unfiltered && deleted.data && deleted.data.length > 0 && <p className="muted">{t("deletedDrafts.help")}</p>}
    </main>
  );
}
