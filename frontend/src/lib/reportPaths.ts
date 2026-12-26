/** Which report each download address belongs to, longest prefix first. A copy of
 * backend apps/core/report_rights.py (a server test checks they match); the server decides,
 * this only hides links (owner, 26 Dec 2026). Paths are without /api/v1. */
export const REPORT_PATHS: [string, string | null][] = [
  ["/receivables/invoices-and-payments/", "receivables"],
  ["/reports/profit-and-loss/columns/", "accountant"],
  ["/reports/closed-month-exceptions/", "accountant"],
  ["/receivables/unbilled-deliveries/", "receivables"],
  ["/reports/adjusted-trial-balance/", "accountant"],
  ["/production-reports/supervisor/", null],
  ["/purchasing-reports/dashboard/", null],
  ["/production-reports/dashboard/", null],
  ["/payables/bills-and-payments/", "payables"],
  ["/receivables/open-invoices/", "receivables"],
  ["/receivables/sales-by-rep/", "receivables"],
  ["/production-plan/capacity/", "planning"],
  ["/reports/profit-and-loss/", "financial"],
  ["/receivables/days-to-pay/", "receivables"],
  ["/reports/general-ledger/", "financial"],
  ["/reports/equity-changes/", "accountant"],
  ["/reports/ledger-summary/", "accountant"],
  ["/reports/voided-deleted/", "accountant"],
  ["/reports/vat-exceptions/", "accountant"],
  ["/reports/exchange-gains/", "accountant"],
  ["/receivables/price-list/", "receivables"],
  ["/reports/trial-balance/", "financial"],
  ["/reports/balance-sheet/", "financial"],
  ["/fixed-assets/balances/", "accountant"],
  ["/payables/open-bills/", "payables"],
  ["/snapshot-customers/", "snapshot"],
  ["/customers/contacts/", "receivables"],
  ["/purchasing-reports/", "purchasing"],
  ["/stock-requirements/", "planning"],
  ["/production-reports/", "production"],
  ["/machine-jobs/hours/", "machine_hours"],
  ["/reports/cash-flow/", "financial"],
  ["/vouchers/reports/", "vouchers"],
  ["/payees/contacts/", "payables"],
  ["/payroll-reports/", "payroll"],
  ["/report-builder/", "report_builder"],
  ["/employees/list/", "payroll"],
  ["/sales/reports/", "sales"],
  ["/order-profits/", "order_profits"],
  ["/report-packs/", "report_packs"],
  ["/tax-reports/", "tax"],
  ["/wip-report/", "wip"],
  ["/snapshot/", "snapshot"],
  ["/oee/", "oee"],
];

/** The report a path (with or without /api/v1) belongs to, or null for a list. */
export function reportFor(path: string): string | null {
  const p = path.startsWith("/api/v1/") ? path.slice(7) : path;
  for (const [prefix, key] of REPORT_PATHS) if (p.startsWith(prefix)) return key;
  return null;
}
