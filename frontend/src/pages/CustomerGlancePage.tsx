import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";

import { ApiError } from "../api/client";
import { getCustomerGlance, glanceKey, type CustomerGlance } from "../api/customerGlance";
import { formatDecimal } from "../lib/decimal";
import ExportLinks from "../components/ExportLinks";

function ErrorLine({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (!error) return null;
  return (
    <p className="form-error" role="alert">
      {error instanceof ApiError && error.detail ? error.detail : t("common.error")}
    </p>
  );
}

const lkr = (value: string) => `LKR ${formatDecimal(value)}`;

/** A section with a table, or a line saying there is nothing. */
function Part(props: { id: string; title: string; empty: boolean; emptyText: string; head: ReactNode; children: ReactNode; more?: ReactNode }) {
  return (
    <section className="panel" id={props.id} aria-label={props.title}>
      <h2>{props.title}</h2>
      {props.empty ? (
        <p className="muted">{props.emptyText}</p>
      ) : (
        <div className="table-wrap">
          <table aria-label={props.title}>
            <thead>
              <tr>{props.head}</tr>
            </thead>
            <tbody>{props.children}</tbody>
          </table>
        </div>
      )}
      {props.more && <p>{props.more}</p>}
    </section>
  );
}

function Tiles({ g }: { g: CustomerGlance }) {
  const { t } = useTranslation();
  const { owed, open_orders: orders, deliveries } = g;
  return (
    <div className="tiles">
      {owed && (
        <>
          <Link className="tile" to={`/receivables/${g.customer.id}`}>
            <span className="tile-label">{t("glance.owed")}</span>
            <span className="tile-figure">{lkr(owed.owed_lkr)}</span>
            {owed.advances_lkr !== "0.00" && (
              <span className="muted">{t("glance.lessAdvances", { amount: formatDecimal(owed.advances_lkr) })}</span>
            )}
          </Link>
          <a className={owed.overdue_count ? "tile attention" : "tile"} href="#owed">
            <span className="tile-label">{t("glance.overdue")}</span>
            <span className={owed.overdue_count ? "tile-figure form-error" : "tile-figure"}>{lkr(owed.overdue_lkr)}</span>
            {owed.overdue_count > 0 && (
              <span className="muted">{t("glance.overdueWhich", { count: owed.overdue_count, days: owed.oldest_days_overdue })}</span>
            )}
          </a>
          <a className={owed.over_limit ? "tile attention" : "tile"} href="#owed">
            <span className="tile-label">{t("glance.headroom")}</span>
            <span className={owed.over_limit ? "tile-figure form-error" : "tile-figure"}>
              {owed.headroom_lkr === null ? t("ar.noLimit") : lkr(owed.headroom_lkr)}
            </span>
            {owed.credit_limit !== null && <span className="muted">{t("glance.ofLimit", { amount: formatDecimal(owed.credit_limit) })}</span>}
          </a>
          <a className="tile" href="#receipts">
            <span className="tile-label">{t("glance.daysToPay")}</span>
            <span className="tile-figure">
              {owed.days_to_pay.average_days === null ? "–" : t("glance.days", { days: owed.days_to_pay.average_days })}
            </span>
            <span className="muted">
              {owed.days_to_pay.average_late === null ? t("glance.noPayments") : t("glance.daysLate", { days: owed.days_to_pay.average_late })}
            </span>
          </a>
        </>
      )}
      {orders && (
        <a className={orders.late_count ? "tile attention" : "tile"} href="#orders">
          <span className="tile-label">{t("glance.openOrders")}</span>
          <span className="tile-figure">{orders.count}</span>
          <span className="muted">
            {lkr(orders.total_lkr)}
            {orders.late_count > 0 && ` · ${t("glance.lateDeliveries", { count: orders.late_count })}`}
          </span>
        </a>
      )}
      {deliveries && (
        <a className="tile" href="#deliveries">
          <span className="tile-label">{t("glance.notInvoiced")}</span>
          <span className="tile-figure">{lkr(deliveries.not_invoiced_lkr)}</span>
          <span className="muted">{t("glance.notes", { count: deliveries.not_invoiced_notes })}</span>
        </a>
      )}
    </div>
  );
}

/** One customer at a glance (owner, 25 Dec 2026, from the SAP Business One review): what it
 * owes, open orders, deliveries and last prices on one page, so a customer's phone call can be
 * answered without opening five lists. Each part follows the person's own rights. */
export default function CustomerGlancePage() {
  const { t } = useTranslation();
  const id = Number(useParams().id);
  const glance = useQuery({ queryKey: [...glanceKey, id], queryFn: () => getCustomerGlance(id) });
  const g = glance.data;
  const c = g?.customer;

  return (
    <main className="page glance">
      <p>
        <Link to="/customers">{t("glance.backToCustomers")}</Link>
      </p>
      <h1>{c ? `${c.code} ${c.name}` : t("glance.title")}</h1>
      {g && <ExportLinks path={`/customers/${id}/glance/`} label={t("glance.title")} />}
      <ErrorLine error={glance.error} />
      {g && c && (
        <>
          <p className="muted">
            {!c.active && <strong className="form-error">{t("users.inactive")} · </strong>}
            {c.phone && (
              <>
                <a href={`tel:${c.phone}`}>{c.phone}</a> ·{" "}
              </>
            )}
            {c.email && (
              <>
                <a href={`mailto:${c.email}`}>{c.email}</a> ·{" "}
              </>
            )}
            {c.main_contact && (
              <>
                {t("customers.mainContact")}: {c.main_contact.name}
                {c.main_contact.phone && (
                  <>
                    {" "}
                    (<a href={`tel:${c.main_contact.phone}`}>{c.main_contact.phone}</a>)
                  </>
                )}{" "}
                ·{" "}
              </>
            )}
            {t("ar.termsDays", { days: c.terms_days })} · {c.currency}
          </p>

          <Tiles g={g} />

          {g.owed && (
            <Part
              id="owed"
              title={t("glance.openInvoices")}
              empty={g.owed.open_invoices.length === 0}
              emptyText={t("glance.nothingOwed")}
              head={
                <>
                  <th>{t("glance.invoice")}</th>
                  <th>{t("vouchers.date")}</th>
                  <th>{t("glance.due")}</th>
                  <th className="num">{t("glance.totalLkr")}</th>
                  <th className="num">{t("glance.openLkr")}</th>
                  <th className="num">{t("glance.daysOverdue")}</th>
                </>
              }
              more={<Link to={`/receivables/${c.id}`}>{t("glance.statement")}</Link>}
            >
              {g.owed.open_invoices.map((i) => (
                <tr key={i.id}>
                  <td>
                    <Link to={`/tax-invoices/${i.id}`}>{i.number}</Link>
                  </td>
                  <td>{i.date}</td>
                  <td className={i.days_overdue ? "form-error" : undefined}>{i.due_date}</td>
                  <td className="num">{formatDecimal(i.total_lkr)}</td>
                  <td className="num">{formatDecimal(i.open_lkr)}</td>
                  <td className="num">{i.days_overdue || ""}</td>
                </tr>
              ))}
              <tr>
                <td colSpan={6}>
                  {g.owed.buckets.map((b) => (
                    <span key={b.key} className="glance-band">
                      {t(`ar.buckets.${b.key}`)}: <strong>{formatDecimal(b.amount_lkr)}</strong>
                    </span>
                  ))}
                </td>
              </tr>
            </Part>
          )}

          {g.open_orders && (
            <Part
              id="orders"
              title={t("glance.openOrders")}
              empty={g.open_orders.count === 0}
              emptyText={t("glance.noOrders")}
              head={
                <>
                  <th>{t("glance.order")}</th>
                  <th>{t("vouchers.date")}</th>
                  <th>{t("glance.customerPo")}</th>
                  <th>{t("glance.status")}</th>
                  <th>{t("glance.nextDue")}</th>
                  <th className="num">{t("glance.valueLkr")}</th>
                </>
              }
              more={<Link to="/sales/reports">{t("glance.allOpenOrders")}</Link>}
            >
              {g.open_orders.rows.map((o) => (
                <tr key={o.id}>
                  <td>
                    <Link to={`/sales-orders/${o.id}`}>{o.number}</Link>
                  </td>
                  <td>{o.date}</td>
                  <td>{o.customer_po}</td>
                  <td>{o.status}</td>
                  <td className={o.late ? "form-error" : undefined}>
                    {o.next_due ?? ""}
                    {o.late && ` · ${t("salesReports.overdue")}`}
                  </td>
                  <td className="num">{formatDecimal(o.value_lkr)}</td>
                </tr>
              ))}
            </Part>
          )}

          {g.open_orders && g.open_orders.deliveries_due.length > 0 && (
            <Part
              id="due"
              title={t("glance.deliveriesDue")}
              empty={false}
              emptyText=""
              head={
                <>
                  <th>{t("glance.due")}</th>
                  <th>{t("glance.order")}</th>
                  <th>{t("glance.item")}</th>
                  <th className="num">{t("glance.quantity")}</th>
                  <th>{t("glance.status")}</th>
                </>
              }
            >
              {g.open_orders.deliveries_due.map((d, n) => (
                <tr key={`${d.order_id}-${n}`}>
                  <td className={d.overdue ? "form-error" : undefined}>{d.due_date}</td>
                  <td>
                    <Link to={`/sales-orders/${d.order_id}`}>{d.order}</Link>
                  </td>
                  <td>{d.item}</td>
                  <td className="num">{d.quantity}</td>
                  <td className={d.overdue ? "form-error" : undefined}>{d.status}</td>
                </tr>
              ))}
            </Part>
          )}

          {g.deliveries && (
            <Part
              id="deliveries"
              title={t("glance.deliveryNotes")}
              empty={g.deliveries.recent.length === 0}
              emptyText={t("glance.noDeliveries")}
              head={
                <>
                  <th>{t("glance.deliveryNote")}</th>
                  <th>{t("vouchers.date")}</th>
                  <th>{t("glance.order")}</th>
                  <th>{t("glance.status")}</th>
                  <th>{t("glance.invoiced")}</th>
                </>
              }
            >
              {g.deliveries.recent.map((n) => (
                <tr key={n.id}>
                  <td>
                    <Link to={`/delivery-notes/${n.id}`}>{n.number || t("glance.draft")}</Link>
                  </td>
                  <td>{n.date}</td>
                  <td>
                    <Link to={`/sales-orders/${n.order_id}`}>{n.order}</Link>
                  </td>
                  <td>{n.status}</td>
                  <td>{n.invoiced ? t("glance.yes") : t("glance.no")}</td>
                </tr>
              ))}
            </Part>
          )}

          {g.last_prices && (
            <Part
              id="prices"
              title={t("glance.lastPrices")}
              empty={g.last_prices.length === 0}
              emptyText={t("glance.noPrices")}
              head={
                <>
                  <th>{t("glance.product")}</th>
                  <th className="num">{t("glance.unitPrice")}</th>
                  <th className="num">{t("glance.quantity")}</th>
                  <th>{t("glance.lastInvoice")}</th>
                  <th className="num">{t("glance.timesInvoiced")}</th>
                </>
              }
            >
              {g.last_prices.map((p) => (
                <tr key={`${p.invoice_id}-${p.product}-${p.description}`}>
                  <td>
                    {p.product && <strong>{p.product} </strong>}
                    {p.description}
                  </td>
                  <td className="num">
                    {p.currency} {formatDecimal(p.unit_price)}
                  </td>
                  <td className="num">
                    {p.quantity} {p.unit}
                  </td>
                  <td>
                    <Link to={`/tax-invoices/${p.invoice_id}`}>{p.invoice}</Link> · {p.date}
                  </td>
                  <td className="num">{p.times}</td>
                </tr>
              ))}
            </Part>
          )}

          {g.quotations && (
            <Part
              id="quotations"
              title={t("glance.quotations")}
              empty={g.quotations.length === 0}
              emptyText={t("glance.noQuotations")}
              head={
                <>
                  <th>{t("glance.quotation")}</th>
                  <th>{t("vouchers.date")}</th>
                  <th>{t("glance.validUntil")}</th>
                  <th>{t("glance.status")}</th>
                  <th className="num">{t("glance.valueLkr")}</th>
                </>
              }
            >
              {g.quotations.map((q) => (
                <tr key={q.id}>
                  <td>
                    <Link to={`/quotations/${q.id}`}>{q.label}</Link>
                  </td>
                  <td>{q.date}</td>
                  <td className={q.valid_until < g.today ? "form-error" : undefined}>{q.valid_until}</td>
                  <td>{q.status}</td>
                  <td className="num">{formatDecimal(q.value_lkr)}</td>
                </tr>
              ))}
            </Part>
          )}

          {g.recent_invoices && (
            <Part
              id="invoices"
              title={t("glance.recentInvoices")}
              empty={g.recent_invoices.length === 0}
              emptyText={t("glance.noInvoices")}
              head={
                <>
                  <th>{t("glance.invoice")}</th>
                  <th>{t("vouchers.date")}</th>
                  <th>{t("glance.due")}</th>
                  <th className="num">{t("glance.totalLkr")}</th>
                  <th className="num">{t("glance.openLkr")}</th>
                </>
              }
            >
              {g.recent_invoices.map((i) => (
                <tr key={i.id}>
                  <td>
                    <Link to={`/tax-invoices/${i.id}`}>{i.number}</Link>
                  </td>
                  <td>{i.date}</td>
                  <td className={i.overdue ? "form-error" : undefined}>{i.due_date}</td>
                  <td className="num">{formatDecimal(i.total_lkr)}</td>
                  <td className="num">{formatDecimal(i.open_lkr)}</td>
                </tr>
              ))}
            </Part>
          )}

          {g.recent_receipts && (
            <Part
              id="receipts"
              title={t("glance.recentReceipts")}
              empty={g.recent_receipts.length === 0}
              emptyText={t("glance.noReceipts")}
              head={
                <>
                  <th>{t("glance.receipt")}</th>
                  <th>{t("vouchers.date")}</th>
                  <th>{t("glance.reference")}</th>
                  <th>{t("glance.status")}</th>
                  <th className="num">{t("glance.amountLkr")}</th>
                </>
              }
            >
              {g.recent_receipts.map((r) => (
                <tr key={r.id}>
                  <td>
                    <Link to={`/receipts/${r.id}`}>{r.number || t("glance.draft")}</Link>
                  </td>
                  <td>{r.date}</td>
                  <td>{r.reference}</td>
                  <td>{r.status}</td>
                  <td className="num">{formatDecimal(r.amount_lkr)}</td>
                </tr>
              ))}
            </Part>
          )}
        </>
      )}
    </main>
  );
}
