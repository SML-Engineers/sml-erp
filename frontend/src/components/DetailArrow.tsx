import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "react-i18next";
import { Link, useLocation } from "react-router";

import { meQueryKey, type Me } from "../api/auth";
import { ApiError } from "../api/client";
import {
  canOpen,
  detailsKey,
  getDetails,
  type AccountDetails,
  type CustomerBalanceDetails,
  type CustomerDetails,
  type DetailKind,
  type DetailTarget,
  type Details,
  type ItemDetails,
  type OrderRow,
  type SupplierBalanceDetails,
  type SupplierDetails,
} from "../api/details";
import { formatDecimal, formatQuantity } from "../lib/decimal";

/** The detail arrows (owner, 25 Dec 2026, from SAP Business One's link arrows): a small arrow
 * beside a customer, supplier, item or account opens a panel over the page with more about it,
 * so nothing typed on the page is lost. An arrow inside the panel opens the next step in the
 * same panel (a customer, then the invoices behind its balance), and Back returns a step.
 *
 * The arrow shows only to people who may open the panel; the server checks again. */

/** Inside a panel: arrows add a step to it instead of opening a second panel. */
const PanelSteps = createContext<((target: DetailTarget) => void) | null>(null);

function useAccess() {
  const me = useQueryClient().getQueryData<Me>(meQueryKey);
  return me?.authenticated ? me.user.access : undefined;
}

export interface DetailArrowProps {
  kind: DetailKind;
  id?: number | null;
  /** An item's code, where the page has no id for it. */
  code?: string | null;
  /** What the arrow is about, read out by screen readers: "Lanka Tiles PLC". */
  label: string;
}

export default function DetailArrow({ kind, id, code, label }: DetailArrowProps) {
  const { t } = useTranslation();
  const access = useAccess();
  const addStep = useContext(PanelSteps);
  const [open, setOpen] = useState(false);
  if ((id === undefined || id === null) && !code) return null;
  if (!canOpen(access, kind)) return null;
  const target: DetailTarget = id !== undefined && id !== null ? { kind, id } : { kind, code: code ?? "" };
  const name = t(`details.arrow.${kind}`, { name: label });
  return (
    <>
      <button
        type="button"
        className="detail-arrow"
        aria-label={name}
        title={name}
        onClick={(event) => {
          // An arrow can sit inside a clickable row or a label: open the panel only.
          event.preventDefault();
          event.stopPropagation();
          if (addStep) addStep(target);
          else setOpen(true);
        }}
      >
        <svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true" focusable="false">
          <path d="M2 6h6V2l6 6-6 6v-4H2z" fill="currentColor" />
        </svg>
      </button>
      {open && createPortal(<DetailPanel first={target} onClose={() => setOpen(false)} />, document.body)}
    </>
  );
}

/** A name with its arrow after it: `<WithArrow kind="customer" id={5}>Lanka Tiles PLC</WithArrow>`. */
export function WithArrow({ children, ...arrow }: Omit<DetailArrowProps, "label"> & { children: string; label?: string }) {
  return (
    <span className="with-arrow">
      {children}
      <DetailArrow {...arrow} label={arrow.label ?? children} />
    </span>
  );
}

