import { apiGet, apiSend } from "./client";
import type { CatchUpPeriod } from "./catchUp";

/** Past sales invoices (catch-up, P2-30): issued in QuickBooks, typed in with their number and
 * date. All decimals are text, e.g. "139487.43". */
export interface PastSummary {
  id: number;
  number: string;
  status: "draft" | "issued";
  invoice_date: string;
  division: string;
  customer: { id: number; name: string };
  customer_po: string;
  currency: string;
  total_amount: string;
  printed_total: string | null;
  created_by: string;
}

export interface PastLine {
  description: string;
  quantity: string;
  rate: string;
  discount?: string;
  unit?: string;
  product_code?: string;
  tax_code: string | null;
  tooling: boolean;
}

export interface PastDetail extends PastSummary {
  supply_date: string;
  notes: string;
  subtotal: string;
  discount_total: string;
  tax_total: string;
  total_lkr: string;
  lines: (PastLine & { line_no: number; amount: string; tax_amount: string })[];
  taxes: { label: string; rate: string; amount: string }[];
  form_warning: string;
  journal_entry: { id: number; number: string } | null;
  issued_by: string | null;
  issued_at: string | null;
  can_edit: boolean;
  can_record: boolean;
}

export interface MonthNumbers {
  division: string;
  month: string;
  count: number;
  total: string;
  first: number | null;
  last: number | null;
  missing: string[];
  missing_count: number;
  other: string[];
}

export interface PastList {
  period: CatchUpPeriod | null;
  can_enter: boolean;
  can_record: boolean;
  invoices: PastSummary[];
  numbering: MonthNumbers[];
}

export interface PastChange {
  division: string;
  customer: number;
  number: string;
  invoice_date: string;
  customer_po: string;
  printed_total: string;
  lines: PastLine[];
}

export const pastKey = ["past-invoices"];

export function listPast(month: string) {
  return apiGet<PastList>(`/past-invoices/${month ? `?month=${month}` : ""}`);
}
export const getPast = (id: number) => apiGet<PastDetail>(`/past-invoices/${id}/`);
export const createPast = (change: PastChange) => apiSend<PastDetail>("POST", "/past-invoices/", change);
export const updatePast = (id: number, change: PastChange) => apiSend<PastDetail>("PUT", `/past-invoices/${id}/`, change);
export const deletePast = (id: number) => apiSend<void>("DELETE", `/past-invoices/${id}/`);
export const recordPast = (id: number, formConfirmed: boolean) =>
  apiSend<PastDetail>("POST", `/past-invoices/${id}/record/`, { form_confirmed: formConfirmed });
