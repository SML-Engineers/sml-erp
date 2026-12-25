import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";

import BarChart from "../components/BarChart";
import SimpleReport, { type ReportColumn, type Row } from "../components/SimpleReport";
import { formatDecimal } from "../lib/decimal";
import { factoryToday } from "../lib/time";

type Tab = "owed" | "paid" | "suppliers" | "customers";
const TABS: Tab[] = ["owed", "paid", "suppliers", "customers"];
const PATH: Record<Tab, string> = {
  owed: "/payables/open-bills/",
  paid: "/payables/bills-and-payments/",
  suppliers: "/payees/contacts/",
  customers: "/customers/contacts/",
};
const BANDS = ["current", "d30", "d60", "d90", "over90"];
const monthStart = (day: string) => `${day.slice(0, 8)}01`;

/** Payables reports and contact lists from the QuickBooks lists (owner, 25 Dec 2026,
 * group 3). */
export default function PayableReportsPage() {
  const { t } = useTranslation();
  const [search, setSearch] = useSearchParams();
  const asked = search.get("tab") as Tab | null;
  const tab: Tab = asked && TABS.includes(asked) ? asked : "owed";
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
  const inactive = search.get("include_inactive") ?? "";
  const params: Record<string, string> =
    tab === "owed" ? { as_at: asAt } : tab === "paid" ? { from, to } : { include_inactive: inactive };
  const doc = (r: Row) => <Link to={String(r.link)}>{String(r.document)}</Link>;

  const columns: Record<Tab, ReportColumn[]> = {
    owed: [
      { key: "document", label: t("apr.document"), cell: doc },
      { key: "reference", label: t("apr.reference") },
      { key: "supplier", label: t("apr.supplier") },
      { key: "date", label: t("rr.date") },
      { key: "due_date", label: t("rr.due") },
      { key: "band", label: t("rr.age") },
      { key: "days_overdue", label: t("rr.daysOverdue"), kind: "number" },
      { key: "total", label: t("rr.total"), kind: "money" },
      { key: "open", label: t("apr.owed"), kind: "money" },
    ],
    paid: [
      { key: "document", label: t("apr.document"), cell: doc },
      { key: "reference", label: t("apr.reference") },
      { key: "supplier", label: t("apr.supplier") },
      { key: "date", label: t("rr.date") },
      { key: "total", label: t("rr.total"), kind: "money" },
      {
        key: "applied",
        label: t("apr.applied"),
        cell: (r) => (
          <ul className="plain-list">
            {(r.applied as { what: string; number: string; date: string; amount: string }[]).map((x, i) => (
              <li key={i}>
                {x.date} · {x.what} {x.number} · {formatDecimal(x.amount)}
              </li>
            ))}
          </ul>
        ),
      },
      { key: "open", label: t("apr.owed"), kind: "money" },
    ],
    suppliers: [
      { key: "code", label: t("rr.code") },
      { key: "name", label: t("apr.supplier") },
      { key: "contact_person", label: t("apr.contact") },
      { key: "contact_phone", label: t("apr.contactPhone") },
      { key: "phone", label: t("rr.phone") },
      { key: "email", label: t("rr.email") },
      { key: "address", label: t("apr.address") },
      { key: "terms", label: t("rr.terms"), kind: "number" },
    ],
    customers: [
      { key: "code", label: t("rr.code") },
      { key: "name", label: t("rr.customer") },
      { key: "phone", label: t("rr.phone") },
      { key: "email", label: t("rr.email") },
      { key: "billing_address", label: t("apr.billing") },
      { key: "delivery_address", label: t("apr.delivery") },
      { key: "terms", label: t("rr.terms"), kind: "number" },
    ],
  };

  const above = (data: unknown) => {
    if (tab !== "owed") return null;
    const rows = (data as { rows: Row[] }).rows;
    if (rows.length === 0) return null;
    const sums = BANDS.map((b) => rows.filter((r) => r.bucket === b).reduce((acc, r) => acc + Number(r.open), 0));
    return (
      <>
        <BarChart label={t("common.agingChart")} bars={BANDS.map((b, i) => ({ label: t(`ar.buckets.${b}`), value: sums[i].toFixed(2) }))} />
        <p>{t("rr.totalLkr", { amount: formatDecimal((data as { total: string }).total) })}</p>
      </>
    );
  };

  return (
    <main className="page">
      <h1>{t("apr.title")}</h1>
      <p className="muted">{t("apr.help")}</p>
      <div role="tablist" aria-label={t("apr.title")} className="tabs">
        {TABS.map((name) => (
          <button key={name} type="button" role="tab" className={`tab ${tab === name ? "active" : ""}`} aria-selected={tab === name} onClick={() => set({ tab: name })}>
            {t(`apr.tabs.${name}`)}
          </button>
        ))}
      </div>
      <div className="toolbar">
        {tab === "owed" && (
          <label>
            {t("ar.asAt")}
            <input type="date" value={asAt} onChange={(e) => set({ as_at: e.target.value })} />
          </label>
        )}
        {tab === "paid" && (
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
        {(tab === "suppliers" || tab === "customers") && (
          <label className="check">
            <input type="checkbox" checked={inactive === "1"} onChange={(e) => set({ include_inactive: e.target.checked ? "1" : "" })} /> {t("apr.inactive")}
          </label>
        )}
      </div>
      <SimpleReport key={tab} path={PATH[tab]} params={params} label={t(`apr.tabs.${tab}`)} columns={columns[tab]} note={t(`apr.notes.${tab}`)} above={above} />
    </main>
  );
}