export function DetailPanel({ first, onClose }: { first: DetailTarget; onClose: () => void }) {
  const { t } = useTranslation();
  const [steps, setSteps] = useState<DetailTarget[]>([first]);
  const here = steps[steps.length - 1];
  const panel = useRef<HTMLDivElement>(null);
  const data = useQuery({ queryKey: detailsKey(here), queryFn: () => getDetails(here) });

  const close = useRef(onClose);
  close.current = onClose;

  // Opening a document or page from the panel closes it.
  const location = useLocation();
  const opened = useRef(location.key);
  useEffect(() => {
    if (location.key !== opened.current) close.current();
  }, [location.key]);

  useEffect(() => {
    panel.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") close.current();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, []);

  const back = () => setSteps((now) => now.slice(0, -1));
  const title = data.data ? heading(t, data.data) : t("details.title");
  return (
    <div className="detail-backdrop" onClick={onClose}>
      <div
        ref={panel}
        className="detail-panel"
        role="dialog"
        aria-modal="true"
        aria-label={title}
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
      >
        <header className="detail-head">
          {steps.length > 1 && (
            <button type="button" className="secondary" onClick={back}>
              ← {t("details.back")}
            </button>
          )}
          <h2>{title}</h2>
          <button type="button" className="detail-close" aria-label={t("details.close")} onClick={onClose}>
            ×
          </button>
        </header>
        <div className="detail-body">
          {data.isPending && <p className="muted">{t("common.loading")}</p>}
          {data.error && (
            <p className="form-error" role="alert">
              {data.error instanceof ApiError && data.error.status === 403 ? t("details.noAccess") : t("common.error")}
            </p>
          )}
          {data.data && (
            <PanelSteps.Provider value={(target) => setSteps((now) => [...now, target])}>
              <Body details={data.data} />
              {data.data.page && (
                <p className="detail-page">
                  <Link to={data.data.page}>{t(`details.page.${data.data.kind}`)}</Link>
                </p>
              )}
            </PanelSteps.Provider>
          )}
        </div>
      </div>
    </div>
  );
}

const nonZero = (amount: string) => /[1-9]/.test(amount);

type T = ReturnType<typeof useTranslation>["t"];

function heading(t: T, d: Details): string {
  switch (d.kind) {
    case "account":
      return `${t("details.kind.account")} · ${`${d.number} ${d.name}`.trim()}`;
    case "customer-balance":
    case "supplier-balance":
      return `${t(`details.kind.${d.kind}`)} · ${d.name}`;
    default:
      return `${t(`details.kind.${d.kind}`)} · ${d.code} ${d.name}`;
  }
}

function Body({ details }: { details: Details }) {
  switch (details.kind) {
    case "customer":
      return <Customer d={details} />;
    case "customer-balance":
      return <CustomerBalance d={details} />;
    case "supplier":
      return <Supplier d={details} />;
    case "supplier-balance":
      return <SupplierBalance d={details} />;
    case "item":
      return <Item d={details} />;
    case "account":
      return <Account d={details} />;
  }
}

/** Label and value pairs; empty values are left out. */
function Facts({ rows }: { rows: [string, ReactNode][] }) {
  const shown = rows.filter(([, value]) => value !== "" && value !== null && value !== undefined);
  return (
    <dl className="detail-facts">
      {shown.map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Inactive({ active }: { active: boolean }) {
  const { t } = useTranslation();
  return active ? null : <p className="detail-inactive">{t("details.inactive")}</p>;
}

function Late({ days }: { days: number }) {
  const { t } = useTranslation();
  if (days <= 0) return <span className="muted">{t("details.notDue")}</span>;
  return <span className="detail-late">{t("details.daysLate", { count: days })}</span>;
}

function Orders({ rows, statuses }: { rows: OrderRow[]; statuses: string }) {
  const { t } = useTranslation();
  if (rows.length === 0) return <p className="muted">{t("details.noOpenOrders")}</p>;
  return (
    <div className="table-wrap">
      <table className="detail-table">
        <thead>
          <tr>
            <th>{t("details.number")}</th>
            <th>{t("details.date")}</th>
            <th>{t("details.status")}</th>
            <th className="num">{t("details.total")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((o) => (
            <tr key={o.id}>
              <td>
                <Link to={o.link}>{o.number}</Link>
              </td>
              <td>{o.date}</td>
              <td>{t(`${statuses}.${o.status}`, { defaultValue: o.status_label })}</td>
              <td className="num">{o.total === null ? "" : `${o.currency} ${formatDecimal(o.total)}`}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Customer({ d }: { d: CustomerDetails }) {
  const { t } = useTranslation();
  const b = d.balance;
  return (
    <>
      <Inactive active={d.is_active} />
      <section className="detail-balance" aria-label={t("details.balance")}>
        <div>
          <span className="muted">{t("details.owesUs")}</span>
          <strong>
            LKR {formatDecimal(b.open)}
            {b.open_count > 0 && <DetailArrow kind="customer-balance" id={d.id} label={d.name} />}
          </strong>
          <span className="muted">{t("details.openInvoices", { count: b.open_count })}</span>
        </div>
        <div>
          <span className="muted">{t("details.overdue")}</span>
          <strong className={b.overdue_count > 0 ? "detail-late" : undefined}>LKR {formatDecimal(b.overdue)}</strong>
          <span className="muted">{t("details.openInvoices", { count: b.overdue_count })}</span>
        </div>
      </section>
      <Facts
        rows={[
          [t("details.phone"), d.phone],
          [t("details.email"), d.email],
          [t("details.address"), d.address],
          [t("details.terms"), t("details.days", { count: d.payment_terms_days })],
          [t("details.creditLimit"), d.credit_limit === null ? "" : `LKR ${formatDecimal(d.credit_limit)}`],
          [t("details.currency"), d.currency],
          [t("details.vatNo"), d.vat_no],
          [t("details.ledger"), `LKR ${formatDecimal(b.ledger)}`],
        ]}
      />
      {d.open_orders && (
        <>
          <h3>{t("details.openSalesOrders")}</h3>
          <Orders rows={d.open_orders} statuses="salesOrders.statuses" />
        </>
      )}
    </>
  );
}

function CustomerBalance({ d }: { d: CustomerBalanceDetails }) {
  const { t } = useTranslation();
  if (d.rows.length === 0) return <p className="muted">{t("details.nothingOpen")}</p>;
  return (
    <div className="table-wrap">
      <table className="detail-table">
        <thead>
          <tr>
            <th>{t("details.invoice")}</th>
            <th>{t("details.dueDate")}</th>
            <th className="num">{t("details.open")}</th>
            <th>{t("details.age")}</th>
          </tr>
        </thead>
        <tbody>
          {d.rows.map((r) => (
            <tr key={r.id}>
              <td>
                <Link to={r.link}>{r.number}</Link>
                <div className="muted">{r.date}</div>
              </td>
              <td>{r.due_date}</td>
              <td className="num">
                {r.currency} {formatDecimal(r.open)}
                {r.currency !== "LKR" && <div className="muted">LKR {formatDecimal(r.open_lkr)}</div>}
              </td>
              <td>
                <Late days={r.days_overdue} />
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th colSpan={2}>{t("details.total")}</th>
            <th className="num">LKR {formatDecimal(d.total)}</th>
            <th />
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function Supplier({ d }: { d: SupplierDetails }) {
  const { t } = useTranslation();
  const b = d.balance;
  return (
    <>
      <Inactive active={d.is_active} />
      {b && (
        <section className="detail-balance" aria-label={t("details.balance")}>
          <div>
            <span className="muted">{t("details.weOwe")}</span>
            <strong>
              LKR {formatDecimal(b.open)}
              {b.open_count > 0 && <DetailArrow kind="supplier-balance" id={d.id} label={d.name} />}
            </strong>
            <span className="muted">{t("details.openBills", { count: b.open_count })}</span>
          </div>
          <div>
            <span className="muted">{t("details.overdue")}</span>
            <strong className={b.overdue_count > 0 ? "detail-late" : undefined}>LKR {formatDecimal(b.overdue)}</strong>
            <span className="muted">{t("details.openBills", { count: b.overdue_count })}</span>
          </div>
        </section>
      )}
      <Facts
        rows={[
          [t("details.category"), d.category],
          [t("details.contact"), [d.contact_person, d.contact_phone].filter(Boolean).join(" · ")],
          [t("details.phone"), d.phone],
          [t("details.email"), d.email],
          [t("details.address"), d.address],
          [t("details.terms"), t("details.days", { count: d.payment_terms_days })],
          [t("details.currency"), d.currency],
          [t("details.vatNo"), d.vat_no],
        ]}
      />
      {d.open_orders && (
        <>
          <h3>{t("details.openPurchaseOrders")}</h3>
          <Orders rows={d.open_orders} statuses="po.statuses" />
        </>
      )}
    </>
  );
}

function SupplierBalance({ d }: { d: SupplierBalanceDetails }) {
  const { t } = useTranslation();
  if (d.rows.length === 0) return <p className="muted">{t("details.nothingOpen")}</p>;
  return (
    <div className="table-wrap">
      <table className="detail-table">
        <thead>
          <tr>
            <th>{t("details.document")}</th>
            <th>{t("details.dueDate")}</th>
            <th className="num">{t("details.open")}</th>
            <th>{t("details.age")}</th>
          </tr>
        </thead>
        <tbody>
          {d.rows.map((r) => (
            <tr key={`${r.link}-${r.reference}`}>
              <td>
                <Link to={r.link}>{r.number}</Link>
                <div className="muted">
                  {r.reference} · {r.date}
                </div>
              </td>
              <td>{r.due_date}</td>
              <td className="num">LKR {formatDecimal(r.open)}</td>
              <td>
                <Late days={r.days_overdue} />
              </td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th colSpan={2}>{t("details.total")}</th>
            <th className="num">LKR {formatDecimal(d.total)}</th>
            <th />
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function Item({ d }: { d: ItemDetails }) {
  const { t } = useTranslation();
  return (
    <>
      <Inactive active={d.is_active} />
      {d.stock_total !== null && d.is_stock && (
        <section className="detail-balance" aria-label={t("details.inStock")}>
          <div>
            <span className="muted">{t("details.inMainStores")}</span>
            <strong>
              {formatQuantity(d.stock_total)} {d.unit}
            </strong>
          </div>
        </section>
      )}
      <Facts
        rows={[
          [t("details.category"), d.category],
          [t("details.unit"), d.unit],
          [t("details.description"), d.description],
        ]}
      />
      {d.stock && d.stock.length > 0 && (
        <>
          <h3>{t("details.stockByStore")}</h3>
          <div className="table-wrap">
            <table className="detail-table">
              <thead>
                <tr>
                  <th>{t("details.store")}</th>
                  <th className="num">{t("details.quantity")}</th>
                  {d.sees_values && <th className="num">{t("details.value")}</th>}
                </tr>
              </thead>
              <tbody>
                {d.stock.map((s) => (
                  <tr key={s.store}>
                    <td>
                      {s.store} <span className="muted">{s.store_name}</span>
                    </td>
                    <td className="num">
                      {formatQuantity(s.quantity)} {d.unit}
                    </td>
                    {d.sees_values && <td className="num">{s.value === null ? "" : formatDecimal(s.value)}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {d.on_order && d.on_order.length > 0 && (
        <>
          <h3>{t("details.onOrder")}</h3>
          <div className="table-wrap">
            <table className="detail-table">
              <thead>
                <tr>
                  <th>{t("details.purchaseOrder")}</th>
                  <th>{t("details.supplier")}</th>
                  <th className="num">{t("details.orderedReceived")}</th>
                </tr>
              </thead>
              <tbody>
                {d.on_order.map((o) => (
                  <tr key={`${o.id}-${o.ordered}`}>
                    <td>
                      <Link to={o.link}>{o.number}</Link>
                      <div className="muted">{o.delivery_date ? t("details.due", { date: o.delivery_date }) : o.date}</div>
                    </td>
                    <td>
                      <WithArrow kind="supplier" id={o.supplier_id}>
                        {o.supplier}
                      </WithArrow>
                    </td>
                    <td className="num">
                      {formatQuantity(o.ordered)} / {formatQuantity(o.received)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {d.last_prices && d.last_prices.length > 0 && (
        <>
          <h3>{t("details.lastPrices")}</h3>
          <div className="table-wrap">
            <table className="detail-table">
              <thead>
                <tr>
                  <th>{t("details.purchaseOrder")}</th>
                  <th>{t("details.supplier")}</th>
                  <th className="num">{t("details.unitPrice")}</th>
                </tr>
              </thead>
              <tbody>
                {d.last_prices.map((p) => (
                  <tr key={`${p.id}-${p.unit_price}-${p.quantity}`}>
                    <td>
                      <Link to={p.link}>{p.number}</Link>
                      <div className="muted">{p.date}</div>
                    </td>
                    <td>
                      <WithArrow kind="supplier" id={p.supplier_id}>
                        {p.supplier}
                      </WithArrow>
                    </td>
                    <td className="num">
                      {p.currency} {formatDecimal(p.unit_price)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}

function Account({ d }: { d: AccountDetails }) {
  const { t } = useTranslation();
  return (
    <>
      <Inactive active={d.is_active} />
      <section className="detail-balance" aria-label={t("details.balance")}>
        <div>
          <span className="muted">{t(`details.balance_${d.normal}`)}</span>
          <strong>LKR {formatDecimal(d.balance)}</strong>
          {d.includes_sub_accounts && <span className="muted">{t("details.withSubAccounts")}</span>}
        </div>
      </section>
      <Facts
        rows={[
          [t("details.type"), d.type],
          [t("details.description"), d.description],
          [t("details.debits"), `LKR ${formatDecimal(d.debit)}`],
          [t("details.credits"), `LKR ${formatDecimal(d.credit)}`],
        ]}
      />
      <h3>{t("details.latestEntries")}</h3>
      {d.recent.length === 0 ? (
        <p className="muted">{t("details.noEntries")}</p>
      ) : (
        <div className="table-wrap">
          <table className="detail-table">
            <thead>
              <tr>
                <th>{t("details.entry")}</th>
                <th>{t("details.description")}</th>
                <th className="num">{t("details.debit")}</th>
                <th className="num">{t("details.credit")}</th>
              </tr>
            </thead>
            <tbody>
              {d.recent.map((r, n) => (
                <tr key={`${r.entry_id}-${n}`}>
                  <td>
                    <Link to={`/journal?entry=${r.entry_id}&q=${encodeURIComponent(r.number)}`}>{r.number}</Link>
                    <div className="muted">{r.date}</div>
                  </td>
                  <td>
                    {r.description}
                    {r.account && <div className="muted">{r.account}</div>}
                    {r.customer && (
                      <div>
                        <WithArrow kind="customer" id={r.customer.id}>
                          {r.customer.name}
                        </WithArrow>
                      </div>
                    )}
                    {r.supplier && (
                      <div>
                        <WithArrow kind="supplier" id={r.supplier.id}>
                          {r.supplier.name}
                        </WithArrow>
                      </div>
                    )}
                    {r.source_page && (
                      <div>
                        <Link to={r.source_page}>{t("details.openDocument")}</Link>
                      </div>
                    )}
                  </td>
                  <td className="num">{nonZero(r.debit) ? formatDecimal(r.debit) : ""}</td>
                  <td className="num">{nonZero(r.credit) ? formatDecimal(r.credit) : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
