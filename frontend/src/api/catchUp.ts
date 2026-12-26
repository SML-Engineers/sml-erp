import { apiGet, apiSend } from "./client";

/** The catch-up period (P2-30): the months before go-live entered again from QuickBooks. */
export interface CatchUpPeriod {
  start: string;
  end: string;
  is_open: boolean;
  opened_by: string;
  opened_at: string;
  closed_by: string | null;
  closed_at: string | null;
}

export const catchUpKey = ["catch-up"];

export const getCatchUp = () => apiGet<{ period: CatchUpPeriod | null }>("/catch-up/");

export const changeCatchUp = (change: {
  action: "open" | "change_end" | "close";
  start?: string;
  end?: string;
  reason?: string;
}) => apiSend<{ period: CatchUpPeriod | null }>("POST", "/catch-up/", change);
