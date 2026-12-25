import type { TaxRow } from "../components/TaxTotals";
import type { LastPaid } from "./costing";
import type { TFunction } from "i18next";

import type { StatusPeople } from "../lib/docStatus";
import { approvalStatus } from "../lib/docStatus";
import { API_BASE, apiGet, apiSend, apiUpload } from "./client";

import type { SalesOrderStatus } from "./salesOrders";

export type QuotationStatus = "draft" | "awaiting_approval" | "approved" | "sent" | "accepted" | "lost" | "expired" | "revised";

export interface QuotationSummary {
  id: number;
  number: string;
  revision: number;
  status: QuotationStatus;
  quote_date: string;
  valid_until: string;
  division: string;
  customer: { id: number; code: string; name: string };
  enquiry_ref: string;
  currency: string;
  /** Decimals as text, e.g. "48380.00". */
  total_amount: string;
  total_lkr: string;
  created_by: string;
  /** Who it waits for and who last acted (clear statuses, owner 16 Nov 2026). */
  people?: StatusPeople | null;
}

export interface QtyBreak {
  quantity: string;
  unit_price: string;
}

export interface QuotationLine {
  id: number;
  line_no: number;
  description: string;
  drawing_no: string;
  drawing_rev: string;
  quantity: string;
  unit: string;
  min_order_qty: string | null;
  unit_price: string;
  /** The mould or other tooling, charged once. */
  is_tooling: boolean;
  /** A set of parts (owner, 25 Dec 2026): one price; its parts follow it. */
  is_set?: boolean;
  /** For a part of a set: the set's line number, and how many go in one set. */
  set_line_no?: number | null;
  qty_per_set?: string | null;
  tax_code: string | null;
  amount: string;
  discount: string;
  tax_amount: string;
  total: string;
  breaks: QtyBreak[];
}

export interface QuotationImage {
  id: number;
  file_name: string;
  content_type: string;
  size: number;
  uploaded_at: string;
}

export interface QuotationFile {
  id: number;
  line_no: number | null;
  file_name: string;
  content_type: string;
  size: number;
  uploaded_at: string;
  /** A supplier's quotation for the raw material: internal, never emailed (25 Dec 2026). */
  is_supplier_quote?: boolean;
}

export interface QuotationDetail extends QuotationSummary {
  contact: { id: number; name: string; email: string } | null;
  exchange_rate: string;
  rate_date: string | null;
  payment_terms: string;
  delivery_lead_time: string;
  incoterm: string;
  notes: string;
  /** A % off every line before taxes (P15-07b); the subtotal is after it. */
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
  created_by_id: number;
  created_at: string;
  lines: QuotationLine[];
  files: QuotationFile[];
  /** Product pictures for the customer (up to 3, 1 MB each), emailed with the quotation. */
  images?: QuotationImage[];
  can_edit: boolean;
  /** Whether this user may open the costing (creator, Sales Manager, Accountant, Director). */
  can_see_costing: boolean;
  upload_warnings?: string[];
  approved_at: string | null;
  sent_at: string | null;
  outcome: { reason: string; reason_label: string; note: string; at: string; by: string } | null;
  /** Approved by the Director: may be printed as final and emailed. */
  is_final: boolean;
  can_submit: boolean;
  can_approve: boolean;
  can_mark_sent: boolean;
  can_record_outcome: boolean;
  can_revise: boolean;
  /** "Duplicate": a new quotation with the next number (owner, 20 Nov 2026). */
  can_duplicate: boolean;
  /** The quotation this one was duplicated from, when the user may see it. */
  copied_from: { id: number; label: string } | null;
  /** Approved and the user is its creator or the Sales Manager (P15-07). */
  can_email: boolean;
  can_make_proforma: boolean;
  can_make_sales_order: boolean;
  sales_orders: { id: number; number: string; status: SalesOrderStatus }[];
  proformas: { id: number; number: string; status: "draft" | "issued" | "cancelled" }[];
  emails: { to: string; cc: string; subject: string; status: "sent" | "failed"; error: string; sent_at: string; by: string }[];
  approval: {
    status: "in_progress" | "approved" | "returned" | "rejected" | "withdrawn";
    /** The role the quotation waits for, e.g. "Director"; empty when nothing waits. */
    waiting_with: string;
    history: { action: string; action_label: string; level: number; by: string; at: string; reason: string }[];
  } | null;
  /** Every revision of this number the user may see, oldest first. */
  revisions: { id: number; revision: number; status: QuotationStatus; quote_date: string }[];
  /** For those who see costing: overall margin, value and the Director's warnings. */
  review?: {
    margin_pct: string | null;
    /** Some lines have no costing: the margin counts the costed lines only (T5). */
    margin_costed_lines_only?: boolean;
    value_lkr: string;
    min_margin_pct: string | null;
    limit_lkr: string | null;
    warnings: string[];
  };
}

