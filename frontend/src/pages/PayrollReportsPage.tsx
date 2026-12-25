import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";

import { listDivisions } from "../api/admin";
import SimpleReport, { type ReportColumn } from "../components/SimpleReport";

type Tab = "time" | "people";
const TABS: Tab[] = ["time", "people"];

/** Payroll reports from the QuickBooks lists (owner, 25 Dec 2026, group 5): time summary by
 * pay type and the employee list (no NIC, birthday, address or bank details). */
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
  };
  const params: Record<string, string> = tab === "time" ? { division, month } : { include_left: left };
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
        {tab === "time" ? (
          <>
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
            <label>
              {t("prr.month")}
              <input type="month" value={month} onChange={(e) => set({ month: e.target.value })} />
            </label>
          </>
        ) : (
          <label className="check">
            <input type="checkbox" checked={left === "1"} onChange={(e) => set({ include_left: e.target.checked ? "1" : "" })} /> {t("prr.includeLeft")}
          </label>
        )}
      </div>
      <SimpleReport
        key={tab}
        path={tab === "time" ? "/payroll-reports/time-summary/" : "/employees/list/"}
        params={params}
        label={t(`prr.tabs.${tab}`)}
        columns={columns[tab]}
        note={t(`prr.notes.${tab}`)}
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
