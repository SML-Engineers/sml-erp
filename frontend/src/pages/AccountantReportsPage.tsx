import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";

import {
  accountantKey,
  adjustedTrialBalance,
  closedMonthExceptions,
  equityChanges,
  exchangeGains,
  ledgerSummary,
  PATHS,
  pnlColumns,
  vatExceptions,
  voidedDeleted,
} from "../api/accountantReports";
import { listDivisions } from "../api/admin";
import { ApiError } from "../api/client";
import BarChart from "../components/BarChart";
import ExportLinks from "../components/ExportLinks";
import SimpleReport, { type Row } from "../components/SimpleReport";
import { formatDecimal } from "../lib/decimal";
import { factoryToday } from "../lib/time";

type Tab = "cols" | "eq" | "ls" | "atb" | "fa" | "closed" | "voided" | "vat" | "fx";
const TABS: Tab[] = ["cols", "eq", "ls", "atb", "fa", "closed", "voided", "vat", "fx"];
/** Reports for one division as well as the company. */
const BY_DIVISION: Tab[] = ["ls", "atb"];

const monthStart = (day: string) => `${day.slice(0, 8)}01`;
const show = (amount: string | null | undefined) => (!amount || amount === "0.00" ? "" : formatDecimal(amount));
const stamp = (value: string) => (value ? value.replace("T", " ").slice(0, 16) : "");
const entryLink = (e: { id: number; number: string }) => (
  <Link to={`/journal?entry=${e.id}&q=${encodeURIComponent(e.number)}`} className="mono">
    {e.number}
  </Link>
);

function ErrorLine({ error }: { error: unknown }) {
  const { t } = useTranslation();
  if (!error) return null;
  return (
    <p className="form-error" role="alert">
      {error instanceof ApiError && error.detail ? error.detail : t("common.error")}
    </p>
  );
}

function Panel({ tab, params, error, children, note }: { tab: Tab; params: Record<string, string>; error: unknown; children: ReactNode; note?: string }) {
  const { t } = useTranslation();
  const label = t(`acr.tabs.${tab}`);
  return (
    <section className="panel" aria-label={label}>
      <ExportLinks path={PATHS[tab]} params={params} label={label} />
      <ErrorLine error={error} />
      {children}
      {note && <p className="muted">{note}</p>}
    </section>
  );
}

/** Accountant reports (owner, 25 Dec 2026, from the QuickBooks lists): profit and loss in
 * columns, changes in equity, ledger summary, adjusted trial balance, and the control reports
 * (entries posted into closed months, cancelled and deleted documents, invoice lines with no
 * tax code, exchange gains and losses). */
