import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";

import BarChart from "../components/BarChart";
import SimpleReport, { type ReportColumn, type Row } from "../components/SimpleReport";
import { formatDecimal } from "../lib/decimal";
import { factoryToday } from "../lib/time";

type Tab = "open" | "collect" | "paid" | "unbilled" | "reps" | "days" | "prices";
const TABS: Tab[] = ["open", "collect", "paid", "unbilled", "reps", "days", "prices"];
const AS_AT: Tab[] = ["open", "collect", "unbilled"];
const RANGE: Tab[] = ["paid", "reps", "days"];
const PATH: Record<Tab, string> = {
  open: "/receivables/open-invoices/",
  collect: "/receivables/open-invoices/",
  paid: "/receivables/invoices-and-payments/",
  unbilled: "/receivables/unbilled-deliveries/",
  reps: "/receivables/sales-by-rep/",
  days: "/receivables/days-to-pay/",
  prices: "/receivables/price-list/",
};
const BANDS = ["current", "d30", "d60", "d90", "over90"];

const monthStart = (day: string) => `${day.slice(0, 8)}01`;

/** Receivables and sales reports from the QuickBooks lists (owner, 25 Dec 2026, group 2). */
export default function ReceivableReportsPage() {
  const { t } = useTranslation();
  const [search, setSearch] = useSearchParams();
  const asked = search.get("tab") as Tab | null;
  const tab: Tab = asked && TABS.includes(asked) ? asked : "open";
  const set = (changes: Record<string, string>) => {
    const next = new URLSearchParams(search);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setSearch(next, { replace: true });
  };
  const today = factoryToday();
  const asAt = search.get("as_at") ?? today;
  const to = search.get("to") ?? today;
  const from = search.get("from") ?? monthStart(to);
  const params: Record<string, string> = AS_AT.includes(tab) ? { as_at: asAt } : RANGE.includes(tab) ? { from, to } : {};
  if (tab === "collect") params.overdue = "1";
  const invoice = (r: Row) => <Link to={`/tax-invoices/${String(r.invoice_id)}`}>{String(r.number)}</Link>;

  const columns: Record<Tab, ReportColumn[]> = {
    open: [
      { key: "number", label: t("rr.invoice"), cell: invoice },
      { key: "invoice_date", label: t("rr.date") },
      { key: "due_date", label: t("rr.due") },
      { key: "customer", label: t("rr.customer") },
      { key: "band", label: t("rr.age") },
      { key: "days_overdue", label: t("rr.daysOverdue"), kind: "number" },
      { key: "currency", label: t("rr.currency") },
      { key: "open", label: t("rr.open"), kind: "money" },
      { key: "open_lkr", label: t("rr.openLkr"), kind: "money" },
    ],
    collect: [
      { key: "number", label: t("rr.invoice"), cell: invoice },
      { key: "due_date", label: t("rr.due") },
      { key: "customer", label: t("rr.customer") },
      { key: "phone", label: t("rr.phone") },
      { key: "email", label: t("rr.email") },
      { key: "days_overdue", label: t("rr.daysOverdue"), kind: "number" },
      { key: "open_lkr", label: t("rr.openLkr"), kind: "money" },
    ],
    paid: [
      { key: "number", label: t("rr.invoice"), cell: invoice },
      { key: "invoice_date", label: t("rr.date") },
      { key: "customer", label: t("rr.customer") },
      { key: "currency", label: t("rr.currency") },
      { key: "total", label: t("rr.total"), kind: "money" },
      {
        key: "taken",
        label: t("rr.received"),
        cell: (r) => (
          <ul className="plain-list">
            {(r.taken as { what: string; number: string; date: string; amount: string }[]).map((x, i) => (
              <li key={i}>
                {x.date} · {x.what} {x.number} · {formatDecimal(x.amount)}
              </li>
            ))}
          </ul>
        ),
      },
      { key: "open", label: t("rr.stillOpen"), kind: "money" },
    ],
    unbilled: [
      { key: "delivery_date", label: t("rr.delivered") },
      { key: "note", label: t("rr.note") },
      { key: "order", label: t("rr.order") },
      { key: "customer", label: t("rr.customer") },
      { key: "description", label: t("rr.description") },
      { key: "quantity", label: t("rr.quantity"), kind: "number" },
      { key: "value", label: t("rr.value"), kind: "money" },
      { key: "value_lkr", label: t("rr.valueLkr"), kind: "money" },
      { key: "days", label: t("rr.daysWaiting"), kind: "number" },
    ],
    reps: [
      { key: "salesperson", label: t("rr.salesperson") },
      { key: "invoices", label: t("rr.invoices"), kind: "number" },
      { key: "customers", label: t("rr.customers"), kind: "number" },
      { key: "value_lkr", label: t("rr.salesLkr"), kind: "money" },
    ],
    days: [
      { key: "customer", label: t("rr.customer") },
      { key: "invoices", label: t("rr.invoicesPaid"), kind: "number" },
      { key: "paid_lkr", label: t("rr.paidLkr"), kind: "money" },
      { key: "terms", label: t("rr.terms"), kind: "number" },
      { key: "average_days", label: t("rr.averageDays"), kind: "number" },
      { key: "average_late", label: t("rr.averageLate"), kind: "number" },
    ],
    prices: [
      { key: "customer", label: t("rr.customer") },
      { key: "product_code", label: t("rr.code") },
      { key: "description", label: t("rr.description") },
      { key: "unit", label: t("rr.unit") },
      { key: "currency", label: t("rr.currency") },
      { key: "rate", label: t("rr.price"), kind: "money" },
      { key: "invoice_date", label: t("rr.invoiced") },
      { key: "invoice", label: t("rr.invoice") },
    ],
  };

  const above = (data: unknown) => {
    const rows = (data as { rows: Row[] }).rows;
    if (tab === "open" && rows.length > 0) {
      const sums = BANDS.map((b) =>
        rows.filter((r) => r.bucket === b).reduce((acc, r) => acc + Number(r.open_lkr), 0),
      );
      return <BarChart label={t("common.agingChart")} bars={BANDS.map((b, i) => ({ label: t(`ar.buckets.${b}`), value: sums[i].toFixed(2) }))} />;
    }
    if (tab === "reps" && rows.length > 1) {
      return <BarChart label={t("rr.repsChart")} bars={rows.map((r) => ({ label: String(r.salesperson), value: String(r.value_lkr) }))} />;
    }
    const total = (data as { total_lkr?: string }).total_lkr;
    return total ? <p>{t("rr.totalLkr", { amount: formatDecimal(total) })}</p> : null;
  };

  return (
    <main className="page">
      <h1>{t("rr.title")}</h1>
      <p className="muted">{t("rr.help")}</p>
      <div role="tablist" aria-label={t("rr.title")} className="tabs">
        {TABS.map((name) => (
          <button key={name} type="button" role="tab" className={`tab ${tab === name ? "active" : ""}`} aria-selected={tab === name} onClick={() => set({ tab: name })}>
            {t(`rr.tabs.${name}`)}
          </button>
        ))}
      </div>
      <div className="toolbar">
        {AS_AT.includes(tab) && (
          <label>
            {t("ar.asAt")}
            <input type="date" value={asAt} onChange={(e) => set({ as_at: e.target.value })} />
          </label>
        )}
        {RANGE.includes(tab) && (
          <>
            <label>
              {t("exports.from")}
              <input type="date" value={from} onChange={(e) => set({ from: e.target.value })} />
            </label>
            <label>
              {t("fr.to")}
              <input type="date" value={to} onChange={(e) => set({ to: e.target.value })} />
            </label>
          </>
        )}
      </div>
      <SimpleReport key={tab} path={PATH[tab]} params={params} label={t(`rr.tabs.${tab}`)} columns={columns[tab]} note={t(`rr.notes.${tab}`)} above={above} />
    </main>
  );
}
