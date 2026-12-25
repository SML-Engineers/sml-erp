import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { apiGet, ApiError } from "../api/client";
import { formatDecimal } from "../lib/decimal";
import ExportLinks from "./ExportLinks";

export type Cell = string | number | null | undefined;
export type Row = Record<string, unknown>;

export interface ReportColumn {
  key: string;
  label: string;
  kind?: "text" | "money" | "number" | "date";
  /** Draws the cell, e.g. as a link. */
  cell?: (row: Row) => ReactNode;
}

const query = (params: Record<string, string>) => {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) q.set(key, value);
  const text = q.toString();
  return text ? `?${text}` : "";
};

function show(value: unknown, kind: ReportColumn["kind"]): ReactNode {
  if (value === null || value === undefined || value === "") return "";
  if (kind === "money") return formatDecimal(String(value));
  return String(value);
}

/** A read-only report from one API path (owner, 25 Dec 2026): its rows in a table with Excel
 * and PDF links for the same filters, "nothing found" when empty, and an optional chart or
 * line above the table, given the reply. */
export default function SimpleReport({
  path,
  params,
  label,
  columns: given,
  note,
  above,
  rowsOf = (data) => (data as { rows: Row[] }).rows,
  columnsOf,
}: {
  path: string;
  params: Record<string, string>;
  label: string;
  columns: ReportColumn[];
  /** Columns that depend on the reply (e.g. one per month found), added after `columns`. */
  columnsOf?: (data: unknown) => ReportColumn[];
  note?: string;
  above?: (data: unknown) => ReactNode;
  rowsOf?: (data: unknown) => Row[];
}) {
  const { t } = useTranslation();
  const report = useQuery({ queryKey: ["simple-report", path, params], queryFn: () => apiGet<unknown>(`${path}${query(params)}`) });
  const rows = report.data ? rowsOf(report.data) : [];
  const columns = report.data && columnsOf ? [...given, ...columnsOf(report.data)] : given;
  return (
    <section className="panel" aria-label={label}>
      <ExportLinks path={path} params={params} label={label} />
      {report.error ? (
        <p className="form-error" role="alert">
          {report.error instanceof ApiError && report.error.detail ? report.error.detail : t("common.error")}
        </p>
      ) : null}
      {report.data !== undefined && above?.(report.data)}
      {report.data !== undefined && rows.length === 0 && <p role="status">{t("acr.noneFound")}</p>}
      {rows.length > 0 && (
        <div className="table-wrap">
          <table aria-label={label}>
            <thead>
              <tr>
                {columns.map((c) => (
                  <th key={c.key} className={c.kind === "money" || c.kind === "number" ? "num" : undefined}>
                    {c.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>
                  {columns.map((c) => (
                    <td key={c.key} className={c.kind === "money" || c.kind === "number" ? "num" : undefined}>
                      {c.cell ? c.cell(r) : show(r[c.key], c.kind)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {note && <p className="muted">{note}</p>}
    </section>
  );
}