export default function AccountantReportsPage() {
  const { t } = useTranslation();
  const [search, setSearch] = useSearchParams();
  const asked = search.get("tab") as Tab | null;
  const tab: Tab = asked && TABS.includes(asked) ? asked : "cols";
  const get = (name: string, fallback = "") => search.get(name) ?? fallback;
  const set = (changes: Record<string, string>) => {
    const next = new URLSearchParams(search);
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value);
      else next.delete(key);
    }
    setSearch(next, { replace: true });
  };
  const divisions = useQuery({ queryKey: ["divisions", "mine"], queryFn: listDivisions });
  const to = get("to", factoryToday());
  const from = get("from", monthStart(to));
  const division = BY_DIVISION.includes(tab) ? get("division") : "";
  const params = { from, to, ...(division ? { division } : {}) };

  return (
    <main className="page">
      <h1>{t("acr.title")}</h1>
      <p className="muted">{t("acr.help")}</p>
      <div role="tablist" aria-label={t("acr.title")} className="tabs">
        {TABS.map((name) => (
          <button
            key={name}
            type="button"
            role="tab"
            className={`tab ${tab === name ? "active" : ""}`}
            aria-selected={tab === name}
            onClick={() => set({ tab: name })}
          >
            {t(`acr.tabs.${name}`)}
          </button>
        ))}
      </div>
      <div className="toolbar">
        <label>
          {t("exports.from")}
          <input type="date" value={from} onChange={(e) => set({ from: e.target.value })} />
        </label>
        <label>
          {t("fr.to")}
          <input type="date" value={to} onChange={(e) => set({ to: e.target.value })} />
        </label>
        {BY_DIVISION.includes(tab) && (
          <label>
            {t("vouchers.division")}
            <select value={division} onChange={(e) => set({ division: e.target.value })}>
              <option value="">{t("fr.company")}</option>
              {(divisions.data ?? []).map((d) => (
                <option key={d.code} value={d.code}>
                  {d.code} {d.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {tab === "cols" && (
          <>
            <label>
              {t("acr.columns")}
              <select value={get("columns", "month")} onChange={(e) => set({ columns: e.target.value })}>
                {["month", "quarter", "division", "compare"].map((c) => (
                  <option key={c} value={c}>
                    {t(`acr.by.${c}`)}
                  </option>
                ))}
              </select>
            </label>
            <label className="check">
              <input type="checkbox" checked={get("percent") === "1"} onChange={(e) => set({ percent: e.target.checked ? "1" : "" })} />{" "}
              {t("acr.percent")}
            </label>
          </>
        )}
      </div>
      {tab === "cols" && <ColumnsTab params={{ ...params, columns: get("columns", "month"), percent: get("percent") }} />}
      {tab === "eq" && <EquityTab params={params} />}
      {tab === "ls" && <LedgerSummaryTab params={params} />}
      {tab === "atb" && <AdjustedTab params={params} />}
      {tab === "closed" && <ClosedTab params={params} />}
      {tab === "voided" && <VoidedTab params={params} />}
      {tab === "vat" && <VatTab params={params} />}
      {tab === "fx" && <ExchangeTab params={params} />}
      {tab === "fa" && <AssetBalancesTab params={params} />}
    </main>
  );
}

function ColumnsTab({ params }: { params: Record<string, string> }) {
  const { t } = useTranslation();
  const report = useQuery({ queryKey: [...accountantKey, "cols", params], queryFn: () => pnlColumns(params) });
  const data = report.data;
  const percent = params.percent === "1";
  const compare = data?.how === "compare";
  const profit = data?.rows.find((r) => r.kind === "total");
  const chartColumns = (data?.columns ?? []).filter((c) => c.key !== "total");
  return (
    <Panel tab="cols" params={params} error={report.error} note={t("acr.colsNote")}>
      {data && profit && chartColumns.length > 1 && (
        <BarChart label={t("acr.profitChart")} bars={chartColumns.map((c) => ({ label: c.label, value: String(profit[c.key] ?? "0") }))} />
      )}
      {data && (
        <div className="table-wrap">
          <table aria-label={t("acr.tabs.cols")}>
            <thead>
              <tr>
                <th>{t("mj.account")}</th>
                {data.columns.map((c) => (
                  <th key={c.key} className="num" colSpan={(percent ? 2 : 1) + (compare && c.key !== "now" ? 1 : 0)}>
                    {c.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r, i) => {
                const strong = r.kind !== "account";
                const cell = (text: ReactNode, key: string) => (
                  <td key={key} className="num">
                    {strong ? <strong>{text}</strong> : text}
                  </td>
                );
                return (
                  <tr key={`${r.label}-${i}`}>
                    <td>{strong ? <strong>{r.label}</strong> : r.label}</td>
                    {data.columns.flatMap((c) => {
                      const cells = [cell(show(r[c.key] as string), c.key)];
                      if (percent) cells.push(cell(r[`${c.key}_pct`] != null ? `${r[`${c.key}_pct`]}%` : "", `${c.key}-pct`));
                      if (compare && c.key !== "now") cells.push(cell(show(r[`${c.key}_change`] as string), `${c.key}-change`));
                      return cells;
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {compare && <p className="muted">{t("acr.compareNote")}</p>}
    </Panel>
  );
}

function EquityTab({ params }: { params: Record<string, string> }) {
  const { t } = useTranslation();
  const report = useQuery({ queryKey: [...accountantKey, "eq", params], queryFn: () => equityChanges(params) });
  const data = report.data;
  return (
    <Panel tab="eq" params={params} error={report.error} note={t("acr.eqNote")}>
      {data && (
        <div className="table-wrap">
          <table aria-label={t("acr.tabs.eq")}>
            <thead>
              <tr>
                <th />
                <th className="num">{t("acr.at", { date: data.from })}</th>
                <th className="num">{t("acr.profit")}</th>
                <th className="num">{t("acr.other")}</th>
                <th className="num">{t("acr.at", { date: data.to })}</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => {
                const strong = r.kind === "total";
                const v = (x: string) => (strong ? <strong>{formatDecimal(x)}</strong> : show(x));
                return (
                  <tr key={r.label}>
                    <td>{strong ? <strong>{r.label}</strong> : r.label}</td>
                    <td className="num">{v(r.opening)}</td>
                    <td className="num">{v(r.profit)}</td>
                    <td className="num">{v(r.other)}</td>
                    <td className="num">{v(r.closing)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function LedgerSummaryTab({ params }: { params: Record<string, string> }) {
  const { t } = useTranslation();
  const report = useQuery({ queryKey: [...accountantKey, "ls", params], queryFn: () => ledgerSummary(params) });
  const data = report.data;
  const ledger = (id: number) => `/reports/financial?${new URLSearchParams({ tab: "gl", account: String(id), from: data?.from ?? "", to: data?.to ?? "" })}`;
  return (
    <Panel tab="ls" params={params} error={report.error} note={t("acr.lsNote")}>
      {data && (
        <div className="table-wrap">
          <table aria-label={t("acr.tabs.ls")}>
            <thead>
              <tr>
                <th>{t("mj.account")}</th>
                <th>{t("fr.type")}</th>
                <th className="num">{t("acr.opening")}</th>
                <th className="num">{t("mj.debit")}</th>
                <th className="num">{t("mj.credit")}</th>
                <th className="num">{t("acr.closing")}</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <tr key={r.account.id}>
                  <td>
                    <Link to={ledger(r.account.id)}>
                      <span className="mono">{r.account.number}</span> {r.account.name}
                    </Link>
                  </td>
                  <td>{r.account.account_type_label}</td>
                  <td className="num">{formatDecimal(r.opening)}</td>
                  <td className="num">{show(r.debit)}</td>
                  <td className="num">{show(r.credit)}</td>
                  <td className="num">{formatDecimal(r.closing)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th colSpan={3}>{t("vouchers.total")}</th>
                <th className="num">{formatDecimal(data.totals.debit)}</th>
                <th className="num">{formatDecimal(data.totals.credit)}</th>
                <th />
              </tr>
            </tfoot>
          </table>
        </div>
      )}
      {data?.rows.length === 0 && <p className="muted">{t("fr.nothing")}</p>}
    </Panel>
  );
}

const ATB = ["before_debit", "before_credit", "adjust_debit", "adjust_credit", "debit", "credit"] as const;

function AdjustedTab({ params }: { params: Record<string, string> }) {
  const { t } = useTranslation();
  const report = useQuery({ queryKey: [...accountantKey, "atb", params], queryFn: () => adjustedTrialBalance(params) });
  const data = report.data;
  return (
    <Panel tab="atb" params={params} error={report.error} note={t("acr.atbNote")}>
      {data && (
        <div className="table-wrap">
          <table aria-label={t("acr.tabs.atb")}>
            <thead>
              <tr>
                <th rowSpan={2}>{t("mj.account")}</th>
                <th className="num" colSpan={2}>
                  {t("acr.unadjusted")}
                </th>
                <th className="num" colSpan={2}>
                  {t("acr.adjustments")}
                </th>
                <th className="num" colSpan={2}>
                  {t("acr.adjusted")}
                </th>
              </tr>
              <tr>
                {ATB.map((k) => (
                  <th key={k} className="num">
                    {k.endsWith("debit") ? t("mj.debit") : t("mj.credit")}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <tr key={r.account.id}>
                  <td>
                    <span className="mono">{r.account.number}</span> {r.account.name}
                  </td>
                  {ATB.map((k) => (
                    <td key={k} className="num">
                      {show(r[k])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr>
                <th>{t("vouchers.total")}</th>
                {ATB.map((k) => (
                  <th key={k} className="num">
                    {formatDecimal(data.totals[k])}
                  </th>
                ))}
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </Panel>
  );
}

function ClosedTab({ params }: { params: Record<string, string> }) {
  const { t } = useTranslation();
  const report = useQuery({ queryKey: [...accountantKey, "closed", params], queryFn: () => closedMonthExceptions(params) });
  const data = report.data;
  return (
    <Panel tab="closed" params={params} error={report.error} note={t("acr.closedNote")}>
      {data && data.rows.length === 0 && <p role="status">{t("acr.noneFound")}</p>}
      {data && data.rows.length > 0 && (
        <div className="table-wrap">
          <table aria-label={t("acr.tabs.closed")}>
            <thead>
              <tr>
                <th>{t("fr.entry")}</th>
                <th>{t("acr.dated")}</th>
                <th>{t("mj.narration")}</th>
                <th>{t("acr.postedBy")}</th>
                <th>{t("acr.postedAt")}</th>
                <th>{t("acr.firstClosed")}</th>
                <th className="num">{t("fr.amount")}</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <tr key={r.entry.id}>
                  <td>{entryLink(r.entry)}</td>
                  <td>{r.entry_date}</td>
                  <td>{r.narration}</td>
                  <td>{r.posted_by}</td>
                  <td>{stamp(r.posted_at)}</td>
                  <td>{stamp(r.first_closed)}</td>
                  <td className="num">{formatDecimal(r.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function VoidedTab({ params }: { params: Record<string, string> }) {
  const { t } = useTranslation();
  const report = useQuery({ queryKey: [...accountantKey, "voided", params], queryFn: () => voidedDeleted(params) });
  const data = report.data;
  return (
    <Panel tab="voided" params={params} error={report.error} note={t("acr.voidedNote")}>
      {data && data.rows.length === 0 && <p role="status">{t("acr.noneFound")}</p>}
      {data && data.rows.length > 0 && (
        <div className="table-wrap">
          <table aria-label={t("acr.tabs.voided")}>
            <thead>
              <tr>
                <th>{t("acr.when")}</th>
                <th>{t("acr.what")}</th>
                <th>{t("acr.document")}</th>
                <th>{t("acr.by")}</th>
                <th>{t("acr.reason")}</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r, i) => (
                <tr key={`${r.when}-${i}`}>
                  <td>{stamp(r.when)}</td>
                  <td>{r.what}</td>
                  <td>{r.document}</td>
                  <td>{r.by}</td>
                  <td>{r.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function VatTab({ params }: { params: Record<string, string> }) {
  const { t } = useTranslation();
  const report = useQuery({ queryKey: [...accountantKey, "vat", params], queryFn: () => vatExceptions(params) });
  const data = report.data;
  return (
    <Panel tab="vat" params={params} error={report.error} note={t("acr.vatNote")}>
      {data && data.rows.length === 0 && <p role="status">{t("acr.noneFound")}</p>}
      {data && data.rows.length > 0 && (
        <div className="table-wrap">
          <table aria-label={t("acr.tabs.vat")}>
            <thead>
              <tr>
                <th>{t("vouchers.date")}</th>
                <th>{t("acr.document")}</th>
                <th>{t("acr.party")}</th>
                <th>{t("acr.problem")}</th>
                <th className="num">{t("fr.amount")}</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r, i) => (
                <tr key={`${r.document}-${i}`}>
                  <td>{r.date}</td>
                  <td className="mono">{r.document}</td>
                  <td>{r.party}</td>
                  <td>{r.problem}</td>
                  <td className="num">{formatDecimal(r.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function ExchangeTab({ params }: { params: Record<string, string> }) {
  const { t } = useTranslation();
  const report = useQuery({ queryKey: [...accountantKey, "fx", params], queryFn: () => exchangeGains(params) });
  const data = report.data;
  return (
    <Panel tab="fx" params={params} error={report.error} note={t("acr.fxNote")}>
      {data && (
        <div className="table-wrap">
          <table aria-label={t("acr.tabs.fx")}>
            <thead>
              <tr>
                <th>{t("vouchers.date")}</th>
                <th>{t("fr.entry")}</th>
                <th>{t("mj.narration")}</th>
                <th>{t("acr.party")}</th>
                <th>{t("vouchers.division")}</th>
                <th className="num">{t("acr.gain")}</th>
              </tr>
            </thead>
            {data.sections.map((s) => (
              <tbody key={s.key}>
                <tr>
                  <th colSpan={6}>{t(`acr.${s.key}`)}</th>
                </tr>
                {s.rows.map((r, i) => (
                  <tr key={`${r.entry.id}-${i}`}>
                    <td>{r.date}</td>
                    <td>{entryLink(r.entry)}</td>
                    <td>{r.narration}</td>
                    <td>{r.party}</td>
                    <td>{r.division}</td>
                    <td className="num">{formatDecimal(r.amount)}</td>
                  </tr>
                ))}
                <tr>
                  <th colSpan={5}>{t(`acr.${s.key}Total`)}</th>
                  <th className="num">{formatDecimal(s.total)}</th>
                </tr>
              </tbody>
            ))}
            <tfoot>
              <tr>
                <th colSpan={5}>{t("acr.netGain")}</th>
                <th className="num">{formatDecimal(data.total)}</th>
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </Panel>
  );
}

const ASSET_KEYS = ["cost_start", "additions", "disposals", "cost_end", "dep_start", "charge", "dep_disposed", "dep_end", "book_end"];

/** Fixed asset balances for the period (owner, 25 Dec 2026, from SAP's AR01): per asset, then
 * a total per class and for all. */
function AssetBalancesTab({ params }: { params: Record<string, string> }) {
  const { t } = useTranslation();
  return (
    <SimpleReport
      path={PATHS.fa}
      params={params}
      label={t("acr.tabs.fa")}
      note={t("acr.faNote")}
      columns={[
        { key: "class", label: t("acr.fa.class") },
        { key: "code", label: t("acr.fa.asset") },
        { key: "name", label: t("acr.fa.name") },
        { key: "division", label: t("vouchers.division") },
        ...ASSET_KEYS.map((key) => ({ key, label: t(`acr.fa.${key}`), kind: "money" as const })),
      ]}
      rowsOf={(data) => {
        const d = data as { rows: Row[]; classes: Row[]; totals: Row };
        if (d.rows.length === 0) return [];
        return [
          ...d.rows,
          ...d.classes.map((c) => ({ ...c, class: t("acr.fa.totalOf", { name: c.class }) })),
          { ...d.totals, class: t("acr.fa.total") },
        ];
      }}
    />
  );
}
