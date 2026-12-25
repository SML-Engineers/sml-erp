import { apiGet } from "./client";

/** The shared stock figures of one item in one division (quantities as decimal strings). */
export interface AvailabilityFigures {
  in_stock: string;
  waiting_qc: string;
  rejected: string;
  on_order: string;
  requested: string;
  being_made: string;
  coming: string;
  for_production: string;
  for_sales: string;
  promised: string;
  free_now: string;
  free: string;
}

export interface AvailabilityItem {
  id: number;
  code: string;
  name: string;
  unit: string;
  category: string;
}

export interface AvailabilityRow extends AvailabilityFigures {
  item: AvailabilityItem;
  division: string;
}

export type EventKind = "stock" | "purchase_order" | "request" | "production" | "job" | "for_production" | "for_job" | "sales";

export interface AvailabilityEvent {
  date: string | null;
  kind: EventKind;
  quantity: string;
  document: string;
  link: string;
  note: string;
  balance: string;
}

export interface AvailabilityDetail {
  item: AvailabilityItem;
  division: string;
  today: string;
  figures: AvailabilityFigures;
  events: AvailabilityEvent[];
  promise: { quantity: string; possible: boolean; date: string | null } | null;
}

export const availabilityKey = ["stock-availability"];

function query(filters: Record<string, string>) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value);
  const text = params.toString();
  return text ? `?${text}` : "";
}

export const listAvailability = (filters: { short?: string; category?: string }) =>
  apiGet<{ rows: AvailabilityRow[] }>(`/stock-availability/${query(filters)}`);

export const getAvailability = (item: number | string, division: string, quantity = "") =>
  apiGet<AvailabilityDetail>(`/stock-availability/${item}/${division}/${query({ quantity })}`);