export const OUTCOME_REASONS = ["price", "lead_time", "quality", "relationship", "competitor", "cancelled", "no_response", "other"];

export interface LineInput {
  /** The saved line this is; left out for a new line. Kept lines keep their costing. */
  id?: number;
  description: string;
  drawing_no: string;
  drawing_rev: string;
  quantity: string;
  unit: string;
  min_order_qty: string | null;
  unit_price: string;
  is_tooling?: boolean;
  /** A set line; its parts follow it with their quantity per set (and no price or tax). */
  is_set?: boolean;
  qty_per_set?: string | null;
  tax_code: string | null;
  breaks: QtyBreak[];
}

export interface QuotationInput {
  customer?: number;
  contact?: number | null;
  division?: string;
  currency?: string;
  valid_until?: string;
  enquiry_ref?: string;
  payment_terms?: string;
  delivery_lead_time?: string;
  incoterm?: string;
  notes?: string;
  discount_pct?: string;
  sscl_in_price?: boolean;
  lines: LineInput[];
}

export const quotationsKey = ["quotations"];

export function listQuotations(filters: { q?: string; status?: string; division?: string; waiting?: string; customer?: string } = {}) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value);
  const query = params.toString();
  return apiGet<QuotationSummary[]>(`/quotations/${query ? `?${query}` : ""}`);
}
export const getQuotation = (id: number) => apiGet<QuotationDetail>(`/quotations/${id}/`);
export const createQuotation = (input: QuotationInput) => apiSend<QuotationDetail>("POST", "/quotations/", input);
export const updateQuotation = (id: number, input: QuotationInput) =>
  apiSend<QuotationDetail>("PUT", `/quotations/${id}/`, input);
export function uploadQuotationFile(id: number, file: File, lineNo: number | null, supplierQuote = false) {
  const form = new FormData();
  form.append("file", file);
  if (lineNo !== null) form.append("line_no", String(lineNo));
  if (supplierQuote) form.append("supplier_quote", "true");
  return apiUpload<QuotationDetail>(`/quotations/${id}/files/`, form, "POST");
}
export const removeQuotationFile = (id: number, fileId: number) =>
  apiSend<QuotationDetail>("DELETE", `/quotations/${id}/files/${fileId}/`);
export const quotationFileUrl = (id: number, fileId: number) => `${API_BASE}/quotations/${id}/files/${fileId}/`;
export function uploadQuotationImage(id: number, file: File) {
  const form = new FormData();
  form.append("file", file);
  return apiUpload<QuotationDetail>(`/quotations/${id}/images/`, form, "POST");
}
export const removeQuotationImage = (id: number, imageId: number) =>
  apiSend<QuotationDetail>("DELETE", `/quotations/${id}/images/${imageId}/`);
export const quotationImageUrl = (id: number, imageId: number) => `${API_BASE}/quotations/${id}/images/${imageId}/`;
export const MAX_QUOTATION_IMAGES = 3;
export const MAX_QUOTATION_IMAGE_BYTES = 1024 * 1024;

// --- Costing (P15-04): internal only, never on the customer's copy ---------------------

export interface CostingOperation {
  machine: { id: number; code: string; name: string };
  description: string;
  minutes: string;
  /** LKR per hour on the quotation's date. */
  rate: string;
}

export interface CostingExtra {
  description: string;
  amount: string;
  /** For the whole order (shared over the quantity) instead of per piece. */
  per_order: boolean;
}

/** Fitter's or other labour hours at the role's hourly rate (owner, 24 Dec 2026). */
export interface CostingLabour {
  role: { id: number; code: string; name: string };
  description: string;
  hours: string;
  per_order: boolean;
  /** LKR per hour on the quotation's date. */
  rate: string;
}

