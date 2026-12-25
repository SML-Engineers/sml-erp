import { apiGet } from "./client";

export interface StockRow {
  item: { id: number; code: string; name: string; unit: string };
  store: { id: number; code: string; kind: "main" | "quarantine" | "rejected"; division: string };
  lot_no: string | null;
  /** Retest round 4: why the lot was accepted under deviation, or "". */
  deviation?: string;
  /** Decimals as text. */
  quantity: string;
  /** Null for people who may not see costs (owner, 12 Nov 2026). */
  value: string | null;
  average_cost: string | null;
}

export interface Movement {
  id: number;
  date: string;
  kind: string;
  /** The movement's name from the server, used when the page has no wording for it (T33). */
  kind_label?: string;
  item: { id: number; code: string; unit: string };
  store: string;
  lot_no: string;
  quantity: string;
  value: string | null;
  grn: { id: number; number: string } | null;
  opening?: { id: number; number: string } | null;
  /** The stores issue or return, and where it went. */
  issue?: { number: string; to: string } | null;
  adjustment?: string | null;
  journal: string | null;
  by: string;
}

export const stockKey = ["stock"];

function query(filters: Record<string, string>) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value);
  const text = params.toString();
  return text ? `?${text}` : "";
}

export const getStock = (filters: { division?: string; lots?: string; as_at?: string }) =>
  apiGet<{ sees_values: boolean; total_value: string | null; rows: StockRow[] }>(`/stock/${query(filters)}`);
export const listMovements = (filters: { item?: string; lot?: string; division?: string }) =>
  apiGet<Movement[]>(`/stock/movements/${query(filters)}`);
