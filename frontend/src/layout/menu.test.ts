import type { Access } from "../api/access";
import { pageAllowed } from "./menu";

const admin = { areas: { users: ["manage", "view"], settings: ["manage", "view"], vouchers: ["view"] }, actions: [], divisions: "all" } as Access;

test("a page is allowed only when the user can view the area of the menu item that owns it", () => {
  expect(pageAllowed("/admin/users/7", admin)).toBe(true);
  expect(pageAllowed("/vouchers/12", admin)).toBe(true);
  expect(pageAllowed("/payments", admin)).toBe(false);
  expect(pageAllowed("/quotations", admin)).toBe(false);
  expect(pageAllowed("/quotations/12/costing", admin)).toBe(false);
  expect(pageAllowed("/vouchers/review", admin)).toBe(false); // needs Approve
  expect(pageAllowed("/", admin)).toBe(true);
  expect(pageAllowed("/account/notifications", admin)).toBe(true);
});

test("reports moved to the Reports menu keep their links and their access rules", () => {
  // Owner, 25 Dec 2026: old links and bookmarks still open the same pages.
  const accountant = { areas: { financial_reports: ["view"], accounting: ["view"] }, actions: ["report_financial", "report_receivables", "report_payroll"], divisions: "all" } as Access;
  expect(pageAllowed("/reports/financial", accountant)).toBe(true);
  expect(pageAllowed("/receivable-reports", accountant)).toBe(true);
  expect(pageAllowed("/payroll-reports", accountant)).toBe(false);
  expect(pageAllowed("/planning-reports", accountant)).toBe(false);
});

test("a report page needs its See report right as well as the area", () => {
  const without = { areas: { financial_reports: ["view"] }, actions: [], divisions: "all" } as Access;
  expect(pageAllowed("/reports/financial", without)).toBe(false);
  expect(pageAllowed("/reports/financial", { ...without, actions: ["report_financial"] })).toBe(true);
});
