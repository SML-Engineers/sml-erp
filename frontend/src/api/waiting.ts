import { apiGet } from "./client";

/** What waits for this person's approval, by kind of document (owner, 12 Nov 2026). */
export interface WaitingKind {
  document_type: string;
  label: string;
  count: number;
}

export const waitingKey = ["approvals-waiting"] as const;

export function getWaiting() {
  return apiGet<WaitingKind[]>("/approvals/waiting/");
}

/** One document waiting for this person's approval (round 8: all of them on one page). */
export interface WaitingItem {
  document_type: string;
  document_id: number;
  label: string;
  title: string;
  link: string;
  amount: string | null;
  division: string | null;
  created_by: string;
  level: number | null;
  waiting_since: string | null;
}

export const waitingItemsKey = ["approvals-waiting", "items"] as const;

export function getWaitingItems() {
  return apiGet<{ items: WaitingItem[]; access: number }>("/approvals/waiting/items/");
}

/** Where one document is approved: its own page when known, else its kind's page. */
export function waitingLink(item: WaitingItem): string {
  return item.link || WAITING_PAGES[item.document_type] || "/";
}

/** The page where each kind of document is approved. */
export const WAITING_PAGES: Record<string, string> = {
  voucher: "/vouchers/review",
  access: "/admin/access-to-confirm",
  voucher_cancellation: "/vouchers/cancellations",
  quotation: "/quotations",
  customer_advance: "/advances",
  sales_order: "/sales-orders",
  purchase_order: "/purchase-orders",
  purchase_request: "/purchase-requests",
  goods_receipt: "/goods-receipts",
  goods_receipt_reversal: "/goods-receipts",
  quality_deviation: "/inspections",
  invoice_exception: "/supplier-invoices",
  supplier_return: "/supplier-returns",
  manual_journal: "/journals/manual",
  opening_stock: "/opening-stock",
  stock_adjustment: "/stores-work",
  credit_note: "/credit-notes",
  payment_cancellation: "/payments",
  budget: "/budgets",
  opening_balances: "/migration",
  customer_receipt: "/receipts",
  pay_change: "/employees",
  payroll: "/payroll",
  staff_credit: "/advances-loans",
  gratuity_setting: "/gratuity",
  routing: "/routings",
  bom: "/boms",
  job_excess: "/job-orders",
  job_deviation: "/job-orders",
  shift_report: "/shift-report",
  shift_correction: "/shift-report",
  asset_terms: "/fixed-assets",
  asset_class_rate: "/fixed-assets",
  payroll_opening: "/payroll-takeover",
};
