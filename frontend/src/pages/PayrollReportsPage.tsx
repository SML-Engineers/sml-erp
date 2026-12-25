import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";

import { listDivisions } from "../api/admin";
import SimpleReport, { type ReportColumn } from "../components/SimpleReport";

type Tab = "time" | "people" | "items" | "leave";
const TABS: Tab[] = ["time", "people", "items", "leave"];
const PATHS: Record<Tab, string> = {
  time: "/payroll-reports/time-summary/",
  people: "/employees/list/",
  items: "/payroll-reports/pay-items/",
  leave: "/payroll-reports/leave-balances/",
};

interface PayItems {
  months: string[];
  rows: { code: string; name: string; kind: string; months: Record<string, string>; total: string }[];
}
interface LeaveBalances {
  kinds: { code: string; name: string }[];
  rows: { number: string; name: string; division: string; section: string; leave: Record<string, Record<string, string>> }[];
}

/** Payroll reports from the QuickBooks lists (owner, 25 Dec 2026, group 5): time summary by
 * pay type and the employee list (no NIC, birthday, address or bank details); from SAP's list,
 * pay items by month and everyone's leave balances. */
export default function PayrollReportsPage() {
  const { t } = useTranslation();
  const [search, setSearch] = useSearchParams();
  const asked = search.get("tab") as Tab | null;
  const tab: Tab = asked && TABS.includes(asked) ? asked : "time";
  const set = (changes: Record<string, string>) => {
    const next = new URLSearchParams(search);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setSearch(next, { replace: true });
  };
  const divisions = useQuery({ queryKey: ["divisions", "mine"], queryFn: listDivisions });
  const division = search.get("division") ?? "";
  const month = search.get("month") ?? "";
  const left = search.get("include_left") ?? "";
  const from = search.get("from") ?? "";
  const to = search.get("to") ?? "";
  const year = search.get("year") ?? "";
  const hours = (key: string, label: string): ReportColumn => ({ key, label, kind: "number" });
  const columns: Record<Tab, ReportColumn[]> = {
    time: [
      { key: "number", label: t("prr.number") },
      { key: "name", label: t("prr.name") },
      { key: "section", label: t("prr.section") },
      hours("days_worked", t("prr.daysWorked")),
      hours("worked", t("prr.worked")),
      hours("normal", t("prr.normal")),
      hours("ot_working", t("prr.otWorking")),
      hours("ot_sunday", t("prr.otSunday")),
      hours("ot_holiday", t("prr.otHoliday")),
      hours("leave_days", t("prr.leaveDays")),
      hours("absent_days", t("prr.absentDays")),
      hours("nopay", t("prr.nopay")),
    ],
    people: [
      { key: "number", label: t("prr.number") },
      { key: "name", label: t("prr.name") },
      { key: "division", label: t("vouchers.division") },
      { key: "section", label: t("prr.section") },
      { key: "designation", label: t("prr.designation") },
      { key: "type", label: t("prr.type") },
      { key: "phone", label: t("rr.phone") },
      { key: "email", label: t("rr.email") },
      { key: "join_date", label: t("prr.joined") },
      { key: "leaving_date", label: t("prr.left") },
    ],
    items: [
      { key: "code", label: t("prr.code") },
      { key: "name", label: t("prr.payItem") },
      { key: "kind", label: t("prr.kind") },
    ],
    leave: [
      { key: "number", label: t("prr.number") },
      { key: "name", label: t("prr.name") },
      { key: "division", label: t("vouchers.division") },
    ],
  };
  const params: Record<string, string> = {
    time: { division, month },
    people: { include_left: left },
    items: { division, from, to },
    leave: { division, year },
  }[tab];
  const divisionPicker = (
    <label>
      {t("vouchers.division")}
      <select value={division} onChange={(e) => set({ division: e.target.value })}>
        <option value="">—</option>
        {(divisions.data ?? []).map((d) => (
          <option key={d.code} value={d.code}>
            {d.code} {d.name}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <main className="page">
      <h1>{t("prr.title")}</h1>
      <p className="muted">{t("prr.help")}</p>
      <div role="tablist" aria-label={t("prr.title")} className="tabs">
        {TABS.map((name) => (
          <button key={name} type="button" role="tab" className={`tab ${tab === name ? "active" : ""}`} aria-selected={tab === name} onClick={() => set({ tab: name })}>
            {t(`prr.tabs.${name}`)}
          </button>
        ))}
      </div>
      <div className="toolbar">
        {tab === "time" && (
          <>
            {divisionPicker}
            <label>
              {t("prr.month")}
              <input type="month" value={month} onChange={(e) => set({ month: e.target.value })} />
            </label>
          </>
        )}
        {tab === "people" && (
          <label className="check">
            <input type="checkbox" checked={left === "1"} onChange={(e) => set({ include_left: e.target.checked ? "1" : "" })} /> {t("prr.includeLeft")}
          </label>
        )}
        {tab === "items" && (
          <>
            {divisionPicker}
            <label>
              {t("exports.from")}
              <input type="month" value={from} onChange={(e) => set({ from: e.target.value })} />
            </label>
            <label>
              {t("fr.to")}
              <input type="month" value={to} onChange={(e) => set({ to: e.target.value })} />
            </label>
          </>
        )}
        {tab === "leave" && (
          <>
            {divisionPicker}
            <label>
              {t("prr.year")}
              <input type="number" min="2000" max="2100" value={year} onChange={(e) => set({ year: e.target.value })} />
            </label>
          </>
        )}
      </div>
      <SimpleReport
        key={tab}
        path={PATHS[tab]}
        params={params}
        label={t(`prr.tabs.${tab}`)}
        columns={columns[tab]}
        note={t(`prr.notes.${tab}`)}
        rowsOf={(data) => {
          if (tab === "items") {
            return (data as PayItems).rows.map((r) => ({ ...r, ...r.months, kind: t(`prr.kinds.${r.kind}`) }));
          }
          if (tab === "leave") {
            return (data as LeaveBalances).rows.map((r) => {
              const flat: Record<string, string> = { number: r.number, name: r.name, division: r.division };
              for (const [code, c] of Object.entries(r.leave)) {
                flat[`${code}_granted`] = c.granted;
                flat[`${code}_taken`] = c.taken;
                flat[`${code}_pending`] = c.pending;
                flat[`${code}_left`] = c.available;
              }
              return flat;
            });
          }
          return (data as { rows: Record<string, unknown>[] }).rows;
        }}
        columnsOf={(data) => {
          if (tab === "items") {
            const d = data as PayItems;
            return [...d.months.map((m) => ({ key: m, label: m, kind: "money" as const })), { key: "total", label: t("prr.total"), kind: "money" as const }];
          }
          if (tab === "leave") {
            return (data as LeaveBalances).kinds.flatMap((k) =>
              (["granted", "taken", "pending", "left"] as const).map((part) => ({
                key: `${k.code}_${part}`,
                label: `${k.name}: ${t(`prr.leave.${part}`)}`,
                kind: "number" as const,
              })),
            );
          }
          return [];
        }}
        above={(data) => {
          const d = data as { period?: string; division?: string; confirmed?: boolean };
          if (tab !== "time" || !d.period) return null;
          return (
            <p>
              {t("prr.showing", { division: d.division, period: d.period })} {d.confirmed ? "" : t("prr.notConfirmed")}
            </p>
          );
        }}
      />
    </main>
  );
}
