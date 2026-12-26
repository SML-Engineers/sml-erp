import type { TaxRow } from "../components/TaxTotals";
import type { TFunction } from "i18next";

import { cancelledStatus } from "../lib/cancelled";
import { approvalStatus, type StatusPeople } from "../lib/docStatus";
import { apiGet, apiSend } from "./client";

export type SalesOrderStatus = "draft" | "awaiting_approval" | "open" | "partly_delivered" | "delivered" | "completed" | "cancelled";
export const SALES_ORDER_STATUSES: SalesOrderStatus[] = ["draft", "awaiting_approval", "open", "partly_delivered", "delivered", "completed", "cancelled"];
export type SalesOrderSource = "quotation" | "proforma" | "direct";

export interface SalesOrderSummary {
  id: number;
  number: string;
  order_date: string;
  status: SalesOrderStatus;
  source: SalesOrderSource;
  division: string;
  customer: { id: number; code: string; name: string };
  customer_po: string;
  currency: string;
  /** Decimals as text, e.g. "23500.00". */
  total_amount: string;
  total_lkr: string;
  /** The first delivery date of an open order. */
  next_delivery: string | null;
  /** The next delivery is late, or due today (Sri Lanka date, worked out by the server). */
  next_delivery_overdue?: boolean;
  next_delivery_today?: boolean;
  created_by: string;
  cancelled_by?: string | null;
  /** Who it waits for and who last acted (clear statuses, owner 16 Nov 2026). */
  people?: StatusPeople | null;
}

export interface Delivery {
  due_date: string;
  quantity: string;
}

export interface SalesOrderLine {
  line_no: number;
  quotation_line: number | null;
  description: string;
  drawing_no: string;
  drawing_rev?: string;
  quantity: string;
  unit: string;
  unit_price: string;
  tax_code: string | null;
  is_tooling: boolean;
  amount: string;
  discount: string;
  tax_amount: string;
  total: string;
  /** Quantity delivered by issued delivery notes (P2-04). */
  delivered?: string;
  schedule: Delivery[];
  /** The production orders and jobs making the line, with their good pieces so far (retest round 3). */
  production?: LineProduction[];
  /** A set (owner, 25 Dec 2026): each part, delivered and still to come. */
  set_parts?: OrderSetPart[];
}

export interface OrderSetPart {
  id: number;
  description: string;
  drawing_no: string;
  qty_per_set: string;
  unit: string;
  ordered: string;
  delivered: string;
  to_deliver: string;
}

export interface LineProduction {
  kind: "order" | "job";
  id: number;
  number: string;
  status: string;
  status_label: string;
  quantity: string;
  made: string;
  /** The part of a set the job makes, "" otherwise. */
  set_part?: string;
}

export interface SalesOrderDetail extends SalesOrderSummary {
  /** On a repeat order, the earlier quotation it repeats; expired by the order date is flagged. */
  quotation: { id: number; label: string; valid_until?: string; expired?: boolean } | null;
  proforma: { id: number; number: string } | null;
  contact: { id: number; name: string } | null;
  po_date: string | null;
  exchange_rate: string;
  payment_terms: string;
  incoterm: string;
  delivery_address: string;
  notes: string;
  discount_pct: string;
  discount_total: string;
  subtotal: string;
  tax_total: string;
  lines_total: string;
  taxes: TaxRow[];
  before_vat: string;
  /** Owner, 25 Dec 2026: SSCL inside the customer's unit price; by line number, the price the
   * customer reads. */
  sscl_in_price?: boolean;
  customer_prices?: Record<string, string>;
  cancel_reason: string;
  /** Who cancelled it and when (owner, 16 Nov 2026). */
  cancelled_by?: string | null;
  cancelled_at?: string | null;
  confirmed_at: string | null;
  lines: SalesOrderLine[];
  quotation_lines: { id: number; line_no: number; description: string; quantity: string }[];
  can_edit: boolean;
  can_approve: boolean;
  can_complete: boolean;
  can_cancel: boolean;
  /** The approval history, with the completion and the cancellation (testing T16). */
  approval: {
    status: string | null;
    history: { action: string; action_label: string; by: string; at: string; reason: string }[];
  } | null;
  advances: { id: number; number: string; status: string; amount: string }[];
  /** Proformas for the whole order (owner, 26 Dec 2026). */
  proformas: { id: number; number: string; status: "draft" | "issued" | "cancelled" }[];
  can_make_proforma: boolean;
  /** Its delivery notes (P2-04). */
  deliveries?: { id: number; number: string; delivery_date: string; status: string; status_label: string }[];
  can_deliver?: boolean;
  /** Its tax invoices (P2-05). */
  invoices?: { id: number; number: string; status: string; invoice_date: string; total_amount: string }[];
  can_invoice?: boolean;
}

