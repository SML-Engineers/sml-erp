import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";

import {
  advancesKey,
  approveAdvance,
  getAdvance,
  receiptUrl,
  rejectAdvance,
  setOffAdvance,
  type AdvanceDetail,
  advanceStatus,
} from "../api/advances";
import { ApiError } from "../api/client";
import { compareDecimal, formatDecimal } from "../lib/decimal";
import { formatDateTime } from "../lib/time";
import { useSure } from "../components/ConfirmDialog";
import RelationshipMapLink from "../components/RelationshipMapLink";
import { WithArrow } from "../components/DetailArrow";

/** One customer advance: its details, the Accountant's approval, and the receipt. */
export default function AdvancePage() {
  const { t } = useTranslation();
  const { id } = useParams();
  const queryClient = useQueryClient();
  const advance = useQuery({ queryKey: [...advancesKey, "one", id], queryFn: () => getAdvance(Number(id)) });
  const [comment, setComment] = useState("");
  const [reason, setReason] = useState("");
  const [setOff, setSetOff] = useState({ invoice: "", amount: "" });
  const done = (latest: AdvanceDetail) => {
    queryClient.setQueryData([...advancesKey, "one", id], latest);
    void queryClient.invalidateQueries({ queryKey: [...advancesKey, "list"] });
  };
  const act = useMutation({ mutationFn: (call: () => Promise<AdvanceDetail>) => call(), onSuccess: done });
  const a = advance.data;
  const sure = useSure();
  const error = advance.error ?? act.error;

  return (
    <main className="page">
      <p>
        <Link to="/advances">{t("advances.backToList")}</Link>
        <RelationshipMapLink kind="customer_advance" id={Number(id)} />
      </p>
      <h1>
        {t("advances.receipt")} {a?.number}
      </h1>
      {a && (
        <section className="panel" aria-label={t("advances.details")}>
          <p>
            <strong>{advanceStatus(t, a)}</strong> · {a.receipt_date} · {a.division} ·{" "}
            {t("vouchers.createdBy", { name: a.created_by })}
          </p>
          <dl className="details">
            <dt>{t("quotations.customer")}</dt>
            <dd>
              <WithArrow kind="customer" id={a.customer.id} label={a.customer.name}>{`${a.customer.code} ${a.customer.name}`}</WithArrow>
            </dd>
            {/* Owner, 17 Nov 2026: show what the advance was taken against, sales order first. */}
            {a.sales_order && (
              <>
                <dt>{t("advances.againstSalesOrder")}</dt>
                <dd>
                  <Link to={`/sales-orders/${a.sales_order.id}`}>{a.sales_order.number}</Link>
                </dd>
              </>
            )}
            {a.proforma && (
              <>
                <dt>{a.sales_order ? t("proformas.proforma") : t("advances.againstProforma")}</dt>
                <dd>
                  <Link to={`/proformas/${a.proforma.id}`}>{a.proforma.number}</Link>
                </dd>
              </>
            )}
            {a.quotation && (
              <>
                <dt>{a.sales_order || a.proforma ? t("advances.fromQuotation") : t("advances.againstQuotation")}</dt>
                <dd>
                  <Link to={`/quotations/${a.quotation.id}`}>{a.quotation.label}</Link>
                </dd>
              </>
            )}
            <dt>{t("advances.amount")}</dt>
            <dd>
              {a.currency} {formatDecimal(a.amount)}
              {a.currency !== "LKR" && ` = LKR ${formatDecimal(a.amount_lkr)} (${a.exchange_rate})`}
            </dd>
            <dt>{t("advances.method")}</dt>
            <dd>
              {a.credit_note ? (
                <>
                  {t("advances.fromCreditNote", { invoice: a.credit_note.invoice })}{" "}
                  <Link to={`/credit-notes/${a.credit_note.id}`}>{a.credit_note.number}</Link>
                </>
              ) : (
                <>
                  {t(`advances.methods.${a.method}`)} {a.reference} → {a.account?.code} {a.account?.name}
                </>
              )}
            </dd>
            {a.journal_entry && (
              <>
                <dt>{t("advances.journal")}</dt>
                <dd>{a.journal_entry.number}</dd>
                <dt>{t("advances.balance")}</dt>
                <dd>LKR {formatDecimal(a.balance_lkr)}</dd>
              </>
            )}
            {a.notes && (
              <>
                <dt>{t("customers.field.notes")}</dt>
                <dd>{a.notes}</dd>
              </>
            )}
          </dl>
          <p>
            <a className="button-link secondary" href={receiptUrl(a.id)} target="_blank" rel="noreferrer">
              {a.status === "awaiting_approval" ? t("advances.printDraft") : t("advances.printReceipt")}
            </a>
          </p>
          {a.can_approve && (
            <div className="inline-form" role="group" aria-label={t("advances.decision")}>
              <label>
                {t("quotations.approverNote")}
                <input value={comment} maxLength={500} onChange={(e) => setComment(e.target.value)} />
              </label>
              <button type="button" disabled={act.isPending} onClick={() => void sure(t("confirm.approveAdvance", { doc: a.number, customer: a.customer.name, currency: a.currency, amount: formatDecimal(a.amount) }), t("advances.approve"), () => act.mutate(() => approveAdvance(a.id, comment)))}>
                {t("advances.approve")}
              </button>
              <label>
                {t("advances.rejectReason")}
                <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
              </label>
              <button type="button" className="secondary" disabled={act.isPending} onClick={() => void sure(t("confirm.rejectAdvance", { doc: a.number, customer: a.customer.name, currency: a.currency, amount: formatDecimal(a.amount) }), t("advances.reject"), () => act.mutate(() => rejectAdvance(a.id, reason)), true)}>
                {t("advances.reject")}
              </button>
            </div>
          )}
          {(a.set_offs ?? []).length > 0 && (
            <>
              <h2>{t("receipts.setOffs")}</h2>
              <ul aria-label={t("receipts.setOffs")}>
                {(a.set_offs ?? []).map((s, i) => (
                  <li key={i}>
                    {s.set_off_date} · <Link to={`/tax-invoices/${s.invoice.id}`} className="mono">{s.invoice.number}</Link> · LKR{" "}
                    {formatDecimal(s.amount)} · {s.journal_entry} · {s.by}
                  </li>
                ))}
              </ul>
            </>
          )}
          {/* Owner, 17 Nov 2026: say plainly when there is nothing to set off, and keep the
              form full width and clear of the history below it. */}
          {a.can_set_off && <h2>{t("receipts.setOffNew")}</h2>}
          {a.can_set_off && (a.open_invoices ?? []).length === 0 && (
            <p className="muted" role="note">
              {t("advances.nothingToSetOff")}
            </p>
          )}
          {a.can_set_off && (a.open_invoices ?? []).length > 0 && (
            <form
              className="inline-form set-off-form"
              aria-label={t("receipts.setOffNew")}
              onSubmit={(e) => {
                e.preventDefault();
                const invoice = (a.open_invoices ?? []).find((i) => String(i.id) === setOff.invoice);
                const question = t("confirm.setOffAdvance", { doc: a.number, invoice: invoice?.number ?? "", amount: formatDecimal(setOff.amount.replace(/,/g, "")) });
                void sure(question, t("receipts.setOff"), () =>
                  act.mutate(() => setOffAdvance(a.id, Number(setOff.invoice), setOff.amount.replace(/,/g, "")), {
                    onSuccess: () => setSetOff({ invoice: "", amount: "" }),
                  }),
                );
              }}
            >
              <label>
                {t("receipts.invoice")}
                <select
                  value={setOff.invoice}
                  required
                  onChange={(e) => {
                    const chosen = (a.open_invoices ?? []).find((i) => String(i.id) === e.target.value);
                    const left = a.balance_lkr;
                    const amount = chosen ? (compareDecimal(chosen.open_amount, left) < 0 ? chosen.open_amount : left) : "";
                    setSetOff({ invoice: e.target.value, amount });
                  }}
                >
                  <option value="">—</option>
                  {(a.open_invoices ?? []).map((i) => (
                    <option key={i.id} value={i.id}>
                      {i.number} ({t("receipts.open")} {formatDecimal(i.open_amount)})
                    </option>
                  ))}
                </select>
              </label>
              <label>
                {t("advances.amountIn", { currency: "LKR" })}
                <input inputMode="decimal" className="num" value={setOff.amount} required onChange={(e) => setSetOff({ ...setOff, amount: e.target.value })} />
              </label>
              <button type="submit" disabled={act.isPending}>
                {t("receipts.setOff")}
              </button>
            </form>
          )}
          {a.history.length > 0 && (
            <ul className="changes" aria-label={t("quotations.approvalHistory")}>
              {a.history.map((h, i) => (
                <li key={i}>
                  {h.action_label} · {h.by} · {formatDateTime(h.at)}
                  {h.reason && ` · ${h.reason}`}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      {error ? (
        <p className="form-error" role="alert">
          {error instanceof ApiError && error.detail ? error.detail : t("common.error")}
        </p>
      ) : null}
    </main>
  );
}
