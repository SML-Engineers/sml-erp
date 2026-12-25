import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";

import { listDivisions } from "../api/admin";
import { apiGet, ApiError } from "../api/client";
import ExportLinks from "../components/ExportLinks";
import SimpleReport, { type Row } from "../components/SimpleReport";
import { formatQuantity } from "../lib/decimal";

type Tab = "needs" | "load";
const TABS: Tab[] = ["needs", "load"];

interface Load {
  days: string[];
  rows: {
    machine: string;
    name: string;
    planned: number;
    available: number;
    load: string | null;
    days: { day: string; planned: number; available: number; load: string | null }[];
  }[];
}

const percent = (load: string | null) => (load === null ? "" : load === "over" ? "!" : `${load}%`);

/** Production reports from SAP's list (owner, 25 Dec 2026): stock against what released
 * production orders still need (MD04), and the capacity load of each moulding machine from the
 * plan (CM01). */
export default function PlanningReportsPage() {
  const { t } = useTranslation();
  const [search, setSearch] = useSearchParams();
  const asked = search.get("tab") as Tab | null;
  const tab: Tab = asked && TABS.includes(asked) ? asked : "needs";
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
  const short = search.get("short") ?? "";
  const start = search.get("start") ?? "";
  const days = search.get("days") ?? "14";
  return (
    <main className="page">
      <h1>{t("pdr.title")}</h1>
      <p className="muted">{t("pdr.help")}</p>
      <div role="tablist" aria-label={t("pdr.title")} className="tabs">
        {TABS.map((name) => (
          <button key={name} type="button" role="tab" className={`tab ${tab === name ? "active" : ""}`} aria-selected={tab === name} onClick={() => set({ tab: name })}>
            {t(`pdr.tabs.${name}`)}
          </button>
        ))}
      </div>
      <div className="toolbar">
        {tab === "needs" ? (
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
            <label className="check">
              <input type="checkbox" checked={short === "1"} onChange={(e) => set({ short: e.target.checked ? "1" : "" })} /> {t("pdr.shortOnly")}
            </label>
          </>
        ) : (
          <>
            <label>
              {t("pdr.start")}
              <input type="date" value={start} onChange={(e) => set({ start: e.target.value })} />
            </label>
            <label>
              {t("pdr.days")}
              <input type="number" min="1" max="31" value={days} onChange={(e) => set({ days: e.target.value })} />
            </label>
          </>
        )}
      </div>
      {tab === "needs" ? (
        <SimpleReport
          path="/stock-requirements/"
          params={{ division, short }}
          label={t("pdr.tabs.needs")}
          note={t("pdr.needsNote")}
          rowsOf={(data) => data as Row[]}
          columns={[
            { key: "division", label: t("vouchers.division") },
            { key: "code", label: t("pdr.item"), cell: (r) => `${r.code} ${r.name}` },
            { key: "unit", label: t("pdr.unit") },
            { key: "on_hand", label: t("pdr.onHand"), kind: "number", cell: (r) => formatQuantity(String(r.on_hand)) },
            { key: "coming", label: t("pdr.coming"), kind: "number", cell: (r) => formatQuantity(String(r.coming)) },
            { key: "needed", label: t("pdr.needed"), kind: "number", cell: (r) => formatQuantity(String(r.needed)) },
            {
              key: "balance",
              label: t("pdr.balance"),
              kind: "number",
              cell: (r) => (r.short ? <strong className="form-error">{formatQuantity(String(r.balance))}</strong> : formatQuantity(String(r.balance))),
            },
            {
              key: "orders",
              label: t("pdr.orders"),
              cell: (r) =>
                (r.orders as { order: string; id: number }[]).map((o, i) => (
                  <span key={o.id}>
                    {i > 0 && ", "}
                    <Link to={`/production-orders?order=${o.id}`} className="mono">
                      {o.order}
                    </Link>
                  </span>
                )),
            },
          ]}
        />
      ) : (
        <LoadTab params={{ start, days }} />
      )}
    </main>
  );
}

function LoadTab({ params }: { params: Record<string, string> }) {
  const { t } = useTranslation();
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v));
  const report = useQuery({
    queryKey: ["planning-reports", "load", params],
    queryFn: () => apiGet<Load>(`/production-plan/capacity/${q.toString() ? `?${q}` : ""}`),
  });
  const label = t("pdr.tabs.load");
  return (
    <section className="panel" aria-label={label}>
      <ExportLinks path="/production-plan/capacity/" params={params} label={label} />
      {report.error ? (
        <p className="form-error" role="alert">
          {report.error instanceof ApiError && report.error.detail ? report.error.detail : t("common.error")}
        </p>
      ) : null}
      {report.data && report.data.rows.length === 0 && <p role="status">{t("acr.noneFound")}</p>}
      {report.data && report.data.rows.length > 0 && (
        <div className="table-wrap">
          <table aria-label={label}>
            <thead>
              <tr>
                <th>{t("pdr.machine")}</th>
                {report.data.days.map((d) => (
                  <th key={d} className="num">
                    {d.slice(5)}
                  </th>
                ))}
                <th className="num">{t("prr.total")}</th>
              </tr>
            </thead>
            <tbody>
              {report.data.rows.map((r) => (
                <tr key={r.machine}>
                  <td>
                    <span className="mono">{r.machine}</span> {r.name}
                  </td>
                  {r.days.map((c) => (
                    <td key={c.day} className="num" title={t("pdr.cell", { planned: c.planned, available: c.available })}>
                      {c.load === "over" || Number(c.load) > 100 ? <strong className="form-error">{percent(c.load)}</strong> : percent(c.load)}
                    </td>
                  ))}
                  <td className="num">{percent(r.load)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted">{t("pdr.loadNote")}</p>
    </section>
  );
}
