import { apiGet } from "./client";
import type { Bucket } from "./receivables";

/** One customer at a glance (owner, 25 Dec 2026). Money as text, in LKR. A part the person
 * may not see is null, not empty. */
export interface GlanceOwed {
  open_lkr: string;
  overdue_lkr: string;
  overdue_count: number;
  oldest_days_overdue: number;
  advances_lkr: string;
  owed_lkr: string;
  credit_limit: string | null;
  headroom_lkr: string | null;
  over_limit: boolean;
  /** As on the company snapshot: weighted by amount, over the last 364 days. */
  days_to_pay: { average_days: string | null; average_late: string | null; paid_lkr: string };
  buckets: { key: Bucket; label: string; amount_lkr: string }[];
  open_invoices: {
    id: number;
    number: string;
    date: string;
    due_date: string;
    division: string;
    total_lkr: string;
    open_lkr: string;
    days_overdue: number;
  }[];
}

export interface GlanceOrders {
  count: number;
  total_lkr: string;
  late_count: number;
  rows: {
    id: number;
    number: string;
    date: string;
    customer_po: string;
    division: string;
    status: string;
    value_lkr: string;
    next_due: string | null;
    late: boolean;
  }[];
  deliveries_due: {
    order_id: number;
    order: string;
    due_date: string;
    item: string;
    quantity: string;
    status: string;
    overdue: boolean;
  }[];
}

export interface GlanceDeliveries {
  not_invoiced_lkr: string;
  not_invoiced_notes: number;
  recent: { id: number; number: string; date: string; order_id: number; order: string; status: string; invoiced: boolean }[];
}

export interface GlanceLastPrice {
  product: string;
  description: string;
  unit: string;
  unit_price: string;
  currency: string;
  quantity: string;
  date: string;
  invoice_id: number;
  invoice: string;
  times: number;
}

export interface CustomerGlance {
  today: string;
  customer: {
    id: number;
    code: string;
    name: string;
    phone: string;
    email: string;
    currency: string;
    terms_days: number;
    credit_limit: string | null;
    active: boolean;
    main_contact: { name: string; phone: string; email: string } | null;
  };
  owed: GlanceOwed | null;
  open_orders: GlanceOrders | null;
  deliveries: GlanceDeliveries | null;
  last_prices: GlanceLastPrice[] | null;
  quotations: { id: number; label: string; date: string; valid_until: string; status: string; value_lkr: string }[] | null;
  recent_invoices:
    | { id: number; number: string; date: string; due_date: string; total_lkr: string; open_lkr: string; overdue: boolean }[]
    | null;
  recent_receipts: { id: number; number: string; date: string; reference: string; amount_lkr: string; status: string }[] | null;
}

export const glanceKey = ["customer-glance"] as const;
export const glancePath = (id: number) => `/customers/${id}/glance`;
export const getCustomerGlance = (id: number) => apiGet<CustomerGlance>(`/customers/${id}/glance/`);
