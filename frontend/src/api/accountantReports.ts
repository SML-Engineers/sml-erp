import { apiGet, apiSend } from "./client";

/** Accountant reports and report packs (owner, 25 Dec 2026, from the QuickBooks lists).
 * All decimals are text. */

const query = (params: Record<string, string>) => {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) q.set(key, value);
  const text = q.toString();
  return text ? `?${text}` : "";
};

type Ref = { id: number; number: string; name: string };
type Money = string;

export interface PnlColumns {
  from: string;
  to: string;
  how: "month" | "quarter" | "division" | "compare";
  columns: { key: string; label: string; from: string; to: string }[];
  /** Per column key: the amount, `<key>_pct` (% of income) and, for compare, `<key>_change`. */
  rows: ({ kind: "account" | "subtotal" | "total"; label: string; type: string; account?: Ref } & Record<string, unknown>)[];
}

export interface EquityChanges {
  from: string;
  to: string;
  profit: Money;
  rows: { label: string; kind?: string; account: Ref | null; opening: Money; profit: Money; other: Money; closing: Money }[];
}

export interface LedgerSummary {
  from: string;
  to: string;
  rows: { account: Ref & { account_type_label: string }; opening: Money; debit: Money; credit: Money; closing: Money }[];
  totals: { debit: Money; credit: Money };
}

type AtbKeys = "before_debit" | "before_credit" | "adjust_debit" | "adjust_credit" | "debit" | "credit";
export interface AdjustedTrialBalance {
  from: string;
  to: string;
  rows: ({ account: Ref } & Record<AtbKeys, Money>)[];
  totals: Record<AtbKeys, Money>;
}

export interface ClosedMonthRow {
  entry: { id: number; number: string };
  entry_date: string;
  narration: string;
  source_type: string;
  posted_by: string;
  posted_at: string;
  first_closed: string;
  amount: Money;
}

export interface VoidedRow {
  when: string;
  what: string;
  document: string;
  kind: string;
  by: string;
  reason: string;
}

export interface VatExceptionRow {
  date: string;
  document: string;
  party: string;
  problem: string;
  amount: Money;
}

export interface ExchangeRow {
  date: string;
  entry: { id: number; number: string };
  narration: string;
  party: string;
  division: string;
  amount: Money;
}

export interface ExchangeGains {
  from: string;
  to: string;
  sections: { key: "realised" | "unrealised"; title: string; rows: ExchangeRow[]; total: Money }[];
  total: Money;
}

export const accountantKey = ["accountant-reports"] as const;
const get = <T>(path: string) => (p: Record<string, string>) => apiGet<T>(`${path}${query(p)}`);
export const PATHS = {
  cols: "/reports/profit-and-loss/columns/",
  eq: "/reports/equity-changes/",
  ls: "/reports/ledger-summary/",
  atb: "/reports/adjusted-trial-balance/",
  closed: "/reports/closed-month-exceptions/",
  voided: "/reports/voided-deleted/",
  vat: "/reports/vat-exceptions/",
  fx: "/reports/exchange-gains/",
  fa: "/fixed-assets/balances/",
} as const;
export const pnlColumns = get<PnlColumns>(PATHS.cols);
export const equityChanges = get<EquityChanges>(PATHS.eq);
export const ledgerSummary = get<LedgerSummary>(PATHS.ls);
export const adjustedTrialBalance = get<AdjustedTrialBalance>(PATHS.atb);
export const closedMonthExceptions = get<{ from: string; to: string; rows: ClosedMonthRow[] }>(PATHS.closed);
export const voidedDeleted = get<{ from: string; to: string; rows: VoidedRow[] }>(PATHS.voided);
export const vatExceptions = get<{ from: string; to: string; rows: VatExceptionRow[] }>(PATHS.vat);
export const exchangeGains = get<ExchangeGains>(PATHS.fx);

// --- Report packs ----------------------------------------------------------------------------

export interface PackItem {
  report: string;
  options: Record<string, string>;
}

export interface ReportPack {
  id: number;
  name: string;
  items: PackItem[];
  item_labels: string[];
  period: string;
  format: "xlsx" | "pdf";
  note: string;
  frequency: "daily" | "weekly" | "monthly";
  weekday: number | null;
  day_of_month: number | null;
  recipients: number[];
  recipient_names: string[];
  is_active: boolean;
  description: string;
  last_sent_on: string | null;
  last_result: string;
}

export interface PackInput {
  name: string;
  items: PackItem[];
  period: string;
  format: "xlsx" | "pdf";
  note: string;
  frequency: string;
  weekday: number | null;
  day_of_month: number | null;
  recipients: number[];
  is_active: boolean;
}

export interface PackPage {
  packs: ReportPack[];
  reports: { key: string; label: string; options: Record<string, string[]> }[];
  periods: { key: string; label: string }[];
  people: { id: number; name: string }[];
  /** False while the ERP's report mailbox is not set up: nothing is emailed until it is. */
  mailbox_ready?: boolean;
}

export const packsKey = ["report-packs"] as const;
export const listPacks = () => apiGet<PackPage>("/report-packs/");
export const savePack = (id: number | null, input: PackInput) =>
  id ? apiSend<ReportPack>("PUT", `/report-packs/${id}/`, input) : apiSend<ReportPack>("POST", "/report-packs/", input);
export const deletePack = (id: number) => apiSend<null>("DELETE", `/report-packs/${id}/`);
