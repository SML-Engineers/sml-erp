import { apiGet } from "./client";

/** One record found by the search box at the top of every page. */
export interface SearchResult {
  id: number;
  title: string;
  subtitle: string;
  status: string;
  date: string | null;
  url: string;
}

/** The matches of one kind (customers, quotations, vouchers …). */
export interface SearchGroup {
  key: string;
  results: SearchResult[];
  more: boolean;
}

export interface SearchAnswer {
  query: string;
  groups: SearchGroup[];
}

/** The server checks each kind's own area and the user's divisions. */
export const MIN_SEARCH_LENGTH = 2;

export const searchKey = ["search"] as const;

export function searchEverything(text: string, kind = ""): Promise<SearchAnswer> {
  const params = new URLSearchParams({ q: text });
  if (kind) params.set("kind", kind);
  return apiGet<SearchAnswer>(`/search/?${params}`);
}
