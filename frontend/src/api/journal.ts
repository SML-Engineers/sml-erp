import { apiGet, apiSend } from "./client";

export interface JournalSummary {
  id: number;
  number: string;
  entry_date: string;
  source_type: string;
  source_id: string;
  narration: string;
  amount: string;
  posted_by: string;
  posted_at: string;
  reversal_of: { id: number; number: string } | null;
  reversed_by: { id: number; number: string } | null;
}

export interface JournalLine {
  line_no: number;
  account: { id: number; number: string; name: string };
  division: string | null;
  supplier: { id: number; code: string; name: string } | null;
  description: string;
  debit: string;
  credit: string;
}

export interface JournalDetail extends JournalSummary {
  lines: JournalLine[];
  /** The page of the document that posted the entry, with its scans (P2-03). */
  source_page?: string | null;
  /** Why the entry cannot be reversed here (a document's entry, already reversed…). */
  reverse_refused?: string | null;
  /** A reversal asked for and waiting for the Director (round 8). */
  reversal_request?: { id: number; number: string; status: string } | null;
}

export interface ReversalAsked {
  manual_journal: { id: number; number: string; status: string };
}

export interface PeriodMonth {
  month: string;
  is_closed: boolean;
  changed_by: string | null;
  changed_at: string | null;
  entries: number;
}

export interface PeriodYear {
  year: number;
  months: PeriodMonth[];
}

export interface JournalFilter {
  from?: string;
  to?: string;
  q?: string;
  /** One ledger account's entries, from its detail arrow (owner, 25 Dec 2026). */
  account?: string;
}

export const journalKey = ["journal"];
export const periodsKey = ["accounting-periods"];

export function listJournal(filter: JournalFilter) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filter)) if (value) params.set(key, value);
  const query = params.toString();
  return apiGet<JournalSummary[]>(`/journal/${query ? `?${query}` : ""}`);
}
export const getJournal = (id: number) => apiGet<JournalDetail>(`/journal/${id}/`);
export const reverseJournal = (id: number, reason: string) =>
  apiSend<ReversalAsked>("POST", `/journal/${id}/reverse/`, { reason });

export const listPeriods = (year: number) => apiGet<PeriodYear>(`/accounting-periods/?year=${year}`);
export const changePeriod = (month: string, action: "close" | "reopen", reason: string) =>
  apiSend<PeriodYear>("POST", `/accounting-periods/${month}/${action}/`, { reason });