/** Raw material or a bought-in part, usually from the Excel list (owner, 24 Dec 2026). */
export interface CostingMaterialItem {
  description: string;
  specification: string;
  quantity: string;
  unit: string;
  /** With price_basis "total": the supplier's total for the whole order. */
  unit_cost: string;
  per_order: boolean;
  /** Owner, 25 Dec 2026: the supplier's price for this enquiry, per unit or one total. */
  price_basis?: "unit" | "total";
  supplier_name?: string;
  supplier_ref?: string;
  supplier_quote_date?: string | null;
  /** The supplier's quotation, an internal file of this quotation. */
  supplier_file?: number | null;
}

/** A saved material item: the supplier's quotation file comes with its name. */
export type SavedMaterialItem = Omit<CostingMaterialItem, "supplier_file"> & { supplier_file?: { id: number; name: string } | null };

export interface LineCosting {
  rates_date: string;
  material: { id: number; code: string; name: string } | null;
  material_rate: string | null;
  material_last_paid?: LastPaid | null;
  density: string | null;
  form: string;
  size_a_mm: string | null;
  size_b_mm: string | null;
  length_mm: string | null;
  cutting_allowance_mm: string;
  entered_weight_kg: string | null;
  weight_kg: string;
  setup_hours: string;
  setup_rate: string;
  overhead_pct: string;
  margin_pct: string;
  notes: string;
  operations: CostingOperation[];
  extras: CostingExtra[];
  labour: CostingLabour[];
  material_items: SavedMaterialItem[];
  method: CostingMethod;
  masterbatch: { id: number; code: string; name: string } | null;
  masterbatch_rate: string | null;
  masterbatch_pct: string;
  part_weight_g: string | null;
  runner_weight_g: string | null;
  cavities: number | null;
  machine: { id: number; code: string; name: string } | null;
  machine_rate: string | null;
  cycle_time_s: string | null;
  reject_pct: string;
  packing_amount: string;
  packing_per: PackingPer;
  pcs_per_carton: number | null;
  tooling: ToolingMode;
  tooling_cost: string;
  tooling_qty: string | null;
  updated_by: string;
  updated_at: string;
}

export type CostingMethod = "machining" | "moulding";
export type PackingPer = "piece" | "carton";
export type ToolingMode = "none" | "separate" | "amortised" | "customer";
export const TOOLING_MODES: ToolingMode[] = ["none", "separate", "amortised", "customer"];

/** One piece, at the line's quantity or at a quantity break. LKR unless said. */
export interface CostingResult {
  quantity: string;
  material: string;
  material_items: string;
  machining: string;
  labour: string;
  /** Moulding: press hours per 1,000 pieces; null for machining. */
  hours_per_1000: string | null;
  rejects: string;
  setup: string;
  packing: string;
  subcontract: string;
  direct_cost: string;
  overhead: string;
  cost: string;
  margin: string;
  /** A mould spread over a quantity: added to the price without overhead or margin. */
  tooling: string;
  suggested_price_lkr: string;
  /** In the quotation's currency. */
  suggested_price: string;
  /** In the quotation's currency. */
  quoted_price: string;
  quoted_price_lkr: string;
  quoted_margin_pct: string | null;
  below_cost: boolean;
  /** For a set: the lines of parts not costed yet. */
  uncosted_parts?: number[];
}

export interface CostingLine {
  line_no: number;
  description: string;
  drawing_no: string;
  quantity: string;
  unit: string;
  unit_price: string;
  is_tooling: boolean;
  /** A set is costed through its parts; a part has no price of its own. */
  is_set?: boolean;
  set_line_no?: number | null;
  qty_per_set?: string | null;
  costing: LineCosting | null;
  results: CostingResult[] | null;
}