export interface SalesOrderLineInput {
  quantity: string;
  quotation_line?: number | null;
  description?: string;
  unit_price?: string;
  unit?: string;
  drawing_no?: string;
  drawing_rev?: string;
  tax_code?: string | null;
  schedule: Delivery[];
}

export interface SalesOrderInput {
  customer_po: string;
  po_date: string | null;
  payment_terms: string;
  incoterm: string;
  delivery_address: string;
  notes: string;
  discount_pct?: string;
  sscl_in_price?: boolean;
  /** Repeat orders only: the earlier quotation it repeats, or null for none. */
  linked_quotation?: number | null;
  lines: SalesOrderLineInput[];
}

export interface DirectOrderInput extends Partial<SalesOrderInput> {
  customer: number;
  division: string;
  lines: SalesOrderLineInput[];
}

export const salesOrdersKey = ["sales-orders"];

export function listSalesOrders(filters: { status?: string; waiting?: string } = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value);
  const query = params.toString();
  return apiGet<SalesOrderSummary[]>(`/sales-orders/${query ? `?${query}` : ""}`);
}
export const getSalesOrder = (id: number) => apiGet<SalesOrderDetail>(`/sales-orders/${id}/`);
export const orderFromQuotation = (quotation: number, again = false) =>
  apiSend<SalesOrderDetail>("POST", "/sales-orders/", { quotation, again });
export const orderFromProforma = (proforma: number, again = false) =>
  apiSend<SalesOrderDetail>("POST", "/sales-orders/", { proforma, again });
export const createDirectOrder = (input: DirectOrderInput) => apiSend<SalesOrderDetail>("POST", "/sales-orders/", input);
export const updateSalesOrder = (id: number, input: SalesOrderInput) => apiSend<SalesOrderDetail>("PUT", `/sales-orders/${id}/`, input);
export const confirmSalesOrder = (id: number, comment = "") => apiSend<SalesOrderDetail>("POST", `/sales-orders/${id}/confirm/`, { comment });
export const approveSalesOrder = (id: number, comment = "") => apiSend<SalesOrderDetail>("POST", `/sales-orders/${id}/approve/`, { comment });
export const returnSalesOrder = (id: number, reason: string) => apiSend<SalesOrderDetail>("POST", `/sales-orders/${id}/return/`, { reason });
export const completeSalesOrder = (id: number) => apiSend<SalesOrderDetail>("POST", `/sales-orders/${id}/complete/`, {});
export const cancelSalesOrder = (id: number, reason: string) => apiSend<SalesOrderDetail>("POST", `/sales-orders/${id}/cancel/`, { reason });

/** The clear status of a sales order (owner, 16 Nov 2026): "Draft of Dilini", "Waiting for
 * Ruwan (Director)", "Returned by Ruwan", "Cancelled by Dilini", or its own label. */
export function salesOrderStatus(
  t: TFunction,
  o: Pick<SalesOrderSummary, "status" | "created_by" | "cancelled_by" | "people">,
): string {
  if (o.status === "cancelled") return cancelledStatus(t, o.cancelled_by, t("salesOrders.statuses.cancelled"));
  // Only draft, returned and waiting are worded from the approval; an approved repeat order
  // is simply open, like any other.
  return approvalStatus(t, o, "-") ?? t(`salesOrders.statuses.${o.status}`);
}
