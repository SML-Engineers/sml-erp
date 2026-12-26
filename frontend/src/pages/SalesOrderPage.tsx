import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useParams } from "react-router";

import { ApiError } from "../api/client";
import { INCOTERMS } from "../api/customers";
import {
  approveSalesOrder,
  cancelSalesOrder,
  completeSalesOrder,
  confirmSalesOrder,
  getSalesOrder,
  returnSalesOrder,
  salesOrderStatus,
  salesOrdersKey,
  updateSalesOrder,
  type Delivery,
  type SalesOrderDetail,
} from "../api/salesOrders";
import { getTaxes, taxesKey } from "../api/taxes";
import { offeredTaxCodes } from "../lib/taxCodes";
import TaxTotals from "../components/TaxTotals";
import { formatDecimal, formatQuantity } from "../lib/decimal";
import { formatDate, formatDateTime } from "../lib/time";
import { listQuotations } from "../api/quotations";
import { createProformaFromOrder } from "../api/proformas";
import AskAgain from "../components/AskAgain";
import { cancelledNote } from "../lib/cancelled";
import { useSure } from "../components/ConfirmDialog";
import RelationshipMapLink from "../components/RelationshipMapLink";
import { WithArrow } from "../components/DetailArrow";
import IncotermMeaning from "../components/IncotermMeaning";

