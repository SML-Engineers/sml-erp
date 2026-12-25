import { apiGet } from "./client";

/** The company snapshot (owner, 25 Dec 2026): a tab for each part of the business. Money comes
 * as decimal text; a figure of null means "nothing to show" (a month still to come). */

export type SnapshotTab = "money" | "customers" | "suppliers" | "sales" | "purchasing" | "production" | "people";

export interface SnapshotOverview {
  today: string;
  tabs: SnapshotTab[];
  company: boolean;
  divisions: { code: string; name: string }[];
}

export interface MoneyMonth {
  month: string;
  from?: string;
  to?: string;
  income: string | null;
  costs: string | null;
  profit?: string;
}

export interface MoneyYear {
  label: string;
  from: string;
  to: string;
  same_to: string;
  current: boolean;
  income: string;
  costs: string;
  profit: string;
  income_same_period: string;
  costs_same_period: string;
  profit_same_period: string;
}

export interface MoneyTab {
  today: string;
  division: string | null;
  year: { label: string; from: string; to: string };
  headline: {
    profit_month: string;
    month_from: string;
    income_year: string;
    costs_year: string;
    profit_year: string;
    profit_same_period_last_year: string;
    income_same_period_last_year: string;
    income_change_pct: string | null;
    margin_pct: string | null;
  };
  trend: { label: string; last_year: boolean; months: MoneyMonth[] };
  years: MoneyYear[];
  cost_groups: { from: string; to: string; total: string; groups: { account_id: number | null; name: string; amount: string }[] };
  balances: { kind: string; label: string; amount: string; account_id: number | null }[];
}

export interface CustomersTab {
  today: string;
  division: string | null;
  headline: {
    open_lkr: string;
    overdue_lkr: string;
    overdue_count: number;
    customers_owing: number;
    average_days: string | null;
    average_late: string | null;
    paid_lkr: string;
  };
  owing: {
    customer_id: number;
    code: string;
    customer: string;
    open_lkr: string;
    overdue_lkr: string;
    invoices: number;
    oldest_due: string;
    days_overdue: number;
  }[];
  aging: Record<"current" | "d30" | "d60" | "d90" | "over90", string>;
  invoices: { from: string; to: string; count: number; billed_lkr: string; paid_lkr: string; unpaid_lkr: string };
  to_act: { label: string; count: number; amount: string | null; link: string }[];
  recent_receipts: { id: number; number: string; customer: string; date: string; method: string; amount_lkr: string; status: string }[] | null;
  top: {
    from: string;
    to: string;
    total: string;
    rows: { customer_id: number; code: string; customer: string; sales_lkr: string; same_period_last_year: string }[];
  };
}

export interface CustomerTab {
  today: string;
  customer: {
    id: number;
    code: string;
    name: string;
    phone: string;
    email: string;
    terms_days: number;
    credit_limit: string | null;
    active: boolean;
  };
  since: string | null;
  open_lkr: string;
  overdue_lkr: string;
  advances_lkr: string;
  headroom_lkr: string | null;
  days_to_pay: { average_days: string | null; average_late: string | null; paid_lkr: string };
  sales: {
    year_label: string;
    this_year: string;
    same_period_last_year: string;
    months: { month: string; this_year: string | null; last_year: string }[];
    years: { label: string; sales_lkr: string; current: boolean }[];
  };
  recent_invoices: { id: number; number: string; date: string; due_date: string; total_lkr: string; open_lkr: string; overdue: boolean }[];
  recent_receipts: { id: number; number: string; date: string; reference: string; amount_lkr: string; status: string }[] | null;
  best_products: { product: string; description: string; unit: string; quantity: string; amount: string }[];
  open_orders: { count: number; total_lkr: string; rows: { id: number; number: string; date: string; value_lkr: string }[] };
}

export interface SuppliersTab {
  today: string;
  division: string | null;
  headline: { open: string; overdue: string; due_soon: string; due_soon_days: number; suppliers: number };
  aging: Record<"current" | "d30" | "d60" | "d90" | "over90", string>;
  owe_most: { supplier_id: number; code: string; supplier: string; open: string; overdue: string }[];
  due_soon: { supplier: string; document: string; reference: string; due_date: string; days_overdue: number; open: string; link: string }[];
  vouchers: { status: string; label: string; count: number; amount: string }[];
  recent_payments: { id: number; number: string; date: string; payee: string; voucher_id: number; method: string; amount: string }[] | null;
}

export interface SalesTab {
  today: string;
  division: string | null;
  year_label: string;
  headline: {
    invoiced_year: string;
    invoiced_same_period_last_year: string;
    live_quotations: { count: number; total: string };
    open_orders: { count: number; total: string };
    won: number;
    lost: number;
    win_rate: string | null;
    value_win_rate: string | null;
    won_lkr: string;
    late_deliveries: number;
    due_this_week: number;
  };
  months: { month: string; this_year: string | null; last_year: string }[];
  late_deliveries: { id: number; due_date: string; number: string; customer: string; item: string; quantity: string; value_lkr: string }[];
  best_products: { product: string; description: string; amount: string }[];
}

export interface PurchasingTab {
  today: string;
  division: string | null;
  headline: {
    open_orders: number;
    overdue: number;
    waiting_for_me: number;
    qc_waiting: number;
    grni: { count: number; total: string };
    held_invoices: number | null;
    stock_value: string;
  };
  late_orders: { id: number; label: string; supplier: string; delivery_date: string | null; days_late: number | null; received_pct: number; outstanding_lkr: string }[];
  stock_by_kind: { category: string; label: string; value: string }[];
  low_stock: { item: string; store: string; unit: string; on_hand: string; coming: string; level: string }[];
  low_stock_count: number;
}

export interface ProductionTab {
  today: string;
  division: string | null;
  from: string;
  to: string;
  total: { good: string; rejected: string; reject_pct: string | null; run_h: string; stopped_h: string };
  days: { day: string; good: string; rejected: string; reject_pct: string | null }[];
  oee: { availability: string | null; performance: string | null; quality: string | null; oee: string | null } | null;
  machines: { machine: string; name: string; section: string; availability: string | null; performance: string | null; quality: string | null; oee: string | null }[];
  moulds_due: number;
  waiting: Record<string, number> | null;
}

export interface PeopleTab {
  today: string;
  division: string | null;
  headline: { working: number; joined_12m: number; left_12m: number; on_leave_today: number };
  by_type: { type: string; label: string; count: number }[];
  by_division: { division: string; count: number }[];
  payroll: { month: string; gross: string | null; cost: string | null; net: string | null; people: number }[];
  on_leave: { employee: string; name: string; leave: string; until: string; half_day: boolean }[];
}

const query = (params: Record<string, string>) => {
  const kept = Object.entries(params).filter(([, v]) => v !== "");
  return kept.length ? `?${new URLSearchParams(kept).toString()}` : "";
};

export const snapshotKey = ["snapshot"] as const;

export const snapshotOverview = () => apiGet<SnapshotOverview>("/snapshot/");
export const snapshotTab = <T,>(tab: SnapshotTab | "customer", params: Record<string, string>) =>
  apiGet<T>(`/snapshot/${tab}/${query(params)}`);
export const snapshotCustomers = (text: string) =>
  apiGet<{ id: number; code: string; name: string }[]>(`/snapshot-customers/${query({ q: text })}`);
