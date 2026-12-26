import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";

import {
  snapshotCustomers,
  snapshotKey,
  snapshotOverview,
  snapshotTab,
  type CustomersTab,
  type CustomerTab,
  type MoneyTab,
  type PeopleTab,
  type ProductionTab,
  type PurchasingTab,
  type SalesTab,
  type SnapshotTab,
  type SuppliersTab,
} from "../api/snapshot";
import { glancePath } from "../api/customerGlance";
import { BarList, ColumnChart, Donut, SplitBar, type Column } from "../components/charts/SnapshotCharts";
import { formatDecimal, formatQuantity } from "../lib/decimal";
import ExportLinks from "../components/ExportLinks";

/**
 * The company snapshot (owner, 25 Dec 2026): like the QuickBooks Company Snapshot, but a tab
 * for every part of the business. Each tab shows only what the user's rights and divisions
 * allow (the server decides), and every figure opens the report or document behind it.
 */

type Tab = SnapshotTab | "customer";
const AGE_BANDS = ["current", "d30", "d60", "d90", "over90"] as const;

function useMonthLabel() {
  const { i18n } = useTranslation();
  return (month: string, long = false) => {
    const [y, m] = month.split("-").map(Number);
    return new Date(y, m - 1, 1).toLocaleString(i18n.language === "si" ? "si-LK" : "en-GB", {
      month: long ? "long" : "short",
      ...(long ? { year: "numeric" } : {}),
    });
  };
}

function Panel({ title, children, more, wide }: { title: string; children: ReactNode; more?: ReactNode; wide?: boolean }) {
  return (
    <section className={`panel snap-panel ${wide ? "wide" : ""}`}>
      <div className="snap-panel-head">
        <h2>{title}</h2>
        {more}
      </div>
      {children}
    </section>
  );
}

function Tile({ label, figure, note, to, danger }: { label: string; figure: ReactNode; note?: ReactNode; to?: string; danger?: boolean }) {
  const body = (
    <>
      <span className="tile-label">{label}</span>
      <strong className={`tile-figure ${danger ? "danger-text" : ""}`}>{figure}</strong>
      {note && <span className="muted">{note}</span>}
    </>
  );
  return to ? (
    <Link className={`tile ${danger ? "attention" : ""}`} to={to}>
      {body}
    </Link>
  ) : (
    <div className={`tile ${danger ? "attention" : ""}`}>{body}</div>
  );
}

const lkr = (value: string | null | undefined) => `LKR ${formatDecimal(value ?? "0.00")}`;
const negative = (value: string | null | undefined) => !!value && value.startsWith("-") && /[1-9]/.test(value);
const day = (value: string | null | undefined) => (value ? value.split("-").reverse().join("/") : "");

export default function SnapshotPage() {
  const { t } = useTranslation();
  const [search, setSearch] = useSearchParams();
  const overview = useQuery({ queryKey: [...snapshotKey, "overview"], queryFn: snapshotOverview });
  const set = (changes: Record<string, string>) => {
    const next = new URLSearchParams(search);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setSearch(next, { replace: true });
  };

  if (overview.isPending) return <p className="page-message">{t("common.loading")}</p>;
  if (overview.isError) return <p className="page-message">{t("snap.failed")}</p>;
  const o = overview.data;
  const tabs: Tab[] = [...o.tabs];
  if (o.tabs.includes("customers")) tabs.splice(tabs.indexOf("customers") + 1, 0, "customer");
  if (!tabs.length) {
    return (
      <main className="page">
        <h1>{t("snap.title")}</h1>
        <p className="muted">{t("snap.noTabs")}</p>
      </main>
    );
  }
  const asked = search.get("tab") as Tab | null;
  const tab: Tab = asked && tabs.includes(asked) ? asked : tabs[0];
  const division = search.get("division") ?? "";
  const choices = [...(o.company ? [{ code: "", name: t("dashboard.allDivisions") }] : []), ...o.divisions];

  return (
    <main className="page snapshot">
      <h1>{t("snap.title")}</h1>
      <p className="muted">{t("snap.help")}</p>
      <div className="snap-bar">
        <div role="tablist" aria-label={t("snap.title")} className="tabs">
          {tabs.map((name) => (
            <button
              key={name}
              type="button"
              role="tab"
              className={`tab ${tab === name ? "active" : ""}`}
              aria-selected={tab === name}
              onClick={() => set({ tab: name })}
            >
              {t(`snap.tabs.${name}`)}
            </button>
          ))}
        </div>
        {tab !== "customer" && choices.length > 1 && (
          <div role="group" aria-label={t("dashboard.division")} className="tabs snap-divisions">
            {choices.map((x) => (
              <button
                key={x.code}
                type="button"
                className={`tab ${(division || (o.company ? "" : o.divisions[0]?.code)) === x.code ? "active" : ""}`}
                aria-pressed={(division || (o.company ? "" : o.divisions[0]?.code)) === x.code}
                title={x.name}
                onClick={() => set({ division: x.code })}
              >
                {x.code || x.name}
              </button>
            ))}
          </div>
        )}
      </div>
      {(tab !== "customer" || search.get("customer")) && (
        <ExportLinks
          path={`/snapshot/${tab}/`}
          params={
            tab === "customer"
              ? { customer: search.get("customer") ?? "" }
              : { division, ...(tab === "money" ? { year: search.get("year") ?? "" } : {}) }
          }
          label={t(`snap.tabs.${tab}`)}
        />
      )}
      <div role="tabpanel" aria-label={t(`snap.tabs.${tab}`)}>
        {tab === "money" && <MoneyView division={division} year={search.get("year") ?? ""} onYear={(year) => set({ year })} />}
        {tab === "customers" && <CustomersView division={division} />}
        {tab === "customer" && <CustomerView id={search.get("customer") ?? ""} onPick={(customer) => set({ customer })} />}
        {tab === "suppliers" && <SuppliersView division={division} />}
        {tab === "sales" && <SalesView division={division} />}
        {tab === "purchasing" && <PurchasingView division={division} />}
        {tab === "production" && <ProductionView division={division} />}
        {tab === "people" && <PeopleView division={division} />}
      </div>
    </main>
  );
}

