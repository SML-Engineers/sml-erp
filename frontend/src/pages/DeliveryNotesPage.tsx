import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useSearchParams } from "react-router";

import { deliveryNoteStatus, dnKey, DN_STATUSES, listDeliveryNotes, ordersToDeliver } from "../api/deliveryNotes";
import { listDeletedDeliveryNotes, withDeleted } from "../api/deletedDrafts";
import DataTable from "../components/DataTable";
import SearchSelect from "../components/SearchSelect";
import { formatDateTime } from "../lib/time";

/** Delivery notes (P2-04): what left the factory against each sales order. */
export default function DeliveryNotesPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? "";
  const rows = useQuery({ queryKey: [...dnKey, "list", status], queryFn: () => listDeliveryNotes({ status }) });
  // Owner, 7 Dec 2026: deleted drafts are listed, so every number is accounted for.
  const deleted = useQuery({ queryKey: [...dnKey, "deleted"], queryFn: listDeletedDeliveryNotes, enabled: !status });
  const shown = rows.data
    ? withDeleted(
        rows.data,
        status ? [] : deleted.data,
        (r) => r.delivery_date,
        (r) => r.number,
      )
    : undefined;
  const todo = useQuery({ queryKey: [...dnKey, "orders"], queryFn: ordersToDeliver });
  const [order, setOrder] = useState("");
  const options = (todo.data ?? []).map((o) => ({
    value: String(o.id),
    label: `${o.number} · ${o.customer}${o.customer_po ? ` · PO ${o.customer_po}` : ""}`,
  }));

  return (
    <main className="page">
      <h1>{t("dn.title")}</h1>
      <p className="muted">{t("dn.help")}</p>
      {options.length > 0 && (
        <div className="toolbar" aria-label={t("dn.new")}>
          <SearchSelect label={t("dn.chooseOrder")} options={options} value={order} onChange={setOrder} />
          <button type="button" disabled={!order} onClick={() => navigate(`/delivery-notes/new?order=${order}`)}>
            {t("dn.new")}
          </button>
        </div>
      )}
      <div className="toolbar">
        <label>
          {t("vouchers.status")}
          <select
            value={status}
            onChange={(e) => {
              const next = new URLSearchParams(params);
              if (e.target.value) next.set("status", e.target.value);
              else next.delete("status");
              setParams(next, { replace: true });
            }}
          >
            <option value="">{t("advances.allStatuses")}</option>
            {DN_STATUSES.map((s) => (
              <option key={s} value={s}>
                {t(`dn.statuses.${s}`)}
              </option>
            ))}
          </select>
        </label>
      </div>
      {shown && (
        <DataTable
          label={t("dn.title")}
          rows={shown}
          rowKey={(r) => (r.kind === "row" ? r.row.id : `deleted-${r.row.number}`)}
          emptyText={t("dn.none")}
          columns={[
            {
              id: "number",
              header: t("dn.number"),
              value: (r) => r.row.number,
              cell: (r) =>
                r.kind === "row" ? (
                  <Link to={`/delivery-notes/${r.row.id}`} className="mono">
                    {r.row.number}
                  </Link>
                ) : (
                  <span className="mono muted">{r.row.number}</span>
                ),
            },
            { id: "date", header: t("vouchers.date"), value: (r) => (r.kind === "row" ? r.row.delivery_date : (r.row.date ?? "")) },
            { id: "customer", header: t("dn.customer"), value: (r) => (r.kind === "row" ? r.row.customer.name : r.row.party) },
            { id: "order", header: t("dn.order"), value: (r) => (r.kind === "row" ? r.row.order.number : "") },
            { id: "po", header: t("dn.customerPo"), value: (r) => (r.kind === "row" ? r.row.order.customer_po : "") },
            { id: "division", header: t("vouchers.division"), value: (r) => r.row.division },
            { id: "vehicle", header: t("dn.vehicle"), value: (r) => (r.kind === "row" ? r.row.vehicle_no : "") },
            {
              id: "status",
              header: t("vouchers.status"),
              value: (r) =>
                r.kind === "row"
                  ? deliveryNoteStatus(t, r.row)
                  : t("deletedDrafts.status", { name: r.row.deleted_by, when: formatDateTime(r.row.deleted_at) }),
            },
          ]}
        />
      )}
      {!status && deleted.data && deleted.data.length > 0 && <p className="muted">{t("deletedDrafts.help")}</p>}
    </main>
  );
}