function ErrorLine({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (!error) return null;
  return (
    <p className="form-error" role="alert">
      {error instanceof ApiError && error.detail ? error.detail : t("common.error")}
    </p>
  );
}

/** One sales order (spec 5.3): its lines and delivery dates, confirming, approval, closing. */
export default function SalesOrderPage() {
  const { t } = useTranslation();
  const { id } = useParams();
  const order = useQuery({ queryKey: [...salesOrdersKey, "one", id], queryFn: () => getSalesOrder(Number(id)) });
  const data = order.data;

  return (
    <main className="page">
      <p>
        <Link to="/sales-orders">{t("salesOrders.backToList")}</Link>
        <RelationshipMapLink kind="sales_order" id={Number(id)} />
      </p>
      <h1>
        {t("salesOrders.order")} {data?.number}
      </h1>
      {data && (
        <>
          <p className="muted">
            {salesOrderStatus(t, data)} · {data.order_date} · {data.division} ·{" "}
            <WithArrow kind="customer" id={data.customer.id} label={data.customer.name}>{`${data.customer.code} ${data.customer.name}`}</WithArrow>
            {data.quotation && (
              <>
                {" · "}
                <Link to={`/quotations/${data.quotation.id}`}>{data.quotation.label}</Link>
              </>
            )}
            {data.proforma && (
              <>
                {" · "}
                <Link to={`/proformas/${data.proforma.id}`}>{data.proforma.number}</Link>
              </>
            )}
          </p>
          {data.source === "direct" && <p className="notice">{t("salesOrders.directNotice")}</p>}
          {/* Owner, 16 Nov 2026: the approver sees which quotation a repeat order repeats. */}
          {data.source === "direct" && <LinkedQuotation order={data} />}
          {data.status === "cancelled" && <p className="notice">{cancelledNote(t, data)}</p>}
          <p className="muted">{t("salesOrders.noSale")}</p>
          {data.can_edit ? <OrderForm key={`${data.id}-${data.total_amount}-${data.status}`} order={data} /> : <ReadOnly order={data} />}
          <Actions order={data} />
          <Deliveries order={data} />
          <Invoices order={data} />
          {(data.can_make_proforma || data.proformas.length > 0) && <OrderProformas order={data} />}
        </>
      )}
      <ErrorLine error={order.error} />
    </main>
  );
}

/** Proformas for the whole order, made at any time, before or after deliveries (owner, 26 Dec
 * 2026). A proforma is not a tax invoice: that covers only what has been delivered. */
function OrderProformas({ order }: { order: SalesOrderDetail }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const make = useMutation({
    mutationFn: (again: boolean) => createProformaFromOrder(order.id, again),
    onSuccess: (made) => navigate(`/proformas/${made.id}`),
  });
  const existing = order.proformas.filter((p) => p.status !== "cancelled").map((p) => p.number);
  const [asking, setAsking] = useState(false);
  return (
    <section className="panel" aria-label={t("proformas.title")}>
      <h2>{t("proformas.title")}</h2>
      {order.proformas.length > 0 && (
        <ul className="changes">
          {order.proformas.map((p) => (
            <li key={p.id}>
              <Link to={`/proformas/${p.id}`}>{p.number}</Link> <span className="muted">({t(`proformas.statuses.${p.status}`)})</span>
            </li>
          ))}
        </ul>
      )}
      {order.can_make_proforma && !asking && (
        <>
          <button type="button" disabled={make.isPending} onClick={() => (existing.length > 0 ? setAsking(true) : make.mutate(false))}>
            {t("proformas.makeForOrder")}
          </button>
          <p className="muted">{t("proformas.forOrderHelp")}</p>
        </>
      )}
      {asking && (
        <AskAgain
          question={t("proformas.makeAgainOrder", { numbers: existing.join(", "), count: existing.length })}
          yes={t("proformas.makeAgainYes")}
          busy={make.isPending}
          onYes={() => make.mutate(true)}
          onNo={() => setAsking(false)}
        />
      )}
      <ErrorLine error={make.error} />
    </section>
  );
}

type LineState = {
  quotation_line: number | null;
  description: string;
  quantity: string;
  unit_price: string;
  unit: string;
  tax_code: string;
  schedule: Delivery[];
};

// Quotations a repeat order can be linked to: ones the customer has seen (as on the server).
const LINKABLE = "sent,accepted,lost,expired";

function LinkedQuotation({ order }: { order: SalesOrderDetail }) {
  const { t } = useTranslation();
  const q = order.quotation;
  if (!q) {
    return (
      <p className="notice notice-warn" role="note">
        {t("salesOrders.notLinked")}
      </p>
    );
  }
  return (
    <p className={q.expired ? "notice notice-warn" : "notice"} role="note">
      {t("salesOrders.linkedQuotation")} <Link to={`/quotations/${q.id}`}>{q.label}</Link>
      {q.expired && (
        <strong>
          {" · "}
          {t("salesOrders.linkedExpired", { date: q.valid_until ? formatDate(q.valid_until) : "" })}
        </strong>
      )}
    </p>
  );
}

function OrderForm({ order }: { order: SalesOrderDetail }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const direct = order.source === "direct";
  const taxes = useQuery({ queryKey: taxesKey, queryFn: getTaxes, enabled: direct });
  const [values, setValues] = useState({
    customer_po: order.customer_po,
    po_date: order.po_date ?? "",
    payment_terms: order.payment_terms,
    incoterm: order.incoterm,
    delivery_address: order.delivery_address,
    notes: order.notes,
    discount_pct: Number(order.discount_pct) ? order.discount_pct : "",
    linked_quotation: order.quotation ? String(order.quotation.id) : "",
  });
  const [ssclInPrice, setSsclInPrice] = useState<boolean>(order.sscl_in_price ?? false);
  const sentQuotations = useQuery({
    queryKey: ["quotations", "list", "customer", order.customer.id],
    queryFn: () => listQuotations({ customer: String(order.customer.id), status: LINKABLE }),
    enabled: direct,
  });
  const [lines, setLines] = useState<LineState[]>(
    order.lines.map((l) => ({
      quotation_line: l.quotation_line,
      description: l.description,
      quantity: l.quantity,
      unit_price: l.unit_price,
      unit: l.unit,
      tax_code: l.tax_code ?? "",
      schedule: l.schedule.map((d) => ({ ...d })),
    })),
  );
  const salesCodes = offeredTaxCodes(taxes.data?.codes, "sales", lines.map((l) => l.tax_code));
  const set = (field: keyof typeof values) => (value: string) => setValues((now) => ({ ...now, [field]: value }));
  const setLine = (index: number, change: Partial<LineState>) => setLines((now) => now.map((l, i) => (i === index ? { ...l, ...change } : l)));
  const setDelivery = (index: number, at: number, change: Partial<Delivery>) =>
    setLine(index, { schedule: lines[index].schedule.map((d, j) => (j === at ? { ...d, ...change } : d)) });
  const unused = order.quotation_lines.filter((q) => !lines.some((l) => l.quotation_line === q.id));

  const save = useMutation({
    mutationFn: () =>
      updateSalesOrder(order.id, {
        customer_po: values.customer_po,
        po_date: values.po_date || null,
        payment_terms: values.payment_terms,
        incoterm: values.incoterm,
        delivery_address: values.delivery_address,
        notes: values.notes,
        ...(direct
          ? { discount_pct: values.discount_pct, sscl_in_price: ssclInPrice, linked_quotation: values.linked_quotation ? Number(values.linked_quotation) : null }
          : {}),
        lines: lines.map((l) =>
          direct
            ? {
                description: l.description,
                quantity: l.quantity,
                unit_price: l.unit_price,
                unit: l.unit,
                tax_code: l.tax_code || null,
                schedule: l.schedule,
              }
            : { quotation_line: l.quotation_line, quantity: l.quantity, schedule: l.schedule },
        ),
      }),
    onSuccess: (latest) => {
      queryClient.setQueryData([...salesOrdersKey, "one", String(latest.id)], latest);
      void queryClient.invalidateQueries({ queryKey: [...salesOrdersKey, "list"] });
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }

  return (
    <form className="panel form-grid" aria-label={t("salesOrders.form")} onSubmit={submit}>
      <label>
        {t("proformas.customerPo")}
        <input value={values.customer_po} maxLength={50} onChange={(e) => set("customer_po")(e.target.value)} />
      </label>
      <label>
        {t("salesOrders.poDate")}
        <input type="date" value={values.po_date} onChange={(e) => set("po_date")(e.target.value)} />
      </label>
      <label>
        {t("quotations.paymentTerms")}
        <input value={values.payment_terms} maxLength={200} onChange={(e) => set("payment_terms")(e.target.value)} />
      </label>
      <div className="field-with-hint">
        <label>
          {t("customers.field.incoterm")}
          <select
            value={values.incoterm}
            aria-describedby={values.incoterm ? "incoterm-meaning" : undefined}
            onChange={(e) => set("incoterm")(e.target.value)}>
            <option value="">—</option>
            {INCOTERMS.map((term) => (
              <option key={term} value={term}>
                {t(`customers.incoterms.${term}`)}
              </option>
            ))}
          </select>
        </label>
        <IncotermMeaning id="incoterm-meaning" term={values.incoterm} />
      </div>
      {direct && (
        <label>
          {t("quotations.discountPct")}
          <input inputMode="decimal" className="num" value={values.discount_pct} placeholder="0" onChange={(e) => set("discount_pct")(e.target.value)} />
        </label>
      )}
      {direct && (
        <label className="check">
          <input type="checkbox" checked={ssclInPrice} onChange={(e) => setSsclInPrice(e.target.checked)} />
          {t("customers.ssclInPrice")}
        </label>
      )}
      {direct && ssclInPrice && <p className="muted wide">{t("customers.ssclInPriceTyped")}</p>}
      {direct && (
        <label>
          {t("salesOrders.linkQuotation")}
          <select value={values.linked_quotation} onChange={(e) => set("linked_quotation")(e.target.value)}>
            <option value="">{t("salesOrders.noQuotation")}</option>
            {(sentQuotations.data ?? []).map((q) => (
              <option key={q.id} value={q.id}>
                {q.number} Rev {q.revision} · {t(`quotations.statuses.${q.status}`)} · {formatDate(q.valid_until)}
              </option>
            ))}
            {order.quotation && !(sentQuotations.data ?? []).some((q) => q.id === order.quotation?.id) && (
              <option value={order.quotation.id}>{order.quotation.label}</option>
            )}
          </select>
        </label>
      )}
      <label className="wide">
        {t("salesOrders.deliveryAddress")}
        <textarea rows={2} value={values.delivery_address} onChange={(e) => set("delivery_address")(e.target.value)} />
      </label>
      <label className="wide">
        {t("customers.field.notes")}
        <textarea rows={2} value={values.notes} onChange={(e) => set("notes")(e.target.value)} />
      </label>

      <div className="wide">
        <h2>{t("salesOrders.linesAndDeliveries")}</h2>
        <p className="muted">{direct ? t("salesOrders.directPriceHelp") : t("proformas.priceHelp")}</p>
        <p className="muted">{t("salesOrders.scheduleHelp")}</p>
        {lines.map((l, index) => {
          const n = String(index + 1);
          return (
            <fieldset key={index} className="quote-line">
              <legend>
                {t("quotations.lineN", { n })}
                {!direct && `: ${l.description}`}
              </legend>
              <div className="form-grid">
                {direct && (
                  <label className="wide">
                    {t("quotations.description")}
                    <input aria-label={t("salesOrders.descriptionOf", { n })} value={l.description} required onChange={(e) => setLine(index, { description: e.target.value })} />
                  </label>
                )}
                <label>
                  {t("quotations.quantity")}
                  <input inputMode="decimal" className="num" aria-label={t("quotations.quantityOf", { n })} value={l.quantity} required onChange={(e) => setLine(index, { quantity: e.target.value })} />
                </label>
                {direct && (
                  <>
                    <label>
                      {t("quotations.unitPrice")}
                      <input inputMode="decimal" className="num" aria-label={t("salesOrders.priceOf", { n })} value={l.unit_price} required onChange={(e) => setLine(index, { unit_price: e.target.value })} />
                    </label>
                    <label>
                      {t("vouchers.taxCode")}
                      <select aria-label={t("quotations.taxCodeOf", { n })} value={l.tax_code} onChange={(e) => setLine(index, { tax_code: e.target.value })}>
                        <option value="">—</option>
                        {salesCodes.map((c) => (
                          <option key={c.code} value={c.code}>
                            {c.code} {c.name}
                          </option>
                        ))}
                      </select>
                    </label>
                  </>
                )}
              </div>
              <table aria-label={t("salesOrders.deliveriesOf", { n })}>
                <thead>
                  <tr>
                    <th>{t("salesOrders.deliveryDate")}</th>
                    <th className="num">{t("quotations.quantity")}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {l.schedule.map((d, at) => (
                    <tr key={at}>
                      <td>
                        <input
                          type="date"
                          aria-label={t("salesOrders.dateOf", { n, k: String(at + 1) })}
                          value={d.due_date}
                          required
                          onChange={(e) => setDelivery(index, at, { due_date: e.target.value })}
                        />
                      </td>
                      <td>
                        <input
                          inputMode="decimal"
                          className="num"
                          aria-label={t("salesOrders.qtyOf", { n, k: String(at + 1) })}
                          value={d.quantity}
                          required
                          onChange={(e) => setDelivery(index, at, { quantity: e.target.value })}
                        />
                      </td>
                      <td>
                        {l.schedule.length > 1 && (
                          <button
                            type="button"
                            className="small secondary"
                            onClick={() => setLine(index, { schedule: l.schedule.filter((_, j) => j !== at) })}
                          >
                            {t("salesOrders.removeDelivery")}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <button
                type="button"
                className="small secondary"
                onClick={() => setLine(index, { schedule: [...l.schedule, { due_date: l.schedule.at(-1)?.due_date ?? "", quantity: "" }] })}
              >
                {t("salesOrders.addDelivery")}
              </button>{" "}
              {lines.length > 1 && (
                <button type="button" className="small secondary" onClick={() => setLines((now) => now.filter((_, i) => i !== index))}>
                  {t("quotations.removeLine")}
                </button>
              )}
            </fieldset>
          );
        })}
        {direct && (
          <button
            type="button"
            className="small secondary"
            onClick={() =>
              setLines((now) => [
                ...now,
                { quotation_line: null, description: "", quantity: "", unit_price: "", unit: "pcs", tax_code: "", schedule: [{ due_date: "", quantity: "" }] },
              ])
            }
          >
            {t("quotations.addLine")}
          </button>
        )}
        {unused.length > 0 && (
          <label>
            {t("proformas.addQuotationLine")}
            <select
              value=""
              onChange={(e) => {
                const chosen = order.quotation_lines.find((q) => String(q.id) === e.target.value);
                if (chosen)
                  setLines((now) => [
                    ...now,
                    {
                      quotation_line: chosen.id,
                      description: chosen.description,
                      quantity: chosen.quantity,
                      unit_price: "",
                      unit: "",
                      tax_code: "",
                      schedule: [{ due_date: order.order_date, quantity: chosen.quantity }],
                    },
                  ]);
              }}
            >
              <option value="">—</option>
              {unused.map((q) => (
                <option key={q.id} value={q.id}>
                  {q.line_no}. {q.description}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      <Totals order={order} />
      <div className="wide">
        <p className="muted">{t("quotations.worksOut")}</p>
        <button type="submit" disabled={save.isPending}>
          {t("vouchers.saveDraft")}
        </button>
        <ErrorLine error={save.error} />
      </div>
    </form>
  );
}

function Totals({ order }: { order: SalesOrderDetail }) {
  return (
    <TaxTotals
      currency={order.currency}
      linesTotal={order.lines_total}
      discountPct={order.discount_pct}
      discountTotal={order.discount_total}
      subtotal={order.subtotal}
      taxes={order.taxes}
      beforeVat={order.before_vat}
      total={order.total_amount}
      ssclInPrice={order.sscl_in_price}
      customerPrices={order.lines
        .filter((l) => order.customer_prices?.[l.line_no])
        .map((l) => ({ line: String(l.line_no), price: order.customer_prices?.[l.line_no] ?? "" }))}
    />
  );
}

function ReadOnly({ order }: { order: SalesOrderDetail }) {
  const { t } = useTranslation();
  return (
    <section className="panel" aria-label={t("salesOrders.details")}>
      <dl className="details">
        <dt>{t("proformas.customerPo")}</dt>
        <dd>
          {order.customer_po || "—"}
          {order.po_date ? ` (${order.po_date})` : ""}
        </dd>
        <dt>{t("quotations.paymentTerms")}</dt>
        <dd>{order.payment_terms || "—"}</dd>
        <dt>{t("customers.field.incoterm")}</dt>
        <dd>{order.incoterm || "—"}</dd>
        <dt>{t("salesOrders.deliveryAddress")}</dt>
        <dd>{order.delivery_address || "—"}</dd>
        {order.notes && (
          <>
            <dt>{t("customers.field.notes")}</dt>
            <dd>{order.notes}</dd>
          </>
        )}
      </dl>
      <div className="table-wrap">
        <table aria-label={t("salesOrders.linesAndDeliveries")}>
          <thead>
            <tr>
              <th>#</th>
              <th>{t("quotations.description")}</th>
              <th className="num">{t("quotations.quantity")}</th>
              <th className="num">{t("quotations.unitPrice")}</th>
              <th className="num">{t("totals.lineAmount")}</th>
              <th>{t("salesOrders.deliveries")}</th>
              <th className="num">{t("dn.deliveredSoFar")}</th>
              <th>{t("salesOrders.production")}</th>
            </tr>
          </thead>
          <tbody>
            {order.lines.map((l) => (
              <tr key={l.line_no}>
                <td>{l.line_no}</td>
                <td>
                  {l.description}
                  {(l.set_parts ?? []).map((p) => (
                    <div key={p.id} className="muted">
                      {t("salesOrders.setPart", {
                        part: p.description,
                        per: formatQuantity(p.qty_per_set),
                        unit: p.unit,
                        delivered: formatQuantity(p.delivered),
                        ordered: formatQuantity(p.ordered),
                        left: formatQuantity(p.to_deliver),
                      })}
                    </div>
                  ))}
                </td>
                <td className="num">
                  {formatQuantity(l.quantity)} {l.unit}
                </td>
                <td className="num">{formatDecimal(l.unit_price)}</td>
                <td className="num">{formatDecimal(l.amount)}</td>
                <td>{l.schedule.map((d) => `${d.due_date}: ${formatQuantity(d.quantity)}`).join(" · ")}</td>
                <td className="num">{l.delivered ? formatQuantity(l.delivered) : ""}</td>
                <td>
                  {(l.production ?? []).map((p) => (
                    <div key={`${p.kind}${p.id}`}>
                      <Link to={p.kind === "job" ? `/job-orders?job=${p.id}` : `/production-orders?order=${p.id}`}>{p.number}</Link>{" "}
                      {p.set_part && `${p.set_part}: `}
                      {t("salesOrders.productionMade", { status: p.status_label, made: formatQuantity(p.made), quantity: formatQuantity(p.quantity) })}
                    </div>
                  ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Totals order={order} />
    </section>
  );
}

function Actions({ order }: { order: SalesOrderDetail }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const [comment, setComment] = useState("");
  const [reason, setReason] = useState("");
  const done = (latest: SalesOrderDetail) => {
    queryClient.setQueryData([...salesOrdersKey, "one", String(latest.id)], latest);
    void queryClient.invalidateQueries({ queryKey: [...salesOrdersKey, "list"] });
    setComment("");
    setReason("");
  };
  const act = useMutation({ mutationFn: (call: () => Promise<SalesOrderDetail>) => call(), onSuccess: done });
  const sure = useSure();
  const about = {
    doc: order.number,
    customer: order.customer.name,
    currency: order.currency,
    amount: formatDecimal(order.total_amount),
  };
  const nothing = !order.can_edit && !order.can_approve && !order.can_complete && !order.can_cancel;
  if (nothing && !order.approval && order.advances.length === 0) return null;

  return (
    <section className="panel" aria-label={t("salesOrders.actions")}>
      {order.can_edit && (
        <p>
          <button type="button" disabled={act.isPending} onClick={() =>
              void sure(
                t(order.source === "direct" ? "confirm.sendSalesOrder" : "confirm.confirmSalesOrder", about),
                t(order.source === "direct" ? "salesOrders.sendForApproval" : "salesOrders.confirm"),
                () => act.mutate(() => confirmSalesOrder(order.id)),
              )
            }>
            {order.source === "direct" ? t("salesOrders.sendForApproval") : t("salesOrders.confirm")}
          </button>{" "}
          <span className="muted">{order.source === "direct" ? t("salesOrders.sendHelp") : t("salesOrders.confirmHelp")}</span>
        </p>
      )}
      {order.can_approve && (
        <div className="inline-form">
          <label>
            {t("salesOrders.comment")}
            <input value={comment} maxLength={500} onChange={(e) => setComment(e.target.value)} />
          </label>
          <button type="button" disabled={act.isPending} onClick={() => void sure(t("confirm.approveSalesOrder", about), t("salesOrders.approve"), () => act.mutate(() => approveSalesOrder(order.id, comment)))}>
            {t("salesOrders.approve")}
          </button>
          <button type="button" className="secondary" disabled={act.isPending} onClick={() => void sure(t("confirm.returnSalesOrder", about), t("salesOrders.sendBack"), () => act.mutate(() => returnSalesOrder(order.id, comment)))}>
            {t("salesOrders.sendBack")}
          </button>
        </div>
      )}
      {order.can_complete && (
        <p>
          <button type="button" className="secondary" disabled={act.isPending} onClick={() => void sure(t("confirm.completeSalesOrder", about), t("salesOrders.complete"), () => act.mutate(() => completeSalesOrder(order.id)))}>
            {t("salesOrders.complete")}
          </button>{" "}
          <span className="muted">{t("salesOrders.completeHelp")}</span>
        </p>
      )}
      {order.can_cancel && (
        <div className="inline-form">
          <label>
            {t("proformas.cancelReason")}
            <input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} />
          </label>
          <button type="button" className="secondary" disabled={act.isPending} onClick={() => void sure(t("confirm.cancelSalesOrder", about), t("salesOrders.cancel"), () => act.mutate(() => cancelSalesOrder(order.id, reason)), true)}>
            {t("salesOrders.cancel")}
          </button>
        </div>
      )}
      <ErrorLine error={act.error} />
      {order.advances.length > 0 && (
        <p>
          {t("proformas.advancesReceived")}:{" "}
          {order.advances.map((a) => (
            <span key={a.id}>
              <Link to={`/advances/${a.id}`}>{a.number}</Link> ({formatDecimal(a.amount)}){" "}
            </span>
          ))}
        </p>
      )}
      {order.approval && order.approval.history.length > 0 && (
        <ul className="changes" aria-label={t("salesOrders.approvalHistory")}>
          {order.approval.history.map((h, i) => (
            <li key={i}>
              {formatDateTime(h.at)} · {h.action_label} · {h.by}
              {h.reason ? ` · ${h.reason}` : ""}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** The order's delivery notes (P2-04), and a link to make the next one. */
function Deliveries({ order }: { order: SalesOrderDetail }) {
  const { t } = useTranslation();
  const notes = order.deliveries ?? [];
  if (notes.length === 0 && !order.can_deliver) return null;
  return (
    <section className="panel" aria-label={t("dn.title")}>
      <h2>{t("dn.title")}</h2>
      {notes.length > 0 && (
        <ul>
          {notes.map((n) => (
            <li key={n.id}>
              <Link to={`/delivery-notes/${n.id}`} className="mono">
                {n.number}
              </Link>{" "}
              · {n.delivery_date} · {t(`dn.statuses.${n.status}`)}
            </li>
          ))}
        </ul>
      )}
      {order.can_deliver && (
        <Link className="button-link" to={`/delivery-notes/new?order=${order.id}`}>
          {t("dn.new")}
        </Link>
      )}
    </section>
  );
}

/** The order's tax invoices (P2-05). New ones are prepared on the Tax invoices page. */
function Invoices({ order }: { order: SalesOrderDetail }) {
  const { t } = useTranslation();
  const invoices = order.invoices ?? [];
  if (invoices.length === 0 && !order.can_invoice) return null;
  return (
    <section className="panel" aria-label={t("ti.title")}>
      <h2>{t("ti.title")}</h2>
      {invoices.length > 0 && (
        <ul>
          {invoices.map((i) => (
            <li key={i.id}>
              <Link to={`/tax-invoices/${i.id}`} className="mono">
                {i.number || t("ti.draftNo", { id: i.id })}
              </Link>{" "}
              · {i.invoice_date} · {formatDecimal(i.total_amount)} · {t(`ti.statuses.${i.status}`)}
            </li>
          ))}
        </ul>
      )}
      {order.can_invoice && (
        <Link className="button-link" to="/tax-invoices">
          {t("ti.prepareFromDeliveries")}
        </Link>
      )}
    </section>
  );
}