export interface CostingPage {
  quotation_id: number;
  number: string;
  revision: number;
  division: string;
  currency: string;
  exchange_rate: string;
  quote_date: string;
  can_edit: boolean;
  /** SSCL inside the customer's unit price (owner, 25 Dec 2026). */
  sscl_in_price?: boolean;
  default_method: CostingMethod;
  defaults: { overhead_pct: string; margin_pct: string; setup_rate: string } | null;
  materials: { id: number; code: string; name: string; kind: string; form: string; density: string | null; rate: string; last_paid?: LastPaid | null }[];
  machines: { id: number; code: string; name: string; rate: string }[];
  labour_roles: { id: number; code: string; name: string; rate: string }[];
  /** Claude is set up on the server: "Suggest from drawing" can be offered. */
  drawing_analysis: boolean;
  /** The suppliers' quotations attached to this quotation (internal). */
  supplier_files?: { id: number; name: string }[];
  /** Supplier names to pick from; a name not in the list can be typed. */
  suppliers?: string[];
  lines: CostingLine[];
}

export interface CostingInput {
  material: number | null;
  size_a_mm: string | null;
  size_b_mm: string | null;
  length_mm: string | null;
  cutting_allowance_mm: string | null;
  weight_kg: string | null;
  setup_hours: string | null;
  overhead_pct: string | null;
  margin_pct: string | null;
  notes: string;
  operations: { machine: number | null; minutes: string; description: string }[];
  extras: CostingExtra[];
  labour: { role: number | null; hours: string; description: string; per_order: boolean }[];
  material_items: CostingMaterialItem[];
  method: CostingMethod;
  masterbatch: number | null;
  masterbatch_pct: string | null;
  part_weight_g: string | null;
  runner_weight_g: string | null;
  cavities: string | null;
  machine: number | null;
  cycle_time_s: string | null;
  reject_pct: string | null;
  packing_amount: string | null;
  packing_per: PackingPer;
  pcs_per_carton: string | null;
  tooling: ToolingMode;
  tooling_cost: string | null;
  tooling_qty: string | null;
}

export const getCosting = (id: number) => apiGet<CostingPage>(`/quotations/${id}/costing/`);
export const saveLineCosting = (id: number, lineNo: number, input: CostingInput) =>
  apiSend<CostingPage>("PUT", `/quotations/${id}/costing/${lineNo}/`, input);
export const removeLineCosting = (id: number, lineNo: number) =>
  apiSend<CostingPage>("DELETE", `/quotations/${id}/costing/${lineNo}/`);
/** "Use this price": the costing's suggested price for one quantity goes on the line (owner, 19 Nov 2026). */
/** Owner, 25 Dec 2026: the price may be rounded off to the nearest (or up to) 1, 5, 10, 50
 * or 100; "" leaves it as worked out. */
export type PriceRounding = { round_to: string; round_mode: "nearest" | "up" };

export const applyCostingPrice = (id: number, lineNo: number, quantity: string, rounding?: PriceRounding) =>
  apiSend<CostingPage>("POST", `/quotations/${id}/costing/${lineNo}/use-price/`, {
    quantity,
    ...(rounding && rounding.round_to ? rounding : {}),
  });

// --- Workshop quotations from drawings (owner, 24 Dec 2026) ------------------------------

export interface DrawingProposal {
  summary: string;
  part: { description?: string; material?: string; overall_size?: string; critical_features?: string };
  operations: {
    machine: { id: number; code: string; name: string };
    description: string;
    setup_hours: string;
    minutes: string;
    reason: string;
  }[];
  /** Total of the operations' setup hours. */
  setup_hours: string;
  labour: { role: { id: number; code: string; name: string }; description: string; hours: string; per_order: boolean }[];
  /** Raw stock (weighed by the ERP) and bought-in parts; the unit cost is only a price the ERP holds, else "". Absent in older readings. */
  materials?: (CostingMaterialItem & { note: string; reference_cost?: string })[];
  /** Work that needs labour but has no labour role with a rate. Absent in older readings. */
  labour_without_role?: string[];
  assumptions: string[];
  questions: string[];
  warnings: string[];
}

export interface DrawingAnalysis {
  id: number;
  line_no: number;
  status: "pending" | "done" | "failed";
  error: string;
  files: string[];
  skipped: { file: string; reason: string }[];
  instructions: string;
  /** The machines the maker chose for the job when asking (owner, 25 Dec 2026). */
  machine_choice?: MachineChoice;
  result: DrawingProposal | null;
  requested_by: string;
  requested_at: string;
  finished_at: string | null;
  model: string;
  input_tokens: number;
  output_tokens: number;
}

