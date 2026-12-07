import { apiGet } from "./client";

/** A deleted draft, from the audit log, so every document number is accounted for
 * (owner, 5 Dec 2026; the Accountant's answer A6). */
export interface DeletedDraft {
  number: string;
  date: string | null;
  division: string;
  supplier: string;
  /** The customer, supplier or narration, as the list shows it. */
  party: string;
  /** The supplier's own invoice number, for a supplier invoice. */
  reference?: string;
  deleted_by: string;
  deleted_at: string;
}

export const listDeletedGoodsReceipts = () => apiGet<DeletedDraft[]>("/goods-receipts/deleted/");
export const listDeletedReturns = () => apiGet<DeletedDraft[]>("/supplier-returns/deleted/");
export const listDeletedSupplierInvoices = () => apiGet<DeletedDraft[]>("/supplier-invoices/deleted/");
export const listDeletedDeliveryNotes = () => apiGet<DeletedDraft[]>("/delivery-notes/deleted/");
export const listDeletedManualJournals = () => apiGet<DeletedDraft[]>("/manual-journals/deleted/");

/** The list's rows with the deleted drafts among them, newest first, as the list is ordered:
 * by date, then number. */
export function withDeleted<T>(
  rows: T[],
  deleted: DeletedDraft[] | undefined,
  date: (row: T) => string,
  number: (row: T) => string,
): ({ kind: "row"; row: T } | { kind: "deleted"; row: DeletedDraft })[] {
  const all = [
    ...rows.map((row) => ({ kind: "row" as const, row, date: date(row), number: number(row) })),
    ...(deleted ?? []).map((row) => ({ kind: "deleted" as const, row, date: row.date ?? "", number: row.number })),
  ];
  all.sort((a, b) => (a.date === b.date ? b.number.localeCompare(a.number) : b.date.localeCompare(a.date)));
  return all.map((r) => (r.kind === "row" ? { kind: "row", row: r.row } : { kind: "deleted", row: r.row }));
}