function useTab<T>(tab: Tab, params: Record<string, string>, enabled = true) {
  return useQuery({
    queryKey: [...snapshotKey, tab, params],
    queryFn: () => snapshotTab<T>(tab, params),
    placeholderData: (previous) => previous,
    enabled,
  });
}

function Loading({ error }: { error: boolean }) {
  const { t } = useTranslation();
  return <p className="page-message">{error ? t("snap.failed") : t("common.loading")}</p>;
}

const withDivision = (path: string, division: string | null) =>
  division ? `${path}${path.includes("?") ? "&" : "?"}division=${division}` : path;

// --- Money -------------------------------------------------------------------------------------

function MoneyView({ division, year, onYear }: { division: string; year: string; onYear: (y: string) => void }) {
  const { t } = useTranslation();
  const monthLabel = useMonthLabel();
  const q = useTab<MoneyTab>("money", { division, year });
  if (!q.data) return <Loading error={q.isError} />;
  const d = q.data;
  const h = d.headline;
  const pl = (from: string, to: string) => withDivision(`/reports/financial?tab=pl&from=${from}&to=${to}`, d.division);
  const months: Column[] = d.trend.months.map((m) => ({
    label: monthLabel(m.month),
    title: monthLabel(m.month, true),
    values: { income: m.income, costs: m.costs },
  }));
  const years: Column[] = d.years.map((y) => ({
    label: y.label,
    title: y.current ? t("snap.yearSoFar", { label: y.label }) : t("snap.yearToSame", { label: y.label, date: day(y.same_to) }),
    values: { same: y.income_same_period, full: y.current ? null : y.income },
  }));
  return (
    <>
      <div className="tiles">
        <Tile label={t("dashboard.profitThisMonth")} figure={lkr(h.profit_month)} danger={negative(h.profit_month)} to={pl(h.month_from, d.today)} />
        <Tile
          label={t("dashboard.profitYear", { label: d.year.label })}
          figure={lkr(h.profit_year)}
          danger={negative(h.profit_year)}
          note={t("snap.sameLastYear", { amount: formatDecimal(h.profit_same_period_last_year) })}
          to={pl(d.year.from, d.today)}
        />
        <Tile
          label={t("snap.incomeYear")}
          figure={lkr(h.income_year)}
          note={h.income_change_pct === null ? t("snap.noLastYear") : t("snap.change", { pct: h.income_change_pct })}
          to={pl(d.year.from, d.today)}
        />
        <Tile label={t("snap.margin")} figure={h.margin_pct === null ? "–" : `${h.margin_pct}%`} note={t("snap.marginHelp")} />
      </div>
      <div className="snap-grid">
        <Panel
          wide
          title={t("snap.incomeCosts", { label: d.trend.label })}
          more={
            <div role="group" className="tabs small" aria-label={t("snap.whichYear")}>
              <button type="button" className={`tab ${year !== "last" ? "active" : ""}`} aria-pressed={year !== "last"} onClick={() => onYear("")}>
                {t("snap.thisYear")}
              </button>
              <button type="button" className={`tab ${year === "last" ? "active" : ""}`} aria-pressed={year === "last"} onClick={() => onYear("last")}>
                {t("snap.lastYear")}
              </button>
            </div>
          }
        >
          <ColumnChart
            label={t("snap.incomeCosts", { label: d.trend.label })}
            columns={months}
            series={[
              { key: "income", label: t("snap.income"), color: "--color-chart-1" },
              { key: "costs", label: t("snap.costs"), color: "--color-chart-2" },
            ]}
          />
        </Panel>
        <Panel title={t("snap.yearsTitle")}>
          <p className="muted">{t("snap.yearsHelp")}</p>
          <ColumnChart
            label={t("snap.yearsTitle")}
            columns={years}
            series={[
              { key: "same", label: t("snap.toSamePoint"), color: "--color-chart-1" },
              { key: "full", label: t("snap.fullYear"), color: "--color-chart-3" },
            ]}
          />
        </Panel>
        <Panel title={t("snap.costGroups", { label: d.year.label })} more={<Link to={pl(d.cost_groups.from, d.cost_groups.to)}>{t("snap.openReport")}</Link>}>
          <Donut
            label={t("snap.costGroups", { label: d.year.label })}
            total={d.cost_groups.total}
            parts={d.cost_groups.groups.map((g) => ({
              key: String(g.account_id ?? "other"),
              name: g.account_id === null ? t("snap.otherCosts") : g.name,
              value: g.amount,
              other: g.account_id === null,
              link: g.account_id === null ? undefined : withDivision(`/reports/financial?tab=gl&account=${g.account_id}&from=${d.cost_groups.from}&to=${d.cost_groups.to}`, d.division),
            }))}
          />
        </Panel>
        <Panel title={t("snap.balances")} more={<Link to="/reports/financial?tab=bs">{t("snap.balanceSheet")}</Link>}>
          <table className="snap-table">
            <tbody>
              {d.balances.map((b) => {
                const to =
                  b.kind === "receivables"
                    ? "/receivables"
                    : b.kind === "payables"
                      ? "/payables"
                      : b.account_id
                        ? `/reports/financial?tab=gl&account=${b.account_id}&from=${d.year.from}&to=${d.today}`
                        : "/reports/financial?tab=bs";
                return (
                  <tr key={`${b.kind}-${b.account_id ?? b.label}`}>
                    <th scope="row">
                      <Link to={to}>{t(`snap.balance.${b.kind}`, { defaultValue: b.label })}</Link>
                    </th>
                    <td className={`num ${negative(b.amount) ? "danger-text" : ""}`}>{formatDecimal(b.amount)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Panel>
      </div>
    </>
  );
}

// --- Customers ---------------------------------------------------------------------------------

function AgeChart({ aging, label }: { aging: Record<(typeof AGE_BANDS)[number], string>; label: string }) {
  const { t } = useTranslation();
  return (
    <ColumnChart
      label={label}
      height={170}
      columns={AGE_BANDS.map((b) => ({ label: t(`snap.age.${b}`), values: { amount: aging[b] } }))}
      series={[{ key: "amount", label: t("snap.amountDue"), color: "--color-chart-1" }]}
    />
  );
}

function CustomersView({ division }: { division: string }) {
  const { t } = useTranslation();
  const q = useTab<CustomersTab>("customers", { division });
  if (!q.data) return <Loading error={q.isError} />;
  const d = q.data;
  const h = d.headline;
  const customer = (id: number) => `/snapshot?tab=customer&customer=${id}`;
  return (
    <>
      <div className="tiles">
        <Tile label={t("dashboard.receivables")} figure={lkr(h.open_lkr)} note={t("snap.customersOwing", { count: h.customers_owing })} to="/receivables" />
        <Tile
          label={t("snap.overdue")}
          figure={lkr(h.overdue_lkr)}
          danger={h.overdue_count > 0}
          note={t("snap.overdueInvoices", { count: h.overdue_count })}
          to="/receivables"
        />
        <Tile
          label={t("snap.daysToPay")}
          figure={h.average_days === null ? "–" : t("snap.days", { days: h.average_days })}
          note={h.average_late === null ? t("snap.noPayments") : t("snap.late", { days: h.average_late })}
        />
        <Tile
          label={t("snap.invoicedYearWithTax")}
          figure={lkr(d.invoices.billed_lkr)}
          note={t("snap.invoiceCount", { count: d.invoices.count })}
          to="/tax-invoices"
        />
      </div>
      <div className="snap-grid">
        <Panel title={t("snap.owing")} more={<Link to="/receivables">{t("snap.agingReport")}</Link>}>
          {d.owing.length === 0 ? (
            <p className="muted">{t("snap.nobodyOwes")}</p>
          ) : (
            <table className="snap-table stack-on-phone">
              <thead>
                <tr>
                  <th>{t("snap.customer")}</th>
                  <th>{t("snap.oldestDue")}</th>
                  <th className="num">{t("snap.owes")}</th>
                </tr>
              </thead>
              <tbody>
                {d.owing.slice(0, 10).map((r) => (
                  <tr key={r.customer_id}>
                    <td data-label={t("snap.customer")}>
                      <Link to={customer(r.customer_id)}>{r.customer}</Link>
                    </td>
                    <td data-label={t("snap.oldestDue")} className={r.days_overdue > 0 ? "danger-text" : ""}>
                      {day(r.oldest_due)}
                      {r.days_overdue > 0 && ` · ${t("snap.daysLate", { count: r.days_overdue })}`}
                    </td>
                    <td data-label={t("snap.owes")} className="num">
                      {formatDecimal(r.open_lkr)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {d.owing.length > 10 && <p className="muted">{t("snap.andMore", { count: d.owing.length - 10 })}</p>}
        </Panel>
        <Panel title={t("snap.byAge")}>
          <AgeChart aging={d.aging} label={t("snap.byAge")} />
        </Panel>
        <Panel title={t("snap.paidUnpaid", { from: day(d.invoices.from) })}>
          <SplitBar
            label={t("snap.paidUnpaid", { from: day(d.invoices.from) })}
            parts={[
              { key: "paid", name: t("snap.paid"), value: d.invoices.paid_lkr, color: "--color-chart-3" },
              { key: "unpaid", name: t("snap.unpaid"), value: d.invoices.unpaid_lkr, color: "--color-chart-2" },
            ]}
          />
        </Panel>
        <Panel title={t("snap.toAct")}>
          <table className="snap-table">
            <tbody>
              {d.to_act.map((r) => (
                <tr key={r.label}>
                  <th scope="row">
                    <Link to={r.link}>{t(`snap.act.${r.link.slice(1)}`, { defaultValue: r.label })}</Link>
                  </th>
                  <td className="num">{r.count}</td>
                  <td className="num">{r.amount === null ? "" : formatDecimal(r.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
        <Panel title={t("snap.topCustomers", { from: day(d.top.from) })}>
          <BarList
            label={t("snap.salesBeforeTax")}
            rows={d.top.rows.map((r) => ({ key: r.customer_id, name: r.customer, value: r.sales_lkr, link: customer(r.customer_id) }))}
            compare={{ label: t("snap.sameLastYearShort"), color: "--color-chart-other", values: d.top.rows.map((r) => r.same_period_last_year) }}
          />
        </Panel>
        {d.recent_receipts && (
          <Panel title={t("snap.recentReceipts")} more={<Link to="/receipts">{t("snap.viewAll")}</Link>}>
            {d.recent_receipts.length === 0 ? (
              <p className="muted">{t("snap.nothing")}</p>
            ) : (
              <table className="snap-table stack-on-phone">
                <thead>
                  <tr>
                    <th>{t("snap.customer")}</th>
                    <th>{t("snap.date")}</th>
                    <th className="num">{t("snap.amount")}</th>
                  </tr>
                </thead>
                <tbody>
                  {d.recent_receipts.map((r) => (
                    <tr key={r.id}>
                      <td data-label={t("snap.customer")}>
                        <Link to={`/receipts/${r.id}`}>{r.customer}</Link>
                        <span className="muted"> · {r.status}</span>
                      </td>
                      <td data-label={t("snap.date")}>{day(r.date)}</td>
                      <td data-label={t("snap.amount")} className="num">
                        {formatDecimal(r.amount_lkr)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>
        )}
      </div>
    </>
  );
}

// --- One customer ------------------------------------------------------------------------------

function CustomerPicker({ onPick }: { onPick: (id: string) => void }) {
  const { t } = useTranslation();
  const [text, setText] = useState("");
  const found = useQuery({ queryKey: [...snapshotKey, "find", text], queryFn: () => snapshotCustomers(text) });
  return (
    <div className="snap-picker">
      <label>
        {t("snap.findCustomer")}
        <input type="search" value={text} onChange={(e) => setText(e.target.value)} placeholder={t("snap.codeOrName")} />
      </label>
      {found.data && (
        <ul className="snap-picks">
          {found.data.map((c) => (
            <li key={c.id}>
              <button type="button" className="link-button" onClick={() => onPick(String(c.id))}>
                {c.code} · {c.name}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function CustomerView({ id, onPick }: { id: string; onPick: (id: string) => void }) {
  const { t } = useTranslation();
  const monthLabel = useMonthLabel();
  const q = useTab<CustomerTab>("customer", { customer: id }, id !== "");
  if (!id) return <CustomerPicker onPick={onPick} />;
  if (!q.data) return <Loading error={q.isError} />;
  const d = q.data;
  const c = d.customer;
  const since = d.since ? Math.max(0, Number(d.today.slice(0, 4)) - Number(d.since.slice(0, 4))) : null;
  return (
    <>
      <div className="snap-customer-head">
        <h2>
          {c.code} · {c.name}
          {!c.active && <span className="muted"> ({t("snap.inactive")})</span>}
        </h2>
        <Link className="button-link secondary" to={glancePath(c.id)}>
          {t("glance.title")}
        </Link>
        <button type="button" className="secondary" onClick={() => onPick("")}>
          {t("snap.otherCustomer")}
        </button>
      </div>
      <div className="tiles">
        <Tile label={t("snap.openBalance")} figure={lkr(d.open_lkr)} note={t("snap.overdueAmount", { amount: formatDecimal(d.overdue_lkr) })} danger={d.overdue_lkr !== "0.00"} to="/receivables" />
        <Tile
          label={t("snap.creditLimit")}
          figure={c.credit_limit === null ? t("snap.noLimit") : lkr(c.credit_limit)}
          note={d.headroom_lkr === null ? t("snap.terms", { days: c.terms_days }) : t("snap.headroom", { amount: formatDecimal(d.headroom_lkr) })}
          danger={negative(d.headroom_lkr)}
        />
        <Tile
          label={t("snap.daysToPay")}
          figure={d.days_to_pay.average_days === null ? "–" : t("snap.days", { days: d.days_to_pay.average_days })}
          note={d.days_to_pay.average_late === null ? t("snap.noPayments") : t("snap.late", { days: d.days_to_pay.average_late })}
        />
        <Tile
          label={t("snap.salesYear", { label: d.sales.year_label })}
          figure={lkr(d.sales.this_year)}
          note={t("snap.sameLastYear", { amount: formatDecimal(d.sales.same_period_last_year) })}
        />
        <Tile
          label={t("snap.customerSince")}
          figure={d.since ? day(d.since) : "–"}
          note={since === null ? t("snap.noInvoicesYet") : t("snap.years", { count: since })}
        />
      </div>
      <div className="snap-grid">
        <Panel wide title={t("snap.salesByMonth")}>
          <ColumnChart
            label={t("snap.salesByMonth")}
            columns={d.sales.months.map((m) => ({ label: monthLabel(m.month), title: monthLabel(m.month, true), values: { this_year: m.this_year, last_year: m.last_year } }))}
            series={[
              { key: "this_year", label: t("snap.thisYear"), color: "--color-chart-1" },
              { key: "last_year", label: t("snap.lastYear"), color: "--color-chart-other" },
            ]}
          />
        </Panel>
        <Panel title={t("snap.recentInvoices")}>
          <DocTable
            rows={d.recent_invoices.map((i) => ({
              key: i.id,
              link: `/tax-invoices/${i.id}`,
              name: i.number,
              date: i.date,
              amount: i.total_lkr,
              note: i.open_lkr !== "0.00" ? t("snap.openAmount", { amount: formatDecimal(i.open_lkr) }) : t("snap.paid"),
              danger: i.overdue,
            }))}
          />
        </Panel>
        {d.recent_receipts && (
          <Panel title={t("snap.recentReceipts")}>
            <DocTable
              rows={d.recent_receipts.map((r) => ({ key: r.id, link: `/receipts/${r.id}`, name: r.number, date: r.date, amount: r.amount_lkr, note: r.reference || r.status }))}
            />
          </Panel>
        )}
        <Panel title={t("snap.bestProducts", { label: d.sales.year_label })}>
          <BarList
            label={t("snap.salesBeforeTax")}
            rows={d.best_products.map((p) => ({ key: p.product, name: p.description, value: p.amount, note: `${formatQuantity(p.quantity)} ${p.unit}` }))}
          />
        </Panel>
        <Panel title={t("snap.openOrders")} more={<span className="muted">{lkr(d.open_orders.total_lkr)}</span>}>
          <DocTable rows={d.open_orders.rows.map((o) => ({ key: o.id, link: `/sales-orders/${o.id}`, name: o.number, date: o.date, amount: o.value_lkr }))} />
        </Panel>
        <Panel title={t("snap.byYear")}>
          <ColumnChart
            height={160}
            label={t("snap.byYear")}
            columns={d.sales.years.map((y) => ({ label: y.label, values: { sales: y.sales_lkr } }))}
            series={[{ key: "sales", label: t("snap.salesBeforeTax"), color: "--color-chart-1" }]}
          />
        </Panel>
      </div>
    </>
  );
}

function DocTable({
  rows,
}: {
  rows: { key: number | string; link: string; name: string; date: string; amount: string; note?: string; danger?: boolean }[];
}) {
  const { t } = useTranslation();
  if (!rows.length) return <p className="muted">{t("snap.nothing")}</p>;
  return (
    <table className="snap-table stack-on-phone">
      <thead>
        <tr>
          <th>{t("snap.document")}</th>
          <th>{t("snap.date")}</th>
          <th className="num">{t("snap.amount")}</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.key}>
            <td data-label={t("snap.document")}>
              <Link to={r.link}>{r.name}</Link>
              {r.note && <span className={r.danger ? "danger-text" : "muted"}> · {r.note}</span>}
            </td>
            <td data-label={t("snap.date")}>{day(r.date)}</td>
            <td data-label={t("snap.amount")} className="num">
              {formatDecimal(r.amount)}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

// --- Suppliers ---------------------------------------------------------------------------------

function SuppliersView({ division }: { division: string }) {
  const { t } = useTranslation();
  const q = useTab<SuppliersTab>("suppliers", { division });
  if (!q.data) return <Loading error={q.isError} />;
  const d = q.data;
  const h = d.headline;
  return (
    <>
      <div className="tiles">
        <Tile label={t("dashboard.payables")} figure={lkr(h.open)} note={t("snap.suppliersOwed", { count: h.suppliers })} to="/payables" />
        <Tile label={t("snap.overdue")} figure={lkr(h.overdue)} danger={h.overdue !== "0.00"} to="/payables" />
        <Tile label={t("snap.dueSoon", { days: h.due_soon_days })} figure={lkr(h.due_soon)} to="/payables" />
      </div>
      <div className="snap-grid">
        <Panel title={t("snap.dueSoonList", { days: h.due_soon_days })}>
          {d.due_soon.length === 0 ? (
            <p className="muted">{t("snap.nothing")}</p>
          ) : (
            <table className="snap-table stack-on-phone">
              <thead>
                <tr>
                  <th>{t("snap.supplier")}</th>
                  <th>{t("snap.due")}</th>
                  <th className="num">{t("snap.amount")}</th>
                </tr>
              </thead>
              <tbody>
                {d.due_soon.map((r) => (
                  <tr key={`${r.document}-${r.reference}`}>
                    <td data-label={t("snap.supplier")}>
                      <Link to={r.link}>{r.supplier}</Link>
                      <span className="muted"> · {r.reference || r.document}</span>
                    </td>
                    <td data-label={t("snap.due")} className={r.days_overdue > 0 ? "danger-text" : ""}>
                      {day(r.due_date)}
                    </td>
                    <td data-label={t("snap.amount")} className="num">
                      {formatDecimal(r.open)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
        <Panel title={t("snap.byAge")}>
          <AgeChart aging={d.aging} label={t("snap.byAge")} />
        </Panel>
        <Panel title={t("snap.oweMost")}>
          <BarList label={t("snap.owed")} color="--color-chart-2" rows={d.owe_most.map((r) => ({ key: r.supplier_id, name: r.supplier, value: r.open, note: r.overdue !== "0.00" ? t("snap.overdueAmount", { amount: formatDecimal(r.overdue) }) : undefined }))} />
        </Panel>
        <Panel title={t("snap.vouchersOnTheirWay")} more={<Link to="/vouchers">{t("snap.viewAll")}</Link>}>
          <table className="snap-table">
            <tbody>
              {d.vouchers.map((v) => (
                <tr key={v.status}>
                  <th scope="row">
                    <Link to={`/vouchers?status=${v.status}`}>{t(`snap.voucher.${v.status}`, { defaultValue: v.label })}</Link>
                  </th>
                  <td className="num">{v.count}</td>
                  <td className="num">{formatDecimal(v.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Panel>
        {d.recent_payments && (
          <Panel title={t("snap.recentPayments")} more={<Link to="/payments">{t("snap.viewAll")}</Link>}>
            <DocTable rows={d.recent_payments.map((p) => ({ key: p.id, link: `/vouchers/${p.voucher_id}`, name: p.payee || p.number, date: p.date, amount: p.amount, note: p.method }))} />
          </Panel>
        )}
      </div>
    </>
  );
}

// --- Sales -------------------------------------------------------------------------------------

function SalesView({ division }: { division: string }) {
  const { t } = useTranslation();
  const monthLabel = useMonthLabel();
  const q = useTab<SalesTab>("sales", { division });
  if (!q.data) return <Loading error={q.isError} />;
  const d = q.data;
  const h = d.headline;
  return (
    <>
      <div className="tiles">
        <Tile label={t("snap.invoicedYear")} figure={lkr(h.invoiced_year)} note={t("snap.sameLastYear", { amount: formatDecimal(h.invoiced_same_period_last_year) })} to="/tax-invoices" />
        <Tile label={t("snap.liveQuotes")} figure={lkr(h.live_quotations.total)} note={t("snap.quoteCount", { count: h.live_quotations.count })} to="/sales/reports?tab=register" />
        <Tile
          label={t("snap.winRate", { label: d.year_label })}
          figure={h.win_rate === null ? "–" : `${h.win_rate}%`}
          note={t("snap.wonLost", { won: h.won, lost: h.lost })}
          to="/sales/reports?tab=winLoss"
        />
        <Tile label={t("snap.openOrders")} figure={lkr(h.open_orders.total)} note={t("snap.orderCount", { count: h.open_orders.count })} to="/sales-orders" />
        <Tile
          label={t("snap.lateDeliveries")}
          figure={String(h.late_deliveries)}
          danger={h.late_deliveries > 0}
          note={t("snap.dueThisWeek", { count: h.due_this_week })}
          to="/sales/reports?tab=orders"
        />
      </div>
      <div className="snap-grid">
        <Panel wide title={t("snap.salesByMonth")}>
          <ColumnChart
            label={t("snap.salesByMonth")}
            columns={d.months.map((m) => ({ label: monthLabel(m.month), title: monthLabel(m.month, true), values: { this_year: m.this_year, last_year: m.last_year } }))}
            series={[
              { key: "this_year", label: t("snap.thisYear"), color: "--color-chart-1" },
              { key: "last_year", label: t("snap.lastYear"), color: "--color-chart-other" },
            ]}
          />
        </Panel>
        <Panel title={t("snap.lateDeliveries")}>
          {d.late_deliveries.length === 0 ? (
            <p className="muted">{t("snap.noneLate")}</p>
          ) : (
            <DocTable rows={d.late_deliveries.map((r) => ({ key: `${r.id}-${r.item}-${r.due_date}`, link: `/sales-orders/${r.id}`, name: `${r.number} · ${r.customer}`, date: r.due_date, amount: r.value_lkr, note: `${r.item} (${r.quantity})`, danger: true }))} />
          )}
        </Panel>
        <Panel title={t("snap.bestProducts", { label: d.year_label })}>
          <BarList label={t("snap.salesBeforeTax")} rows={d.best_products.map((p) => ({ key: p.product, name: p.description, value: p.amount }))} />
        </Panel>
      </div>
    </>
  );
}

// --- Purchasing and stock ----------------------------------------------------------------------

function PurchasingView({ division }: { division: string }) {
  const { t } = useTranslation();
  const q = useTab<PurchasingTab>("purchasing", { division });
  if (!q.data) return <Loading error={q.isError} />;
  const d = q.data;
  const h = d.headline;
  return (
    <>
      <div className="tiles">
        <Tile label={t("snap.stockValue")} figure={lkr(h.stock_value)} to="/stock" />
        <Tile label={t("snap.openPos")} figure={String(h.open_orders)} note={t("snap.latePos", { count: h.overdue })} danger={h.overdue > 0} to="/purchasing/reports" />
        <Tile label={t("snap.grni")} figure={lkr(h.grni.total)} note={t("snap.grniCount", { count: h.grni.count })} to="/purchasing/reports" />
        <Tile label={t("snap.lowStock")} figure={String(d.low_stock_count)} danger={d.low_stock_count > 0} to="/reorder" />
        <Tile label={t("snap.qcWaiting")} figure={String(h.qc_waiting)} to="/inspections" />
        {h.held_invoices !== null && <Tile label={t("snap.heldInvoices")} figure={String(h.held_invoices)} danger={h.held_invoices > 0} to="/supplier-invoices" />}
      </div>
      <div className="snap-grid">
        <Panel title={t("snap.stockByKind")}>
          <Donut
            label={t("snap.stockByKind")}
            total={h.stock_value}
            parts={d.stock_by_kind.map((k) => ({ key: k.category, name: t(`snap.kind.${k.category}`, { defaultValue: k.label }), value: k.value }))}
          />
        </Panel>
        <Panel title={t("snap.lowStock")} more={<Link to="/reorder">{t("snap.viewAll")}</Link>}>
          {d.low_stock.length === 0 ? (
            <p className="muted">{t("snap.nothingLow")}</p>
          ) : (
            <table className="snap-table stack-on-phone">
              <thead>
                <tr>
                  <th>{t("snap.item")}</th>
                  <th className="num">{t("snap.onHand")}</th>
                  <th className="num">{t("snap.coming")}</th>
                  <th className="num">{t("snap.level")}</th>
                </tr>
              </thead>
              <tbody>
                {d.low_stock.map((r) => (
                  <tr key={`${r.item}-${r.store}`}>
                    <td data-label={t("snap.item")}>
                      {r.item} <span className="muted">· {r.store}</span>
                    </td>
                    <td data-label={t("snap.onHand")} className="num danger-text">
                      {formatQuantity(r.on_hand)} {r.unit}
                    </td>
                    <td data-label={t("snap.coming")} className="num">
                      {formatQuantity(r.coming)}
                    </td>
                    <td data-label={t("snap.level")} className="num">
                      {formatQuantity(r.level)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
        <Panel title={t("snap.latePosList")}>
          {d.late_orders.length === 0 ? (
            <p className="muted">{t("snap.noneLate")}</p>
          ) : (
            <DocTable
              rows={d.late_orders.map((o) => ({
                key: o.id,
                link: `/purchase-orders/${o.id}`,
                name: `${o.label} · ${o.supplier}`,
                date: o.delivery_date ?? "",
                amount: o.outstanding_lkr,
                note: t("snap.daysLate", { count: o.days_late ?? 0 }),
                danger: true,
              }))}
            />
          )}
        </Panel>
      </div>
    </>
  );
}

// --- Production --------------------------------------------------------------------------------

function ProductionView({ division }: { division: string }) {
  const { t } = useTranslation();
  const q = useTab<ProductionTab>("production", { division });
  if (!q.data) return <Loading error={q.isError} />;
  const d = q.data;
  const waiting = d.waiting ? Object.values(d.waiting).reduce((a, b) => a + b, 0) : null;
  return (
    <>
      <div className="tiles">
        <Tile label={t("snap.madeGood", { from: day(d.from) })} figure={formatQuantity(d.total.good)} to={`/production-reports?start=${d.from}&end=${d.to}`} />
        <Tile
          label={t("snap.rejects")}
          figure={formatQuantity(d.total.rejected)}
          note={d.total.reject_pct === null ? undefined : `${d.total.reject_pct}%`}
          to={`/production-reports?start=${d.from}&end=${d.to}`}
        />
        <Tile label={t("snap.oee")} figure={d.oee?.oee ? `${d.oee.oee}%` : "–"} note={t("snap.oeeHelp")} to="/oee" />
        <Tile label={t("snap.stoppedHours")} figure={formatQuantity(d.total.stopped_h)} note={t("snap.runHours", { hours: formatQuantity(d.total.run_h) })} />
        <Tile label={t("snap.mouldsDue")} figure={String(d.moulds_due)} danger={d.moulds_due > 0} to="/mould-maintenance" />
        {waiting !== null && <Tile label={t("snap.waitingProduction")} figure={String(waiting)} to="/approvals" />}
      </div>
      <div className="snap-grid">
        <Panel wide title={t("snap.outputByDay")}>
          <ColumnChart
            unit=""
            label={t("snap.outputByDay")}
            columns={d.days.map((x) => ({ label: x.day.slice(8), title: day(x.day), values: { good: x.good, rejected: x.rejected } }))}
            series={[
              { key: "good", label: t("snap.good"), color: "--color-chart-1" },
              { key: "rejected", label: t("snap.rejected"), color: "--color-chart-2" },
            ]}
          />
        </Panel>
        <Panel title={t("snap.oeeByMachine")} more={<Link to="/oee">{t("snap.openReport")}</Link>}>
          {d.machines.length === 0 ? (
            <p className="muted">{t("snap.nothing")}</p>
          ) : (
            <table className="snap-table stack-on-phone">
              <thead>
                <tr>
                  <th>{t("snap.machine")}</th>
                  <th className="num">{t("snap.availability")}</th>
                  <th className="num">{t("snap.performance")}</th>
                  <th className="num">{t("snap.quality")}</th>
                  <th className="num">{t("snap.oee")}</th>
                </tr>
              </thead>
              <tbody>
                {d.machines.map((m) => (
                  <tr key={m.machine}>
                    <td data-label={t("snap.machine")}>
                      {m.machine} <span className="muted">· {m.name}</span>
                    </td>
                    {(["availability", "performance", "quality", "oee"] as const).map((k) => (
                      <td key={k} data-label={t(`snap.${k}`)} className="num">
                        {m[k] === null ? "–" : `${m[k]}%`}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>
      </div>
    </>
  );
}

// --- People ------------------------------------------------------------------------------------

function PeopleView({ division }: { division: string }) {
  const { t } = useTranslation();
  const monthLabel = useMonthLabel();
  const q = useTab<PeopleTab>("people", { division });
  if (!q.data) return <Loading error={q.isError} />;
  const d = q.data;
  const h = d.headline;
  return (
    <>
      <div className="tiles">
        <Tile label={t("snap.working")} figure={String(h.working)} to="/employees" />
        <Tile label={t("snap.joined")} figure={String(h.joined_12m)} note={t("snap.left", { count: h.left_12m })} to="/employees" />
        <Tile label={t("snap.onLeaveToday")} figure={String(h.on_leave_today)} to="/leave" />
      </div>
      <div className="snap-grid">
        <Panel wide title={t("snap.payrollCost")} more={<Link to="/payroll">{t("snap.openReport")}</Link>}>
          <p className="muted">{t("snap.payrollHelp")}</p>
          <ColumnChart
            label={t("snap.payrollCost")}
            columns={d.payroll.map((m) => ({ label: monthLabel(m.month), title: monthLabel(m.month, true), values: { cost: m.cost, net: m.net } }))}
            series={[
              { key: "cost", label: t("snap.costToCompany"), color: "--color-chart-1" },
              { key: "net", label: t("snap.netPay"), color: "--color-chart-3" },
            ]}
          />
        </Panel>
        <Panel title={t("snap.byType")}>
          <BarList label={t("snap.working")} rows={d.by_type.map((x) => ({ key: x.type, name: t(`snap.type.${x.type}`, { defaultValue: x.label }), value: String(x.count) }))} />
          {d.by_division.length > 1 && (
            <>
              <h3>{t("snap.byDivision")}</h3>
              <BarList label={t("snap.working")} color="--color-chart-3" rows={d.by_division.map((x) => ({ key: x.division, name: x.division, value: String(x.count) }))} />
            </>
          )}
        </Panel>
        <Panel title={t("snap.onLeaveToday")}>
          {d.on_leave.length === 0 ? (
            <p className="muted">{t("snap.nobodyOnLeave")}</p>
          ) : (
            <ul className="snap-list">
              {d.on_leave.map((x) => (
                <li key={x.employee}>
                  <strong>{x.employee}</strong> {x.name} · {x.leave}
                  {x.half_day ? ` (${t("snap.halfDay")})` : ` · ${t("snap.until", { date: day(x.until) })}`}
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
    </>
  );
}
