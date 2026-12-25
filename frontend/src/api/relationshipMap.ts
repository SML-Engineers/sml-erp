import { apiGet } from "./client";

/** The documents a relationship map can start from (backend apps/core/relationship_map.py). */
export type MapKind =
  | "quotation"
  | "proforma"
  | "sales_order"
  | "customer_advance"
  | "delivery_note"
  | "tax_invoice"
  | "credit_note"
  | "customer_receipt"
  | "production_order"
  | "job_order"
  | "purchase_request"
  | "purchase_order"
  | "goods_receipt"
  | "inspection"
  | "supplier_invoice"
  | "supplier_return"
  | "voucher"
  | "supplier_payment";

export type MapView = "tree" | "posting" | "items";
export const MAP_VIEWS: MapView[] = ["tree", "posting", "items"];
/** "money": customer advances, in a row of their own under the sales documents. */
export type MapLane = "sales" | "money" | "production" | "purchasing";

export interface MapNode {
  /** "kind:pk", e.g. "tax_invoice:12". */
  id: string;
  /** A document kind, or "journal_entry", "item" and "part" in the other views. */
  kind: MapKind | "journal_entry" | "item" | "part";
  kind_label: string;
  pk: number | null;
  lane: MapLane;
  /** The column, left to right. */
  stage: number;
  /** The document the map was opened from. */
  start: boolean;
  number: string;
  date: string | null;
  /** Decimal as text; null where the document carries no money. */
  amount: string | null;
  currency: string;
  status: string;
  status_label: string;
  party: string;
  detail: string;
  quantity?: string;
  /** The page that opens it; "" when the user cannot open that page. */
  url: string;
}

export interface MapEdge {
  from: string;
  to: string;
  /** flow: the paper trail; cost: charged to a job; revision; through: via documents the user cannot open. */
  kind: "flow" | "cost" | "revision" | "through";
}

export interface RelationshipMap {
  view: MapView;
  start: string;
  title: string;
  nodes: MapNode[];
  edges: MapEdge[];
  /** How many linked documents were left out because the user cannot open them. */
  hidden: number;
  /** The map stopped at its size limit. */
  cut: boolean;
  /** Posting details: the user cannot open the journal. */
  journal_closed?: boolean;
}

export const mapKey = ["relationship-map"] as const;

export const getRelationshipMap = (kind: string, id: number, view: MapView) =>
  apiGet<RelationshipMap>(`/relationship-map/${encodeURIComponent(kind)}/${id}/?view=${view}`);

export const mapPath = (kind: MapKind, id: number) => `/relationship-map/${kind}/${id}`;