export interface DrawingAnalysisState {
  configured: boolean;
  analysis: DrawingAnalysis | null;
  /** The line's earlier readings, newest first, each kept as it was (owner, 25 Dec 2026). */
  earlier?: DrawingAnalysis[];
  /** For a revision or copy: the quotation it came from whose line has readings. */
  original?: { id: number; label: string } | null;
  /** The sections with working machines that the maker can choose from for the job. */
  sections?: MachineSection[];
}

export type MachineControl = "any" | "cnc" | "manual";
export interface MachineSection {
  id: number;
  name: string;
  /** "cnc", "manual", or "" when the section is not yet set as either (Settings, Factory). */
  category: "cnc" | "manual" | "";
}
export interface MachineChoice {
  control: MachineControl;
  sections: MachineSection[];
  text?: string;
}

export const getDrawingAnalysis = (id: number, lineNo: number) =>
  apiGet<DrawingAnalysisState>(`/quotations/${id}/costing/${lineNo}/drawing-analysis/`);
export const askDrawingAnalysis = (
  id: number,
  lineNo: number,
  instructions: string,
  control: MachineControl = "any",
  sections: number[] = [],
) => apiSend<DrawingAnalysisState>("POST", `/quotations/${id}/costing/${lineNo}/drawing-analysis/`, { instructions, control, sections });
export function readMaterialList(id: number, lineNo: number, file: File) {
  const form = new FormData();
  form.append("file", file);
  return apiUpload<{ line_no: number; items: CostingMaterialItem[] }>(
    `/quotations/${id}/costing/${lineNo}/material-list/`,
    form,
    "POST",
  );
}
export const materialTemplateUrl = () => `${API_BASE}/quotations/costing/material-template/`;
export const costingWorkbookUrl = (id: number) => `${API_BASE}/quotations/${id}/costing/excel/`;

// --- Approval, sending, outcome and revisions (P15-06) ----------------------------------

export const submitQuotation = (id: number, comment: string) =>
  apiSend<QuotationDetail>("POST", `/quotations/${id}/submit/`, { comment });
export const approveQuotation = (id: number, comment: string) =>
  apiSend<QuotationDetail>("POST", `/quotations/${id}/approve/`, { comment });
export const returnQuotation = (id: number, reason: string) =>
  apiSend<QuotationDetail>("POST", `/quotations/${id}/return/`, { reason });
export const markQuotationSent = (id: number) => apiSend<QuotationDetail>("POST", `/quotations/${id}/sent/`, {});
export const recordOutcome = (id: number, outcome: "accepted" | "lost", reason: string, note: string) =>
  apiSend<QuotationDetail>("POST", `/quotations/${id}/outcome/`, { outcome, reason, note });
/** A revision; by default with a fresh validity period (owner, 5 Dec 2026). */
export const reviseQuotation = (id: number, freshValidity = true) =>
  apiSend<QuotationDetail>("POST", `/quotations/${id}/revise/`, { fresh_validity: freshValidity });
export const duplicateQuotation = (id: number) => apiSend<QuotationDetail>("POST", `/quotations/${id}/duplicate/`, {});

// --- Printed quotation and email (P15-07) ------------------------------------------------

export interface EmailDraft {
  from: string;
  ready: boolean;
  to: string[];
  cc: string[];
  subject: string;
  body: string;
  /** The names of the pictures that can go with the email. */
  images?: string[];
  /** The files under "Drawings and files"; none goes unless ticked. */
  files?: { id: number; name: string; line_no: number | null; size: number }[];
}

export const quotationPdfUrl = (id: number) => `${API_BASE}/quotations/${id}/pdf/`;
export const getQuotationEmail = (id: number) => apiGet<EmailDraft>(`/quotations/${id}/email/`);
export const sendQuotationEmail = (
  id: number,
  message: { to: string[]; cc: string[]; subject: string; body: string; include_images?: boolean; files?: number[] },
) =>
  apiSend<QuotationDetail>("POST", `/quotations/${id}/email/`, message);

/** The clear status of a quotation: "Draft of Dilini", "Waiting for Ruwan (Director)",
 * "Returned by …", "Approved by …", "Customer accepted", "Customer did not accept"… */
export function quotationStatus(t: TFunction, q: Pick<QuotationSummary, "status" | "created_by" | "people">): string {
  return approvalStatus(t, q, "approved") ?? t(`quotations.statuses.${q.status}`);
}
